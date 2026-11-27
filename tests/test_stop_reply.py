"""Task 15: someone who replies STOP is never messaged again."""
from tests.test_messages import campaign, contact, ghl, send  # noqa: F401  (ghl is a fixture)


def batch(client, camp):
    r = client.get(f"/campaigns/{camp}/next-batch", params={"limit": 10})
    assert r.status_code == 200, r.text
    return {c["id"] for c in r.json()["contacts"]}


def stop(client, phone="+12025550001"):
    assert client.post("/replies", json={"phone": phone, "body": "STOP"}).json()["opt_out"] is True


def test_stop_reply_removes_contact_from_next_batch(db, client, ghl):
    camp, cont, other = campaign(db), contact(db, 1), contact(db, 2)
    assert batch(client, camp) == {cont, other}
    stop(client)
    assert batch(client, camp) == {other}


def test_stop_mid_batch_blocks_the_send(db, client, ghl):
    camp, cont = campaign(db), contact(db)
    assert cont in batch(client, camp)  # n8n has the contact in hand
    stop(client)  # the STOP lands before POST /messages
    r = send(client, camp, cont)
    assert r.status_code == 422 and r.json()["code"] == "opted_out"
    assert ghl.calls == []


def test_reimport_does_not_bring_them_back(db, client, ghl):
    camp = campaign(db)
    contact(db)
    stop(client)
    db.execute("truncate messages, contacts cascade")  # even if the contact row is gone, opt_outs remains
    r = client.post("/contacts/import", content="ghl_contact_id,phone\nghl-new,(202) 555-0001\n",
                    headers={"Content-Type": "text/csv"})
    assert r.json()["opted_out_skipped"] == 1 and r.json()["imported"] == 0
    assert batch(client, camp) == set()


def test_new_campaign_still_excludes_them(db, client, ghl):
    contact(db)
    stop(client)
    assert batch(client, campaign(db)) == set()
