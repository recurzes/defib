import re

from app import config

MAX_LENGTH = 306  # two GSM-7 SMS segments, counted with the opt-out line included

LINK = re.compile(r"https?://|www\.|\b[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}\b", re.IGNORECASE)
PRICE = re.compile(r"[$€£¥₱]\s?\d|\d\s?(usd|dollars?|bucks|eur|euros?|php|pesos?)\b", re.IGNORECASE)
OFFER = re.compile(
    r"\d\s?%|\bpercent\b|\b(free|discount\w*|deals?|offer\w*|promo\w*|coupons?|vouchers?|sale|savings?|rebates?|bogo)\b",
    re.IGNORECASE,
)


def with_opt_out(text: str) -> str:
    return f"{text.strip()} {config.OPT_OUT_LINE}"


def validate(draft: str) -> str | None:
    """None if the draft may be sent, else a short reason code (stored as fallback_reason)."""
    draft = draft.strip()
    if not draft:
        return "empty"
    if LINK.search(draft):
        return "contains_link"
    if PRICE.search(draft):
        return "contains_price"
    if OFFER.search(draft):
        return "contains_offer"
    if len(with_opt_out(draft)) > MAX_LENGTH:
        return "too_long"
    return None


GENERIC = "Hi there, it's been a while since we last spoke. Just checking in to see how things are going."
if validate(GENERIC):
    raise RuntimeError("BUSINESS_NAME / OPT_OUT_TEMPLATE are too long to fit an SMS")


def fallback(name: str | None, last_service: str | None) -> str:
    """Plain template from safe fields; drops any field that would make it fail validation."""
    first = name.split()[0] if name and name.split() else None
    greeting = f"Hi {first}," if first else "Hi there,"
    candidates = [f"{greeting} it's been a while since we last spoke. Just checking in to see how things are going.", GENERIC]
    if last_service:
        candidates.insert(0, f"{greeting} it's been a while since your last {last_service}. Just checking in to see how things are going.")
    return next(c for c in candidates if validate(c) is None)


def finalize(draft: str, name: str | None, last_service: str | None) -> tuple[str, str | None]:
    """The SMS to send (opt-out line included) and the fallback reason, if the template replaced the draft."""
    reason = validate(draft)
    return with_opt_out(fallback(name, last_service) if reason else draft), reason
