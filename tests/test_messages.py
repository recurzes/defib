import uuid

import pytest

from app.eligibility import eligible_contacts
from app.ghl import GHLFailed, GHLRetryable, get_ghl
from app.main import app

OPT_OUT = "- Acme Lawn Care. Reply STOP to opt out."
DRAFT = "Hi Ada, hope the gutters have held up well since our last visit!"


class FakeGHL:
    def __init__(self):
        self.calls = []
        self.tags = []
        self.emails = []
        self.error = None

    def send_sms(self, ghl_contact_id, body):
        self.calls.append((ghl_contact_id, body))
        if self.error:
            raise self.error
        return f"ghl-msg-{len(self.calls)}"

    def send_email(self, ghl_contact_id, body):
        self.emails.append((ghl_contact_id, body))
        return self.send_sms(ghl_contact_id, body)

    def add_tag(self, ghl_contact_id, tag):
        self.tags.append((ghl_contact_id, tag))
        if self.error:
            raise self.error


@pytest.fixture
def ghl():
    fake = FakeGHL()
    app.dependency_overrides[get_ghl] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_ghl)


def campaign(db, dry_run=False, status="active"):
    return str(db.execute(
        "insert into campaigns (name, daily_limit, timezone, dry_run, status, window_start, window_end) "
        "values ('t', 10, 'UTC', %s, %s, '00:00', '23:59:59') returning id",
        [dry_run, status],
    ).fetchone()["id"])


def contact(db, n=1, name="Ada Example", last_service="gutter cleaning"):
    return str(db.execute(
        "insert into contacts (ghl_contact_id, name, phone, last_service) values (%s, %s, %s, %s) returning id",
        [f"ghl-{n}", name, f"+1202555{n:04d}", last_service],
    ).fetchone()["id"])


def send(client, camp, cont, draft=DRAFT):
    return client.post("/messages", json={"campaign_id": camp, "contact_id": cont, "draft": draft})


def outbound(db, camp, cont):
    return db.execute(
        "select * from messages where campaign_id = %s and contact_id = %s and direction = 'outbound'", [camp, cont]
    ).fetchall()


def test_happy_path_sends_stores_and_marks_contact(db, client, ghl):
    camp, cont = campaign(db), contact(db)
    r = send(client, camp, cont)
    assert r.status_code == 200, r.text
    msg = r.json()
    assert msg["status"] == "sent" and msg["ghl_message_id"] == "ghl-msg-1"
    assert msg["body"] == f"{DRAFT} {OPT_OUT}"
    assert msg["fallback_reason"] is None and msg["dry_run"] is False
    assert ghl.calls == [("ghl-1", f"{DRAFT} {OPT_OUT}")]
    c = db.execute("select status, last_contact_at from contacts where id = %s", [cont]).fetchone()
    assert c["status"] == "contacted" and c["last_contact_at"] is not None


def test_email_channel_sends_through_send_email(db, client, ghl, monkeypatch):
    monkeypatch.setattr("app.config.MESSAGE_CHANNEL", "email")
    camp, cont = campaign(db), contact(db)
    r = send(client, camp, cont)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "sent"
    assert ghl.emails == [("ghl-1", f"{DRAFT} {OPT_OUT}")]


def test_repeat_call_returns_stored_result_and_sends_nothing(db, client, ghl):
    camp, cont = campaign(db), contact(db)
    first = send(client, camp, cont).json()
    again = send(client, camp, cont, draft="A different draft")
    assert again.status_code == 200
    assert again.json() == first
    assert len(ghl.calls) == 1
    assert len(outbound(db, camp, cont)) == 1


def test_opted_out_contact_is_blocked_and_stored(db, client, ghl):
    camp, cont = campaign(db), contact(db)
    db.execute("insert into opt_outs (phone, source) values ('+12025550001', 'reply')")  # STOP landed mid-batch
    r = send(client, camp, cont)
    assert r.status_code == 422
    assert r.json()["code"] == "opted_out"
    assert ghl.calls == []
    [row] = outbound(db, camp, cont)
    assert (row["status"], row["block_reason"]) == ("blocked", "opted_out")
    assert send(client, camp, cont).json()["code"] == "opted_out"  # repeat returns the same


def test_bad_draft_uses_fallback_and_records_reason(db, client, ghl):
    camp, cont = campaign(db), contact(db)
    r = send(client, camp, cont, draft="Book now at acmelawn.com and get 20% off!")
    assert r.status_code == 200
    msg = r.json()
    assert msg["status"] == "sent"
    assert msg["fallback_reason"] == "contains_link"
    assert msg["body"].startswith("Hi Ada, it's been a while since your last gutter cleaning.")
    assert ghl.calls[0][1] == msg["body"]


def test_ghl_rate_limit_returns_503_with_retry_hint_and_retry_sends(db, client, ghl):
    camp, cont = campaign(db), contact(db)
    ghl.error = GHLRetryable("GHL returned 429", retry_after=12)
    r = send(client, camp, cont)
    assert r.status_code == 503
    assert r.headers["Retry-After"] == "12"
    assert r.json()["code"] == "ghl_unavailable"
    [row] = outbound(db, camp, cont)
    assert (row["status"], row["block_reason"]) == ("failed", "ghl_unavailable")

    ghl.error = None  # n8n retries with backoff
    r = send(client, camp, cont)
    assert r.status_code == 200
    assert r.json()["status"] == "sent" and r.json()["block_reason"] is None
    assert len(ghl.calls) == 2


def test_ghl_rejection_is_422_and_never_retried(db, client, ghl):
    camp, cont = campaign(db), contact(db)
    ghl.error = GHLFailed("ghl_rejected", "GHL returned 400: no phone")
    r = send(client, camp, cont)
    assert r.status_code == 422 and r.json()["code"] == "ghl_rejected"
    ghl.error = None
    assert send(client, camp, cont).status_code == 422
    assert len(ghl.calls) == 1


def test_send_in_progress_is_not_sent_again(db, client, ghl):
    camp, cont = campaign(db), contact(db)
    # A live row still 'queued' = another call is mid-send, or a send crashed with an unknown outcome.
    db.execute(
        "insert into messages (campaign_id, contact_id, direction, body, status) values (%s, %s, 'outbound', 'x', 'queued')",
        [camp, cont],
    )
    r = send(client, camp, cont)
    assert r.status_code == 503 and r.json()["code"] == "send_in_progress"
    assert ghl.calls == []


def test_paused_campaign_is_422_and_stores_nothing(db, client, ghl):
    camp, cont = campaign(db, status="paused"), contact(db)
    r = send(client, camp, cont)
    assert r.status_code == 422 and r.json()["code"] == "campaign_paused"
    assert outbound(db, camp, cont) == []
    assert ghl.calls == []


def test_unknown_contact_or_campaign_is_422(db, client, ghl):
    camp, cont = campaign(db), contact(db)
    assert send(client, camp, str(uuid.uuid4())).json()["code"] == "contact_not_found"
    assert send(client, str(uuid.uuid4()), cont).json()["code"] == "campaign_not_found"
    assert ghl.calls == []


def test_dry_run_stores_drafts_and_blocked_rows_without_sending(db, client, ghl):
    camp = campaign(db, dry_run=True)
    ok, bad, out = contact(db, 1), contact(db, 2), contact(db, 3)
    db.execute("insert into opt_outs (phone, source) values ('+12025550003', 'reply')")

    r = send(client, camp, ok)
    assert r.status_code == 200
    assert (r.json()["status"], r.json()["dry_run"], r.json()["ghl_message_id"]) == ("queued", True, None)
    assert send(client, camp, bad, draft="Only $49!").json()["fallback_reason"] == "contains_price"
    assert send(client, camp, out).json()["code"] == "opted_out"

    assert ghl.calls == []
    rows = db.execute("select status, block_reason, dry_run from messages order by contact_id").fetchall()
    assert all(r["dry_run"] for r in rows) and len(rows) == 3
    assert {(r["status"], r["block_reason"]) for r in rows} == {("queued", None), ("blocked", "opted_out")}
    assert db.execute("select count(*) from contacts where status = 'eligible' and last_contact_at is null").fetchone()["count"] == 3
    assert send(client, camp, ok).json()["dry_run"] is True  # repeat in dry run returns the stored draft
    assert ghl.calls == []


def test_going_live_after_dry_run_replaces_the_draft_and_sends(db, client, ghl):
    camp, cont = campaign(db, dry_run=True), contact(db)
    send(client, camp, cont)
    db.execute("update campaigns set dry_run = false where id = %s", [camp])

    from datetime import UTC, datetime
    assert [c["id"] for c in eligible_contacts(db, camp, datetime.now(UTC), 10)] == [uuid.UUID(cont)]

    r = send(client, camp, cont)
    assert r.status_code == 200
    assert (r.json()["status"], r.json()["dry_run"]) == ("sent", False)
    assert len(ghl.calls) == 1 and len(outbound(db, camp, cont)) == 1


def test_dry_run_rows_do_not_use_up_the_live_daily_limit(db, client, ghl):
    from datetime import UTC, datetime

    camp = campaign(db, dry_run=True)
    db.execute("update campaigns set daily_limit = 1 where id = %s", [camp])
    a, b = contact(db, 1), contact(db, 2)
    send(client, camp, a)
    assert [c["id"] for c in eligible_contacts(db, camp, datetime.now(UTC), 10)] == []  # limit used in dry run
    db.execute("update campaigns set dry_run = false where id = %s", [camp])
    assert len(eligible_contacts(db, camp, datetime.now(UTC), 10)) == 1  # live: dry row ignored


def test_concurrent_calls_send_only_once(db, client, ghl):
    import threading
    import time

    camp, cont = campaign(db), contact(db)
    real_send = ghl.send_sms

    def slow_send(ghl_contact_id, body):
        time.sleep(0.5)  # keep the first send in flight while the second call arrives
        return real_send(ghl_contact_id, body)

    ghl.send_sms = slow_send
    results = []
    threads = [threading.Thread(target=lambda: results.append(send(client, camp, cont))) for _ in range(2)]
    for t in threads:
        t.start()
        time.sleep(0.1)
    for t in threads:
        t.join()

    assert len(ghl.calls) == 1
    assert sorted(r.status_code for r in results) == [200, 503]  # the second sees the send in progress
    assert len(outbound(db, camp, cont)) == 1
