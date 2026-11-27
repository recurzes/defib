import html
import uuid
from collections import deque

import httpx

from app import config

BASE_URL = config.GHL_BASE_URL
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
        r = self._post("/conversations/messages", {"type": "SMS", "contactId": ghl_contact_id, "message": body})
        return r.json()["messageId"]

    def send_email(self, ghl_contact_id: str, body: str) -> str:
        # TODO: verify Email payload fields against HighLevel's conversations API docs
        payload = {"type": "Email", "contactId": ghl_contact_id, "subject": config.EMAIL_SUBJECT, "html": html.escape(body)}
        return self._post("/conversations/messages", payload).json()["messageId"]

    def add_tag(self, ghl_contact_id: str, tag: str) -> None:
        # TODO: verify route and Version header against HighLevel's contacts API docs
        try:
            self._post(f"/contacts/{ghl_contact_id}/tags", {"tags": [tag]})
        except GHLFailed as e:
            if e.code == "ghl_timeout":  # adding the same tag twice is harmless, so a timeout is safe to retry
                raise GHLRetryable(str(e))
            raise

    def _post(self, path: str, payload: dict) -> httpx.Response:
        try:
            r = self.http.post(path, json=payload)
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
        return r


class MockGHL:
    """Sends nothing; returns fake ids. Keeps the last sends and tags for inspection."""

    def __init__(self):
        self.sent: deque[tuple[str, str]] = deque(maxlen=1000)
        self.tags: deque[tuple[str, str]] = deque(maxlen=1000)

    def send_sms(self, ghl_contact_id: str, body: str) -> str:
        self.sent.append((ghl_contact_id, body))
        return f"mock-{uuid.uuid4()}"

    send_email = send_sms

    def add_tag(self, ghl_contact_id: str, tag: str) -> None:
        self.tags.append((ghl_contact_id, tag))


_client = MockGHL() if config.GHL_MODE == "mock" else LiveGHL(config.GHL_API_TOKEN)


def get_ghl() -> LiveGHL | MockGHL:
    return _client
