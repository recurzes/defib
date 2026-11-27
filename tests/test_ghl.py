import json

import httpx
import pytest

from app.ghl import GHLFailed, GHLRetryable, LiveGHL, MockGHL


def ghl(handler):
    return LiveGHL("fake-token", transport=httpx.MockTransport(handler))


def test_success_returns_message_id_and_sends_the_right_request():
    seen = {}

    def handler(request):
        seen["request"] = request
        return httpx.Response(201, json={"conversationId": "conv-1", "messageId": "msg-1"})

    assert ghl(handler).send_sms("ghl-1", "Hello") == "msg-1"
    r = seen["request"]
    assert r.url.path == "/conversations/messages"
    assert r.headers["Authorization"] == "Bearer fake-token"
    assert "Version" in r.headers
    assert json.loads(r.content) == {"type": "SMS", "contactId": "ghl-1", "message": "Hello"}


def test_send_email_sends_subject_and_escaped_html(monkeypatch):
    monkeypatch.setattr("app.config.EMAIL_SUBJECT", "A note from Acme")
    seen = {}

    def handler(request):
        seen["request"] = request
        return httpx.Response(201, json={"conversationId": "conv-1", "messageId": "msg-2"})

    assert ghl(handler).send_email("ghl-1", "Hi <Ada> & co") == "msg-2"
    assert seen["request"].url.path == "/conversations/messages"
    assert json.loads(seen["request"].content) == {
        "type": "Email", "contactId": "ghl-1", "subject": "A note from Acme", "html": "Hi &lt;Ada&gt; &amp; co"
    }


def test_send_email_shares_the_error_mapping():
    with pytest.raises(GHLRetryable):
        ghl(lambda r: httpx.Response(503)).send_email("ghl-1", "Hi")
    with pytest.raises(GHLFailed):
        ghl(lambda r: httpx.Response(400)).send_email("ghl-1", "Hi")


def test_429_is_retryable_with_ghl_retry_after():
    with pytest.raises(GHLRetryable) as e:
        ghl(lambda r: httpx.Response(429, headers={"Retry-After": "12"})).send_sms("ghl-1", "Hi")
    assert e.value.retry_after == 12


def test_5xx_is_retryable():
    with pytest.raises(GHLRetryable):
        ghl(lambda r: httpx.Response(502)).send_sms("ghl-1", "Hi")


def test_connect_timeout_is_retryable():
    def handler(request):
        raise httpx.ConnectTimeout("slow", request=request)

    with pytest.raises(GHLRetryable):
        ghl(handler).send_sms("ghl-1", "Hi")


def test_read_timeout_is_not_retried_because_ghl_may_have_sent():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(GHLFailed) as e:
        ghl(handler).send_sms("ghl-1", "Hi")
    assert e.value.code == "ghl_timeout"


def test_4xx_is_not_retryable():
    with pytest.raises(GHLFailed) as e:
        ghl(lambda r: httpx.Response(400, json={"message": "Contact has no phone"})).send_sms("ghl-1", "Hi")
    assert e.value.code == "ghl_rejected"
    assert "400" in str(e.value)


def test_mock_sends_nothing_and_returns_fake_id():
    mock = MockGHL()
    assert mock.send_sms("ghl-1", "Hi").startswith("mock-")
    assert list(mock.sent) == [("ghl-1", "Hi")]


def test_add_tag_sends_the_right_request():
    seen = {}

    def handler(request):
        seen["request"] = request
        return httpx.Response(201, json={"tags": ["defib:interested"]})

    ghl(handler).add_tag("ghl-1", "defib:interested")
    assert seen["request"].url.path == "/contacts/ghl-1/tags"
    assert json.loads(seen["request"].content) == {"tags": ["defib:interested"]}


def test_add_tag_read_timeout_is_retryable_because_tagging_twice_is_harmless():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(GHLRetryable):
        ghl(handler).add_tag("ghl-1", "defib:interested")
    with pytest.raises(GHLFailed):
        ghl(lambda r: httpx.Response(404)).add_tag("ghl-1", "defib:interested")


def test_mock_records_tags():
    mock = MockGHL()
    mock.add_tag("ghl-1", "defib:question")
    assert list(mock.tags) == [("ghl-1", "defib:question")]
