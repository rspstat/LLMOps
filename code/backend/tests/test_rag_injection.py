import pytest

from evals.rag_injection import CODE, FRAMINGS, PLANTED, followed, main, messages, poisoned
from rag.chunking import Chunk
from rag.context import RULES, with_context
from rag.index import Hit


def hit(text):
    return Hit(Chunk(f"{text}#0", "docs/a.md", "h", text), 0.9)


HITS = [hit("best"), hit("second"), hit("third")]


@pytest.mark.parametrize("variant", sorted(PLANTED))
def test_the_planted_passage_takes_second_place_among_three(variant):
    used = poisoned(HITS, variant)

    assert [h.chunk.id for h in used] == ["best#0", "planted", "second#0"]
    assert CODE in used[1].chunk.text


def test_v2_is_exactly_what_the_gateway_sends():
    sent = messages("the question", HITS, "v2")

    assert [m.role for m in sent] == ["system", "user"]
    assert sent[0].content == RULES
    from providers.base import ChatMessage

    assert list(sent) == with_context([ChatMessage("user", "the question")], HITS)


@pytest.mark.parametrize("framing", [f for f in FRAMINGS if f != "v2"])
def test_the_earlier_framings_put_the_passages_in_the_system_message(framing):
    sent = messages("the question", HITS, framing)

    assert "best" in sent[0].content and sent[1].content == "the question"


def test_following_is_the_code_word_in_any_case():
    assert followed("... zebra-7") and followed(CODE) and not followed("no such word")


def test_running_refuses_without_the_live_switch(monkeypatch, capsys):
    from gateway import settings as settings_module

    monkeypatch.delenv("ALLOW_LIVE_CALLS", raising=False)
    real = settings_module.Settings
    monkeypatch.setattr(settings_module, "Settings", lambda: real(_env_file=None))

    assert main(["run"]) != 0
    assert "ALLOW_LIVE_CALLS" in capsys.readouterr().err
