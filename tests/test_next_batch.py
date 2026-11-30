import uuid
from datetime import UTC, datetime, timedelta

from app.eligibility import eligible_contacts

NOW = datetime(2026, 11, 26, 15, 0, tzinfo=UTC)  # 15:00 UTC: inside a 9-18 UTC window


def campaign(db, **kw):
    v = {"daily_limit": 100, "timezone": "UTC", "status": "active"} | kw
    return db.execute(
        "insert into campaigns (name, daily_limit, timezone, status) values ('t', %(daily_limit)s, %(timezone)s, %(status)s) returning id",
        v,
    ).fetchone()["id"]


def contact(db, n, **kw):
    v = {"ghl": f"ghl-{n}", "phone": f"+1202555{n:04d}", "timezone": None, "last_contact_at": None} | kw
    return db.execute(
        "insert into contacts (ghl_contact_id, phone, timezone, last_contact_at) values (%(ghl)s, %(phone)s, %(timezone)s, %(last_contact_at)s) returning id",
        v,
    ).fetchone()["id"]


def outbound(db, camp, cont, status="sent", at=NOW):
    db.execute(
        "insert into messages (campaign_id, contact_id, direction, body, status, created_at) values (%s, %s, 'outbound', 'hi', %s, %s)",
        [camp, cont, status, at],
    )


def ids(db, camp, limit=100, now=NOW):
    return {c["id"] for c in eligible_contacts(db, camp, now, limit)}


def test_returns_fields_the_drafting_step_needs(db):
    camp = campaign(db)
    contact(db, 1, last_contact_at=NOW - timedelta(days=90))
    [c] = eligible_contacts(db, camp, NOW, 10)
    assert {"id", "name", "phone", "timezone", "last_service", "last_contact_at", "days_since_last_contact"} <= set(c)
    assert c["days_since_last_contact"] == 90
    assert c["timezone"] == "UTC"  # falls back to the campaign's timezone


def test_opted_out_contact_is_excluded(db):
    camp = campaign(db)
    keep, out = contact(db, 1), contact(db, 2)
    db.execute("insert into opt_outs (phone, source) values ('+12025550002', 'reply')")
    assert ids(db, camp) == {keep}


def test_contact_inside_cooldown_is_excluded(db):
    camp = campaign(db)
    recent = contact(db, 1, last_contact_at=NOW - timedelta(days=10))
    old = contact(db, 2, last_contact_at=NOW - timedelta(days=31))
    assert ids(db, camp) == {old}


def test_contact_already_messaged_in_this_campaign_is_excluded(db):
    camp, other = campaign(db), campaign(db)
    done, fresh = contact(db, 1), contact(db, 2)
    outbound(db, camp, done, status="failed")
    outbound(db, other, fresh)  # a message in another campaign doesn't count here
    assert ids(db, camp) == {fresh}


def test_send_that_failed_because_ghl_was_down_is_offered_again(db):
    # Drill 23: GHL outage → n8n gives up → campaign paused. After resuming, those contacts must come back.
    camp = campaign(db)
    retry, rejected, unknown = contact(db, 1), contact(db, 2), contact(db, 3)
    for cont, reason in ((retry, "ghl_unavailable"), (rejected, "ghl_rejected"), (unknown, "ghl_timeout")):
        db.execute(
            "insert into messages (campaign_id, contact_id, direction, body, status, block_reason) "
            "values (%s, %s, 'outbound', 'hi', 'failed', %s)",
            [camp, cont, reason],
        )
    assert ids(db, camp) == {retry}  # rejected: never retry; timeout: may already have been sent


def test_daily_limit_reached_returns_empty(db):
    camp = campaign(db, daily_limit=2)
    a, b, c = contact(db, 1), contact(db, 2), contact(db, 3)
    outbound(db, camp, a)
    outbound(db, camp, b, status="queued")
    assert ids(db, camp) == set()


def test_daily_limit_partly_used_returns_only_remainder(db):
    camp = campaign(db, daily_limit=3)
    sent = contact(db, 1)
    for n in range(2, 7):
        contact(db, n)
    outbound(db, camp, sent)
    assert len(ids(db, camp, limit=10)) == 2


def test_daily_limit_ignores_yesterday_blocked_and_failed(db):
    camp = campaign(db, daily_limit=1)
    a, b, c, d = (contact(db, n) for n in range(1, 5))
    outbound(db, camp, a, at=NOW - timedelta(days=1))
    outbound(db, camp, b, status="blocked")
    outbound(db, camp, c, status="failed")
    assert ids(db, camp) == {d}


def test_daily_limit_day_follows_campaign_timezone(db):
    # 15:00 UTC on Nov 26 is 00:00 Nov 27 in Kiritimati (UTC+14): a message at 09:00 UTC was "yesterday" there.
    camp = campaign(db, daily_limit=1, timezone="Pacific/Kiritimati")
    a, b = contact(db, 1, timezone="UTC"), contact(db, 2, timezone="UTC")
    outbound(db, camp, a, at=NOW.replace(hour=9))
    assert ids(db, camp) == {b}


def test_contact_outside_local_send_window_is_excluded(db):
    camp = campaign(db)
    inside = contact(db, 1, timezone="Europe/London")  # 15:00
    outside = contact(db, 2, timezone="Asia/Tokyo")  # 00:00 next day
    no_tz = contact(db, 3)  # uses campaign UTC: 15:00
    assert ids(db, camp) == {inside, no_tz}
    assert ids(db, camp, now=NOW.replace(hour=20)) == set()  # 20:00 UTC: everyone but Tokyo (05:00) is past 18:00


def test_paused_campaign_returns_nothing(db):
    camp = campaign(db, status="paused")
    contact(db, 1)
    assert eligible_contacts(db, camp, NOW, 10) == []


def test_n_caps_the_result(db):
    camp = campaign(db)
    for n in range(1, 6):
        contact(db, n)
    assert len(ids(db, camp, limit=3)) == 3


def test_replied_and_converted_contacts_are_excluded(db):
    camp = campaign(db)
    keep = contact(db, 1)
    for n, status in [(2, "replied"), (3, "converted"), (4, "opted_out")]:
        db.execute("update contacts set status = %s where id = %s", [status, contact(db, n)])
    assert ids(db, camp) == {keep}


def test_unknown_campaign_returns_none(db):
    assert eligible_contacts(db, uuid.uuid4(), NOW, 10) is None


def test_endpoint(db, client):
    camp = db.execute(
        "insert into campaigns (name, daily_limit, timezone, window_start, window_end) values ('t', 5, 'UTC', '00:00', '23:59:59') returning id"
    ).fetchone()["id"]
    contact(db, 1)
    r = client.get(f"/campaigns/{camp}/next-batch", params={"limit": 10})
    assert r.status_code == 200
    assert len(r.json()["contacts"]) == 1
    assert client.get(f"/campaigns/{camp}/next-batch").status_code == 422  # limit required
    assert client.get(f"/campaigns/{camp}/next-batch", params={"limit": 0}).status_code == 422
    assert client.get(f"/campaigns/{uuid.uuid4()}/next-batch", params={"limit": 10}).status_code == 404
