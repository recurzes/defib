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
