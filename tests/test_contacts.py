import pytest

from app.contacts import normalize_phone

HEADER = "ghl_contact_id,name,phone,timezone,last_service,last_contact_at\n"


def post_csv(client, text):
    return client.post("/contacts/import", content=text.encode(), headers={"Content-Type": "text/csv"})


@pytest.mark.parametrize("raw", ["+1 202-555-0123", "(202) 555-0123", "202.555.0123", "12025550123", "+12025550123"])
def test_mixed_phone_formats_normalize_to_e164(raw):
    assert normalize_phone(raw) == "+12025550123"


@pytest.mark.parametrize("raw", ["", "abc", "123", "+15550000000"])
def test_invalid_phones_are_rejected(raw):
    assert normalize_phone(raw) is None


def test_import_summary_covers_every_skip_reason(db, client):
    db.execute("insert into opt_outs (phone, source) values ('+12025550104', 'reply')")
    db.execute("insert into contacts (ghl_contact_id, phone) values ('ghl-existing', '+12025550105')")
    csv = HEADER + (
        "ghl-1,Ada Example,+1 202-555-0101,America/New_York,Gutter cleaning,2025-03-01\n"
        "ghl-2,Ben Example,(202) 555-0102,,Lawn care,2025-04-15T10:00:00Z\n"
        "ghl-1,Ada Example,+1 202-555-0101,America/New_York,Gutter cleaning,2025-03-01\n"  # same id in file
        "ghl-3,Ben Again,202.555.0102,,,\n"  # same phone as ghl-2 in file
        "ghl-4,Opted Out,202-555-0104,,,\n"  # in opt_outs
        "ghl-existing,Already Here,+1 202 555 0105,,,\n"  # pre-existing contact
        "ghl-6,Bad Phone,12345,,,\n"
        "ghl-7,Bad Zone,+1 202-555-0107,Mars/Olympus,,\n"
        ",No Id,+1 202-555-0108,,,\n"
    )
    r = post_csv(client, csv)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["imported"] == 2
    assert body["duplicates_skipped"] == 3
    assert body["opted_out_skipped"] == 1
    assert [i["row"] for i in body["invalid"]] == [8, 9, 10]

    rows = db.execute("select ghl_contact_id, phone, status, last_contact_at from contacts order by ghl_contact_id").fetchall()
    assert [(r["ghl_contact_id"], r["phone"], r["status"]) for r in rows] == [
        ("ghl-1", "+12025550101", "eligible"),
        ("ghl-2", "+12025550102", "eligible"),
        ("ghl-existing", "+12025550105", "eligible"),
    ]
    assert rows[0]["last_contact_at"].isoformat() == "2025-03-01T00:00:00+00:00"
    assert db.execute("select count(*) from opt_outs").fetchone()["count"] == 1  # import never touches opt-outs


def test_reimporting_same_file_adds_nothing(db, client):
    csv = HEADER + "ghl-1,Ada,+12025550101,,,\nghl-2,Ben,+12025550102,,,\n"
    assert post_csv(client, csv).json()["imported"] == 2
    again = post_csv(client, csv).json()
    assert again["imported"] == 0 and again["duplicates_skipped"] == 2
    assert db.execute("select count(*) from contacts").fetchone()["count"] == 2


def test_missing_required_column_is_422(db, client):
    r = post_csv(client, "name,phone\nAda,+12025550101\n")
    assert r.status_code == 422
    assert "ghl_contact_id" in r.json()["message"]


def test_demo_csv_shows_every_skip_reason(db, client):
    # demo/contacts.csv is the Loom's step 2: the opt-out is recorded first with a STOP reply.
    from pathlib import Path

    assert client.post("/replies", json={"phone": "+12025550199", "body": "STOP"}).json()["opt_out"] is True
    csv_body = (Path(__file__).parent.parent / "demo" / "contacts.csv").read_bytes()
    r = client.post("/contacts/import", content=csv_body, headers={"Content-Type": "text/csv"})
    assert r.json() == {"imported": 26, "duplicates_skipped": 2, "opted_out_skipped": 1,
                        "invalid": [{"row": 29, "reason": "invalid phone: 555-12"}]}
