import os

# Fail fast at import so the app refuses to start without a key.
API_KEY = os.environ.get("API_KEY", "")
if not API_KEY:
    raise RuntimeError("API_KEY environment variable is not set")
