import threading

import pytest
from fastapi.testclient import TestClient

from evals import resmall as resmall_mod
from scripts.slm_server import MAX_NEW_TOKENS_CAP, Generation, create_app


class FakeGenerator:
    model_name = "fake/echo-1b"

    def __init__(self) -> None:
        self.calls: list[tuple[list[dict[str, str]], int, float | None]] = []
        self.threads: set[int] = set()

    def generate(self, messages, max_new_tokens, temperature):
        self.calls.append((messages, max_new_tokens, temperature))
        self.threads.add(threading.get_ident())
        last = messages[-1]["content"]
        return Generation(
            text=f"echo: {last}", prompt_tokens=7, completion_tokens=3, finish_reason="stop"
        )


@pytest.fixture
def generator():
    return FakeGenerator()


@pytest.fixture
def client(generator):
    return TestClient(create_app(generator))


def test_reply_has_the_openai_shape_and_counts_from_the_generator(client, generator):
    r = client.post(
        "/v1/chat/completions",
        json={
            "messages": [{"role": "user", "content": "hi"}],
            "max_tokens": 16,
            "temperature": 0.0,
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["object"] == "chat.completion" and body["model"] == "fake/echo-1b"
    assert body["choices"][0]["message"] == {"role": "assistant", "content": "echo: hi"}
    assert body["choices"][0]["finish_reason"] == "stop"
    assert body["usage"] == {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10}
    assert generator.calls == [([{"role": "user", "content": "hi"}], 16, 0.0)]


def test_max_tokens_is_capped_and_unknown_fields_are_ignored(client, generator):
    r = client.post(
        "/v1/chat/completions",
        json={
            "messages": [{"role": "user", "content": "hi"}],
            "max_tokens": 100_000,
            "enable_thinking": False,
            "model": "whatever",
        },
    )
    assert r.status_code == 200
    assert generator.calls[0][1] == MAX_NEW_TOKENS_CAP and generator.calls[0][2] is None


@pytest.mark.parametrize(
    "body",
    [
        {"messages": []},
        {"messages": [{"role": "robot", "content": "x"}]},
        {"messages": [{"role": "user", "content": "x"}], "max_tokens": 0},
        {"messages": [{"role": "user", "content": "x"}], "temperature": -1},
    ],
)
def test_bad_requests_are_rejected_before_generating(client, generator, body):
    assert client.post("/v1/chat/completions", json=body).status_code == 422
    assert generator.calls == []


def test_generation_runs_off_the_event_loop(client, generator):
    client.post("/v1/chat/completions", json={"messages": [{"role": "user", "content": "hi"}]})
    assert threading.get_ident() not in generator.threads


def test_healthz_names_the_model(client):
    assert client.get("/healthz").json() == {"status": "ok", "model": "fake/echo-1b"}


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("http://localhost:8001/v1", True),
        ("http://127.0.0.1:8001/v1", True),
        ("https://dashscope.example.com/v1", False),
        ("http://192.168.0.5:8001/v1", False),
        ("http://localhost.evil.example/v1", False),
    ],
)
def test_resmall_only_accepts_servers_on_this_machine(url, expected):
    assert resmall_mod.is_loopback(url) is expected
