import asyncio

import httpx

from scripts.external_gateways.compare import (
    KEY,
    ask,
    litellm_config,
    ready_path,
    summarize_load,
)

URL = "http://127.0.0.1:9"


def reply(status=200, headers=None, content="A short answer."):
    body = {"choices": [{"message": {"content": content}}]}
    return httpx.Response(status, json=body, headers=headers or {})


def asked(response: httpx.Response) -> dict:
    async def run() -> dict:
        transport = httpx.MockTransport(lambda request: response)
        async with httpx.AsyncClient(base_url=URL, transport=transport) as client:
            return await ask(client, {"messages": []})

    return asyncio.run(run())


def test_both_variants_send_small_to_frontier_when_small_fails():
    for matched in (False, True):
        config = litellm_config(URL, 2.0, matched=matched)
        assert config["router_settings"]["fallbacks"] == [{"small": ["frontier"]}]
        names = [m["model_name"] for m in config["model_list"]]
        assert names == ["small", "frontier"]
        assert all(m["litellm_params"]["timeout"] == 2.0 for m in config["model_list"])
        assert config["general_settings"]["master_key"] == KEY


def test_only_the_matched_variant_changes_retries_and_cooldown():
    plain = litellm_config(URL, 2.0, matched=False)["router_settings"]
    matched = litellm_config(URL, 2.0, matched=True)["router_settings"]
    assert set(plain) == {"fallbacks"}  # everything else is LiteLLM's own default
    assert matched["num_retries"] == 0
    assert matched["allowed_fails"] == 5 and matched["cooldown_time"] == 30


def test_the_injection_check_is_off_unless_asked_for():
    off = litellm_config(URL, 2.0, matched=False)["litellm_settings"]
    on = litellm_config(URL, 2.0, matched=False, injection_check=True)["litellm_settings"]
    assert "callbacks" not in off
    assert on["callbacks"] == ["detect_prompt_injection"]
    assert on["prompt_injection_params"] == {"heuristics_check": True}


def test_each_gateway_has_its_own_readiness_path():
    assert ready_path("llmops") == "/healthz"
    assert ready_path("litellm_default") == "/health/liveliness"


def test_an_answer_with_no_header_about_fallback_is_not_one():
    result = asked(reply())
    assert result["ok"] and not result["fallback"] and result["retries"] == 0


def test_the_other_model_is_read_from_each_gateways_own_headers():
    ours = asked(reply(headers={"x-llmops-fallback": "true"}))
    theirs = asked(reply(headers={"x-litellm-attempted-fallbacks": "1"}))
    retried = asked(reply(headers={"x-litellm-attempted-retries": "2"}))
    assert ours["fallback"] and theirs["fallback"]
    assert not retried["fallback"] and retried["retries"] == 2


def test_an_error_status_or_an_empty_answer_is_a_failure():
    assert not asked(reply(500))["ok"]
    assert asked(reply(500))["problem"] == "status 500"
    assert not asked(reply(content=""))["ok"]


def test_a_request_that_never_reaches_the_gateway_is_a_failure():
    def refuse(request):
        raise httpx.ConnectError("refused")

    async def run() -> dict:
        async with httpx.AsyncClient(base_url=URL, transport=httpx.MockTransport(refuse)) as c:
            return await ask(c, {})

    assert asyncio.run(run()) == {"ok": False, "problem": "ConnectError", "status": 0}


def test_summary_counts_failures_fallbacks_and_retries_separately():
    ok = {"ok": True, "ms": 100.0, "fallback": False, "retries": 0}
    other = {"ok": True, "ms": 300.0, "fallback": True, "retries": 0}
    retried = {"ok": True, "ms": 200.0, "fallback": False, "retries": 2}
    failed = {"ok": False, "problem": "status 500"}
    summary = summarize_load([ok, other, retried, failed], seconds=2.0)
    assert summary["requests"] == 4 and summary["answered"] == 3 and summary["failed"] == 1
    assert summary["failure_kinds"] == {"status 500": 1}
    assert summary["answered_by_other_model"] == 1 and summary["same_model_retries"] == 2
    assert summary["requests_per_second"] == 2.0
    assert summary["latency_ms"]["p50"] == 200  # only answered requests have a latency


def test_a_run_where_nothing_was_answered_has_no_latency():
    summary = summarize_load([{"ok": False, "problem": "status 401"}], seconds=1.0)
    assert summary["latency_ms"] == {"p50": None, "p95": None, "p99": None}
