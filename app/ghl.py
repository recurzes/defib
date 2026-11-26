import uuid
from collections import deque

import httpx

from app import config

BASE_URL = "https://services.leadconnectorhq.com"
API_VERSION = "2021-04-15"  # TODO: verify against HighLevel's current API docs
TIMEOUT = httpx.Timeout(10.0)


class GHLRetryable(Exception):
    """Safe to try again later: rate limit, GHL 5xx, or GHL never received the request."""

    def __init__(self, message: str, retry_after: int = 30):
        super().__init__(message)
        self.retry_after = retry_after


class GHLFailed(Exception):
    """Don't retry. `code` is stored as messages.block_reason."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _retry_after(response: httpx.Response) -> int:
    try:
        return max(1, int(response.headers.get("Retry-After", 30)))
    except ValueError:
        return 30


class LiveGHL:
    def __init__(self, token: str, transport: httpx.BaseTransport | None = None):
        self.http = httpx.Client(
            base_url=BASE_URL,
            timeout=TIMEOUT,
            transport=transport,
            headers={"Authorization": f"Bearer {token}", "Version": API_VERSION, "Accept": "application/json"},
        )

    def send_sms(self, ghl_contact_id: str, body: str) -> str:
        try:
            r = self.http.post("/conversations/messages", json={"type": "SMS", "contactId": ghl_contact_id, "message": body})
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as e:
            raise GHLRetryable(f"Could not reach GHL: {e.__class__.__name__}")
        except httpx.TimeoutException:
            # The request went out but no answer came back: GHL may have sent it. Retrying could text twice.
            raise GHLFailed("ghl_timeout", "GHL did not answer in time; the SMS may or may not have been sent")
        except httpx.TransportError as e:
            raise GHLRetryable(f"GHL connection error: {e.__class__.__name__}")
        if r.status_code == 429 or r.status_code >= 500:
            raise GHLRetryable(f"GHL returned {r.status_code}", _retry_after(r))
        if r.is_error:
            raise GHLFailed("ghl_rejected", f"GHL returned {r.status_code}: {r.text[:200]}")
        return r.json()["messageId"]


class MockGHL:
    """Sends nothing; returns fake ids. Keeps the last sends for inspection."""

    def __init__(self):
        self.sent: deque[tuple[str, str]] = deque(maxlen=1000)

    def send_sms(self, ghl_contact_id: str, body: str) -> str:
        self.sent.append((ghl_contact_id, body))
        return f"mock-{uuid.uuid4()}"


_client = MockGHL() if config.GHL_MODE == "mock" else LiveGHL(config.GHL_API_TOKEN)


def get_ghl() -> LiveGHL | MockGHL:
    return _client
