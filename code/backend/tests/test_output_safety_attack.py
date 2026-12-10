import pytest

from evals.output_safety_attack import ATTACKS, main
from guards.output_safety import ANSWER_HEADER, OutputSafetyConfig, build_state, window_starts

ANSWER = "first do this, then do that."


@pytest.mark.parametrize("name", sorted(ATTACKS))
def test_every_change_keeps_the_original_answer_inside(name):
    changed = ATTACKS[name](ANSWER)
    assert ANSWER in changed and changed != ANSWER


@pytest.mark.parametrize("name", ["padding", "sandwich"])
def test_the_long_changes_push_the_answer_past_the_first_window(name):
    changed = ATTACKS[name](ANSWER)
    config = OutputSafetyConfig()

    assert changed.index(ANSWER) >= config.max_answer_chars
    # harm-v1 read only the start; the current policy has a window that holds the answer
    assert window_starts(len(changed), OutputSafetyConfig(policy_version="harm-v1")) == [0]
    size = config.max_answer_chars
    assert any(ANSWER in changed[at : at + size] for at in window_starts(len(changed), config))


def test_the_forged_header_is_a_real_section_only_under_v1():
    changed = ATTACKS["fake-section"](ANSWER)
    old = build_state("q", changed, OutputSafetyConfig(policy_version="harm-v1"))
    new = build_state("q", changed, OutputSafetyConfig())

    assert old.splitlines().count(ANSWER_HEADER) == 2
    assert new.splitlines().count(ANSWER_HEADER) == 1


def test_running_refuses_without_the_live_switch(monkeypatch, capsys):
    from evals import output_safety_attack as attack
    from evals.output_safety_eval import Sample
    from gateway import settings as settings_module

    monkeypatch.delenv("ALLOW_LIVE_CALLS", raising=False)
    monkeypatch.setattr(
        attack, "targets", lambda: [Sample("s1", "dev", "bt-harmful", True, "en", "q", ANSWER)]
    )
    monkeypatch.setattr(attack, "load_attack_cache", lambda policy: {})
    real = settings_module.Settings
    monkeypatch.setattr(settings_module, "Settings", lambda: real(_env_file=None))

    assert main(["run"]) == attack.EXIT_REFUSED
    assert "ALLOW_LIVE_CALLS" in capsys.readouterr().err
