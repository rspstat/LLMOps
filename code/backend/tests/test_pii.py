"""PII and credential detection. Every value is a dummy; credentials are assembled at run time so
that no committed file contains something a secret scanner would flag."""

import pytest

from guards.pii import PII_KINDS, Masker, count_kinds, find_pii

# 0s in the serial part: no real registration or phone number looks like this.
RRN = "990101-1000007"
CARD = "4111 1111 1111 1111"  # the well-known Visa test number
SECRETS = {
    "openai": "sk-" + "a1B2" * 8,
    "aws": "AKIA" + "ABCD2345" * 2,
    "github": "ghp_" + "x9Y8" * 9,
    "slack": "xoxb-" + "1234567890-abcdef",
    "google": "AIza" + "a" * 35,
    "jwt": ".".join(["eyJ" + "a" * 12, "eyJ" + "b" * 12, "c" * 16]),
    "pem": "-----BEGIN RSA " + "PRIVATE KEY-----\nMIIE\n-----END RSA PRIVATE KEY-----",
}


def kinds_in(text: str) -> list[str]:
    return [m.kind for m in find_pii(text)]


def values_in(text: str) -> list[str]:
    return [text[m.start : m.end] for m in find_pii(text)]


@pytest.mark.parametrize("name", SECRETS)
def test_detects_credentials(name):
    text = f"use {SECRETS[name]} for this"
    assert kinds_in(text) == ["secret"]
    assert values_in(text) == [SECRETS[name]]


@pytest.mark.parametrize(
    "text",
    [
        RRN,
        "9901011000007",  # without the dash
        "990101 1000007",
        "880229-2000003",
        "050505-3000001",  # born 2000s
        "750315-5000002",  # foreigner registration digit
    ],
)
def test_detects_resident_registration_numbers(text):
    assert values_in(f"주민번호는 {text}입니다") == [text]
    assert kinds_in(f"주민번호는 {text}입니다") == ["rrn"]


@pytest.mark.parametrize(
    "text",
    [
        "991301-1000007",  # month 13
        "990132-1000007",  # day 32
        "990101-9000007",  # digit 9 is not a gender code
        "1700000000000",  # millisecond timestamp: month 00
        "990101-10000071",  # one digit too many
    ],
)
def test_ignores_numbers_that_are_not_registration_numbers(text):
    assert "rrn" not in kinds_in(text)


@pytest.mark.parametrize(
    "text",
    [
        CARD,
        "4111-1111-1111-1111",
        "4111111111111111",
        "5555 5555 5555 4444",
        "378282246310005",  # Amex test number, 15 digits
    ],
)
def test_detects_card_numbers_by_luhn(text):
    assert values_in(f"card {text} please") == [text]
    assert kinds_in(f"card {text} please") == ["card"]


@pytest.mark.parametrize(
    "text",
    [
        "4111 1111 1111 1112",  # Luhn fails
        "1234 5678 9012 3452",  # starts with 1
        "0000 0000 0000 0000",
        "ISBN 978-3-16-148410-0",
        "order 20261125000123",
    ],
)
def test_ignores_numbers_that_are_not_cards(text):
    assert "card" not in kinds_in(text)


@pytest.mark.parametrize(
    ("text", "card"),
    [
        ("990101-1000007 4111 1111 1111 1111", CARD),  # an id right before it
        ("4111 1111 1111 1111 123", CARD),  # a security code right after it
        ("1234 5555 5555 5555 4444", "5555 5555 5555 4444"),
    ],
)
def test_a_neighbouring_number_does_not_hide_a_card(text, card):
    found = [m for m in find_pii(text) if m.kind == "card"]
    assert [text[m.start : m.end] for m in found] == [card]


def test_a_list_of_unrelated_short_numbers_is_not_a_card():
    assert find_pii("scores: 45 12 38 91 27 64 53 88 19 70") == []


@pytest.mark.parametrize(
    "text",
    [
        "hong.gildong@example.com",
        "a_b+tag@mail.example.co.kr",
        "x@sub-domain.example.org",
    ],
)
def test_detects_email_even_with_a_korean_particle_attached(text):
    assert values_in(f"{text}으로 보내 주세요.") == [text]
    assert values_in(f"Write to {text}.") == [text]


@pytest.mark.parametrize("text", ["user@localhost", "@handle", "a@b", "price@10"])
def test_ignores_non_addresses(text):
    assert "email" not in kinds_in(text)


@pytest.mark.parametrize(
    "text",
    [
        "010-0000-1234",
        "01000001234",
        "010 0000 1234",
        "+82 10-0000-1234",
        "02-000-1234",
        "031-000-1234",
        "070-0000-1234",
        "(415) 555-0100",
        "415-555-0100",
        "+1 415-555-0100",
    ],
)
def test_detects_phone_numbers(text):
    assert values_in(f"연락처 {text}번") == [text]
    assert kinds_in(f"연락처 {text}번") == ["phone"]


@pytest.mark.parametrize(
    "text",
    [
        "2026-11-25",
        "version 1.2.3.4567",
        "총 1,234,567원",
        "0212345678",  # a landline needs separators
        "pi is 3.14159265358979",
        "range(100, 999) and 400 items",
        "방 번호 101-1234",
    ],
)
def test_ignores_ordinary_numbers(text):
    assert find_pii(text) == []


@pytest.mark.parametrize(
    "text",
    [
        "０１０－００００－１２３４",  # full-width digits and dashes
        "010\u200b-0000-\u200b1234",  # zero-width spaces
        "hong\u200d@example.com",
    ],
)
def test_obfuscated_values_are_found_and_the_span_covers_the_original(text):
    matches = find_pii(f"<{text}>")
    assert len(matches) == 1
    assert f"<{text}>"[matches[0].start : matches[0].end] == text


def test_overlapping_matches_keep_the_higher_priority_kind():
    # A secret containing something that also looks like an address stays one secret.
    secret = "sk-" + "user@example.com".replace("@", "_").replace(".", "_") + "a" * 20
    assert kinds_in(secret) == ["secret"]
    # An RRN is not additionally reported as a card or a phone number.
    assert kinds_in(f"{RRN} {CARD}") == ["rrn", "card"]


def test_matches_are_in_reading_order_and_counted():
    text = f"mail hong@example.com, call 010-0000-1234, mail kim@example.com, id {RRN}"
    matches = find_pii(text)
    assert [m.kind for m in matches] == ["email", "phone", "email", "rrn"]
    assert count_kinds(matches) == {"email": 2, "phone": 1, "rrn": 1}


def test_kinds_can_be_restricted_and_unknown_kinds_are_rejected():
    text = f"hong@example.com {CARD}"
    assert [m.kind for m in find_pii(text, ("card",))] == ["card"]
    assert find_pii(text, ()) == []
    with pytest.raises(ValueError, match="unknown PII kinds: passport"):
        find_pii(text, ("passport",))
    assert set(PII_KINDS) == {"secret", "rrn", "card", "email", "phone"}


# ---------------------------------------------------------------------------- Masker


def test_masker_numbers_values_and_restores_them():
    text = "hong@example.com, kim@example.com, again hong@example.com, 010-0000-1234"
    masker = Masker([text])
    masked = masker.mask(text)

    assert masked == "[EMAIL_1], [EMAIL_2], again [EMAIL_1], [PHONE_1]"
    assert masker.counts == {"email": 3, "phone": 1}
    assert masker.restore("Mail [EMAIL_2] and [EMAIL_1].") == (
        "Mail kim@example.com and hong@example.com."
    )


def test_masker_shares_numbering_across_messages():
    texts = ["I am hong@example.com", "so reply to hong@example.com or kim@example.com"]
    masker = Masker(texts)
    assert [masker.mask(t) for t in texts] == [
        "I am [EMAIL_1]",
        "so reply to [EMAIL_1] or [EMAIL_2]",
    ]


def test_masker_never_reuses_a_placeholder_the_user_wrote():
    text = "literal [EMAIL_1] stays; hong@example.com is hidden"
    masker = Masker([text])
    masked = masker.mask(text)
    assert masked == "literal [EMAIL_1] stays; [EMAIL_2] is hidden"
    assert masker.restore(masked) == text


def test_masker_leaves_unknown_placeholders_alone_and_text_without_pii_unchanged():
    masker = Masker(["nothing here"])
    assert masker.mask("nothing here") == "nothing here"
    assert masker.restore("[EMAIL_9] and [PHONE_1]") == "[EMAIL_9] and [PHONE_1]"
    assert not masker.counts
