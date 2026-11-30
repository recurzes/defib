import os

# Fail fast at import so the app refuses to start without required settings.
API_KEY = os.environ.get("API_KEY", "")
if not API_KEY:
    raise RuntimeError("API_KEY environment variable is not set")

DATABASE_URL = os.environ.get("DATABASE_URL", "")
if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL environment variable is not set")

# A contact contacted within this many days is skipped by next-batch.
COOLDOWN_DAYS = int(os.environ.get("COOLDOWN_DAYS", "30"))

# Region used to read phone numbers written without a +country code.
DEFAULT_PHONE_REGION = os.environ.get("DEFAULT_PHONE_REGION", "US")

# "mock" fakes every send (no SMS leaves); "live" calls GHL. No default, so a deploy can't mock by accident.
GHL_MODE = os.environ.get("GHL_MODE", "")
if GHL_MODE not in ("mock", "live"):
    raise RuntimeError("GHL_MODE must be 'mock' or 'live'")
GHL_API_TOKEN = os.environ.get("GHL_API_TOKEN", "")
if GHL_MODE == "live" and not GHL_API_TOKEN:
    raise RuntimeError("GHL_API_TOKEN environment variable is not set (required when GHL_MODE=live)")
# GHL API base URL (optional). Only change it for failure drills, e.g. a dead address to simulate GHL being down.
GHL_BASE_URL = os.environ.get("GHL_BASE_URL", "https://services.leadconnectorhq.com")
# "sms" (default) or "email": email goes to the GHL contact's email, e.g. in a sandbox that can't send SMS.
MESSAGE_CHANNEL = os.environ.get("MESSAGE_CHANNEL", "sms")
if MESSAGE_CHANNEL not in ("sms", "email"):
    raise RuntimeError("MESSAGE_CHANNEL must be 'sms' or 'email'")

# Appended server-side to every message; the AI never writes it.
BUSINESS_NAME = os.environ.get("BUSINESS_NAME", "")
if not BUSINESS_NAME:
    raise RuntimeError("BUSINESS_NAME environment variable is not set")
EMAIL_SUBJECT = os.environ.get("EMAIL_SUBJECT", f"A note from {BUSINESS_NAME}")
# Plain hyphen, not an em dash: one non-GSM character makes the whole SMS cost ~2x the segments.
OPT_OUT_LINE = os.environ.get("OPT_OUT_TEMPLATE", "- {business}. Reply STOP to opt out.").format(business=BUSINESS_NAME)
if "STOP" not in OPT_OUT_LINE:
    raise RuntimeError("OPT_OUT_TEMPLATE must tell people to reply STOP")
