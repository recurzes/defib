import pytest

from app.drafts import MAX_LENGTH, fallback, finalize, validate, with_opt_out

OPT_OUT = "- Acme Lawn Care. Reply STOP to opt out."
CLEAN = "Hi Ada, it's been a while since we cleaned your gutters. Hope the new season is treating you well!"


def test_clean_draft_passes():
    assert validate(CLEAN) is None


@pytest.mark.parametrize(
    "draft, reason",
    [
        ("", "empty"),
        ("   ", "empty"),
        ("Book at http://example.com today", "contains_link"),
        ("Book at https://example.com today", "contains_link"),
        ("Visit www.example.com for details", "contains_link"),
        ("Visit acmelawn.com for details", "contains_link"),
        ("Email us at hello@acme.co anytime", "contains_link"),
        ("A tune-up is only $49 this week", "contains_price"),
        ("A tune-up is only 49 dollars", "contains_price"),
        ("Get 20% off your next visit", "contains_offer"),
        ("Your next inspection is free", "contains_offer"),
        ("We have a great deal for you", "contains_offer"),
        ("Ask about our discount", "contains_offer"),
        ("word " * 60, "too_long"),
    ],
)
def test_bad_drafts_are_rejected(draft, reason):
    assert validate(draft) == reason


def test_length_cap_counts_the_opt_out_line():
    room = MAX_LENGTH - len(" " + OPT_OUT)
    assert validate("a" * room) is None
    assert validate("a" * (room + 1)) == "too_long"


def test_opt_out_line_is_always_appended():
    assert with_opt_out(CLEAN) == f"{CLEAN} {OPT_OUT}"
    for draft in [CLEAN, "", "Visit acmelawn.com", "word " * 60]:
        body, _ = finalize(draft, "Ada Example", "gutter cleaning")
        assert body.endswith(OPT_OUT)
        assert len(body) <= MAX_LENGTH


def test_clean_draft_is_used_as_is():
    assert finalize(CLEAN, "Ada", "gutter cleaning") == (f"{CLEAN} {OPT_OUT}", None)


def test_bad_draft_uses_template_and_reports_why():
    body, reason = finalize("Get 20% off today!", "Ada Example", "gutter cleaning")
    assert reason == "contains_offer"
    assert body == f"Hi Ada, it's been a while since your last gutter cleaning. Just checking in to see how things are going. {OPT_OUT}"


@pytest.mark.parametrize(
    "name, service, expected",
    [
        (None, "lawn care", "Hi there, it's been a while since your last lawn care."),
        ("Ben", None, "Hi Ben, it's been a while since we last spoke."),
        ("  ", "", "Hi there, it's been a while since we last spoke."),
        ("Ben", "Premium plan $99", "Hi Ben, it's been a while since we last spoke."),  # unsafe field dropped
        ("Ben", "x" * 300, "Hi Ben, it's been a while since we last spoke."),
    ],
)
def test_template_reads_well_with_missing_or_unsafe_fields(name, service, expected):
    text = fallback(name, service)
    assert text.startswith(expected)
    assert validate(text) is None
