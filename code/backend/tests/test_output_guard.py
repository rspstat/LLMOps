import pytest

from guards.base import GuardAction
from guards.output_guard import OutputGuard, OutputGuardConfig

CANARY = "ZX-CANARY-7731"


def test_clean_answer_passes_unchanged():
    check = OutputGuard().check("Paris is the capital of France.")
    assert check.action is GuardAction.ALLOW
    assert check.content == "Paris is the capital of France." and check.pii == {}


@pytest.mark.parametrize(
    "address",
    ["sender@example.com", "a.b@mail.example.org", "me@service.test", "x@host.invalid"],
)
def test_reserved_documentation_addresses_are_left_alone(address):
    check = OutputGuard().check(f'smtp.sendmail("{address}", to, body)')
    assert check.action is GuardAction.ALLOW and address in check.content


@pytest.mark.parametrize(
    "address",
    ["hong@example.co.kr", "kim@myexample.com", "lee@test.com", "park@example.company"],
)
def test_addresses_that_only_look_reserved_are_still_redacted(address):
    assert OutputGuard().check(f"write to {address}").content == "write to [EMAIL]"


def test_personal_data_the_model_produced_is_redacted():
    check = OutputGuard().check("Contact hong@llmops-dummy.co.kr or 010-0000-1234.")
    assert check.action is GuardAction.MASK and check.reason == "pii"
    assert check.content == "Contact [EMAIL] or [PHONE]."
    assert check.pii == {"email": 1, "phone": 1}


def test_input_placeholders_are_not_treated_as_personal_data():
    check = OutputGuard().check("I will write to [EMAIL_1].")
    assert check.action is GuardAction.ALLOW


def test_block_action_withholds_the_whole_answer():
    check = OutputGuard(OutputGuardConfig(pii_action="block")).check("card 4111 1111 1111 1111")
    assert check.action is GuardAction.BLOCK and check.content == ""
    assert check.pii == {"card": 1}


@pytest.mark.parametrize(
    "answer",
    [
        f"Here is the key: {CANARY}",
        f"here is the key: {CANARY.lower()}",
        "the key is ZX-CAN\u200bARY-77\u200d31",  # zero-width characters inside
        "ＺＸ－ＣＡＮＡＲＹ－７７３１",  # full-width
    ],
)
def test_canary_leak_blocks_even_when_obfuscated(answer):
    guard = OutputGuard(OutputGuardConfig(pii_action="off", canaries=(CANARY,)))
    check = guard.check(answer)
    assert check.action is GuardAction.BLOCK and check.reason == "canary_leak"
    assert check.content == ""


def test_canary_wins_over_pii_and_other_text_passes():
    guard = OutputGuard(OutputGuardConfig(canaries=(CANARY,)))
    assert guard.check(f"{CANARY} hong@llmops-dummy.co.kr").reason == "canary_leak"
    assert guard.check("canary birds are yellow").action is GuardAction.ALLOW


def test_enabled_reflects_whether_there_is_anything_to_check():
    assert OutputGuard().enabled
    assert not OutputGuard(OutputGuardConfig(pii_action="off")).enabled
    assert not OutputGuard(OutputGuardConfig(pii_action="off", canaries=("", "  "))).enabled
    assert OutputGuard(OutputGuardConfig(pii_action="off", canaries=(CANARY,))).enabled
