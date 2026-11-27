import uuid

from tests.test_messages import campaign, contact


def seed(db, camp, n, direction="outbound", status=None, block_reason=None, intent=None, dry_run=False,
         at="2026-11-26 15:00+00"):
    cont = contact(db, n)
    db.execute(
        """insert into messages (campaign_id, contact_id, direction, body, status, block_reason, intent, dry_run, created_at)
           values (%s, %s, %s, 'x', %s, %s, %s, %s, %s)""",
        [camp, cont, direction, status, block_reason, intent, dry_run, at],
    )


def test_counts_every_status_and_intent(db, client):
    camp, other = campaign(db), campaign(db)
    seed(db, camp, 1, status="sent")
    seed(db, camp, 2, status="sent")
    seed(db, camp, 3, status="blocked", block_reason="opted_out")
    seed(db, camp, 4, status="blocked", block_reason="opted_out", dry_run=True)
    seed(db, camp, 5, status="failed", block_reason="ghl_rejected")
    seed(db, camp, 6, status="queued", dry_run=True)
    seed(db, camp, 7, status="queued")  # live send with an unknown outcome: not counted as sent
    seed(db, camp, 8, direction="inbound", intent="opt_out")
    seed(db, camp, 9, direction="inbound", intent="interested")
    seed(db, camp, 10, direction="inbound", intent="question")
    seed(db, camp, 11, direction="inbound")  # not classified yet
    seed(db, other, 12, status="sent")  # another campaign

    r = client.get(f"/campaigns/{camp}/stats")
    assert r.status_code == 200, r.text
    s = r.json()
    assert {k: s[k] for k in ("sent", "blocked", "failed", "dry_run", "replies", "opt_outs", "interested")} == {
        "sent": 2, "blocked": 2, "failed": 1, "dry_run": 1, "replies": 4, "opt_outs": 1, "interested": 1,
    }
    assert s["blocked_reasons"] == {"opted_out": 2}
    assert s["date"] is None


def test_date_filter_uses_the_campaign_timezone(db, client):
    camp = campaign(db)
    db.execute("update campaigns set timezone = 'America/New_York' where id = %s", [camp])
    seed(db, camp, 1, status="sent", at="2026-11-26 15:00+00")  # Nov 26 in New York
    seed(db, camp, 2, status="sent", at="2026-11-27 03:00+00")  # still Nov 26 in New York (22:00)
    seed(db, camp, 3, status="sent", at="2026-11-27 15:00+00")  # Nov 27
    assert client.get(f"/campaigns/{camp}/stats", params={"date": "2026-11-26"}).json()["sent"] == 2
    assert client.get(f"/campaigns/{camp}/stats", params={"date": "2026-11-27"}).json()["sent"] == 1
    assert client.get(f"/campaigns/{camp}/stats").json()["sent"] == 3


def test_empty_campaign_and_unknown_campaign(db, client):
    s = client.get(f"/campaigns/{campaign(db)}/stats").json()
    assert s["sent"] == 0 and s["blocked_reasons"] == {}
    assert client.get(f"/campaigns/{uuid.uuid4()}/stats").status_code == 404
    assert client.get(f"/campaigns/{campaign(db)}/stats", params={"date": "not-a-date"}).status_code == 422
