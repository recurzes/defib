import json
import uuid
from pathlib import Path

import pytest

from app.ghl import GHLFailed, GHLRetryable
from app.replies import is_stop
from tests.test_messages import campaign, contact, ghl, send  # noqa: F401  (ghl is a fixture)

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "ghl_inbound_message.json").read_text())


def reply(client, body=None, **kw):
    # The mapping n8n does from GHL's webhook to POST /replies.
    payload = {
        "ghl_contact_id": FIXTURE["contactId"],
        "phone": FIXTURE["phone"],
        "body": FIXTURE["body"] if body is None else body,
        "ghl_message_id": FIXTURE["messageId"],
    } | kw
    return client.post("/replies", json=payload)


def contact_status(db, cont):
    return db.execute("select status from contacts where id = %s", [cont]).fetchone()["status"]


def opted_out(db, phone="+12025550001"):
    return db.execute("select 1 from opt_outs where phone = %s", [phone]).fetchone() is not None


@pytest.mark.parametrize("text", ["STOP", " stop ", "Stop!", "stopall", "UNSUBSCRIBE", "cancel", "End", "quit.",
                                  "Stop please", "stop texting me"])
def test_stop_keywords(text):
    assert is_stop(text)


@pytest.mark.parametrize("text", ["Yes, interested!", "End of the month works", "Can I cancel my booking?",
                                  "Please don't stop", "nonstop", "", "Quit smoking last year, ha"])
def test_not_stop_keywords(text):
    assert not is_stop(text)


def test_normal_reply_is_stored_and_matched_to_the_campaign(db, client, ghl):
    camp, cont = campaign(db), contact(db)
    send(client, camp, cont)
    r = reply(client)
    assert r.status_code == 201, r.text
    row = r.json()
    assert row["opt_out"] is False and row["contact_name"] == "Ada Example"
    assert (row["direction"], row["body"], row["intent"]) == ("inbound", FIXTURE["body"], None)
    assert (row["campaign_id"], row["contact_id"]) == (camp, cont)
    assert (row["ghl_message_id"], row["from_phone"]) == ("msg-fake-0001", "+12025550001")
    assert contact_status(db, cont) == "replied"
    assert not opted_out(db)


def test_stop_records_opt_out_before_the_call_returns(db, client, ghl):
    camp, cont = campaign(db), contact(db)
    send(client, camp, cont)
    r = reply(client, " stop ")
    assert r.status_code == 201
    assert r.json()["opt_out"] is True and r.json()["intent"] == "opt_out"
    assert opted_out(db)
    assert contact_status(db, cont) == "opted_out"


def test_matches_contact_by_phone_in_any_format(db, client, ghl):
    cont = contact(db)
    r = reply(client, "STOP", ghl_contact_id=None, phone="(202) 555-0001")
    assert r.json()["contact_id"] == cont and r.json()["campaign_id"] is None  # never messaged: no campaign
    assert opted_out(db)


def test_unknown_sender_is_stored_and_a_stop_still_opts_out(db, client, ghl):
    r = reply(client, "STOP", ghl_contact_id="ghl-unknown", phone="+12025559999")
    assert r.status_code == 201
    assert (r.json()["contact_id"], r.json()["campaign_id"], r.json()["contact_name"]) == (None, None, None)
    assert opted_out(db, "+12025559999")
    assert reply(client, "hello?", ghl_contact_id=None, phone=None).status_code == 201  # nothing to match, still stored


def test_reply_does_not_undo_an_opt_out(db, client, ghl):
    cont = contact(db)
    reply(client, "STOP")
    reply(client, "actually, what?")
    assert contact_status(db, cont) == "opted_out"


def test_dry_run_campaign_is_not_the_one_that_messaged_them(db, client, ghl):
    camp, cont = campaign(db, dry_run=True), contact(db)
    send(client, camp, cont)
    assert reply(client).json()["campaign_id"] is None


# --- PATCH /replies/{id}/intent (task 16)

def intent(client, reply_id, value):
    return client.patch(f"/replies/{reply_id}/intent", json={"intent": value})


def test_intent_is_saved_and_contact_tagged(db, client, ghl):
    contact(db)
    rid = reply(client).json()["id"]
    r = intent(client, rid, "interested")
    assert r.status_code == 200, r.text
    assert r.json()["intent"] == "interested" and r.json()["tagged"] is True
    assert ghl.tags == [("ghl-1", "defib:interested")]


@pytest.mark.parametrize("value", ["opt_out", "maybe", ""])
def test_invalid_intent_is_422(db, client, ghl, value):
    contact(db)
    rid = reply(client).json()["id"]
    assert intent(client, rid, value).status_code == 422
    assert ghl.tags == []


def test_opt_out_intent_is_never_overwritten(db, client, ghl):
    contact(db)
    rid = reply(client, "STOP").json()["id"]
    r = intent(client, rid, "interested")
    assert r.status_code == 409 and r.json()["code"] == "opted_out"
    assert db.execute("select intent from messages where id = %s", [rid]).fetchone()["intent"] == "opt_out"
    assert ghl.tags == []


def test_ghl_failure_is_503_and_intent_still_saved(db, client, ghl):
    contact(db)
    rid = reply(client).json()["id"]
    ghl.error = GHLRetryable("GHL returned 503", retry_after=7)
    r = intent(client, rid, "question")
    assert r.status_code == 503 and r.headers["Retry-After"] == "7"
    assert db.execute("select intent from messages where id = %s", [rid]).fetchone()["intent"] == "question"
    ghl.error = None
    assert intent(client, rid, "question").json()["tagged"] is True  # n8n's retry tags it


def test_ghl_rejection_is_422_and_intent_still_saved(db, client, ghl):
    contact(db)
    rid = reply(client).json()["id"]
    ghl.error = GHLFailed("ghl_rejected", "GHL returned 404")
    assert intent(client, rid, "unclear").json()["code"] == "ghl_rejected"
    assert db.execute("select intent from messages where id = %s", [rid]).fetchone()["intent"] == "unclear"


def test_unknown_sender_intent_is_saved_without_a_tag(db, client, ghl):
    rid = reply(client, ghl_contact_id="ghl-unknown", phone="+12025559999").json()["id"]
    assert intent(client, rid, "interested").json()["tagged"] is False
    assert ghl.tags == []


def test_intent_on_missing_or_outbound_message_is_404(db, client, ghl):
    camp, cont = campaign(db), contact(db)
    out_id = send(client, camp, cont).json()["id"]
    assert intent(client, out_id, "interested").status_code == 404
    assert intent(client, str(uuid.uuid4()), "interested").status_code == 404
