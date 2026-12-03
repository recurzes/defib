from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from scripts.campaign import call_api, parse_args, read_env, reset
from tests.test_messages import campaign, contact


def test_read_env():
    text = "# API_KEY=old\n\nAPI_KEY=abc=\nDATABASE_URL=postgresql://u:p@h/db?a=b\nGHL_API_TOKEN=\n"
    assert read_env(text) == {"API_KEY": "abc=", "DATABASE_URL": "postgresql://u:p@h/db?a=b", "GHL_API_TOKEN": ""}


def test_full_setup_against_the_api(db, client, tmp_path):
    def run(*argv):
        response = call_api(parse_args([str(a) for a in argv]), client)
        assert response.is_success, response.text
        return response.json()

    csv = tmp_path / "contacts.csv"
    csv.write_text("ghl_contact_id,name,phone\nghl-1,Ada Example,+12025550101\n")

    run("check")
    campaign = run("create")
    assert (campaign["dry_run"], campaign["status"]) == (True, "active")
    assert run("import", csv)["imported"] == 1
    # Not checking who is returned: the window is closed for one minute a day.
    assert "contacts" in run("next-batch", campaign["id"])
    assert run("dry-run-off", campaign["id"])["dry_run"] is False
    assert run("dry-run-on", campaign["id"])["dry_run"] is True
    assert run("pause", campaign["id"])["status"] == "paused"
    assert run("resume", campaign["id"])["status"] == "active"


def test_reset_csv_defaults_to_the_test_contacts():
    assert parse_args(["reset"]).csv == Path("~/defib-test-contacts.csv")
    assert parse_args(["reset", "other.csv"]).csv == Path("other.csv")


@pytest.fixture
def old_data(db, tmp_path):
    """One old campaign, contact, message and opt-out. Returns the old campaign id and a CSV to import."""
    old, cont = campaign(db), contact(db)
    db.execute(
        "insert into messages (campaign_id, contact_id, direction, body, status) values (%s, %s, 'outbound', 'hi', 'sent')",
        [old, cont],
    )
    db.execute("insert into messages (direction, body) values ('inbound', 'from an unknown sender')")
    db.execute("insert into opt_outs (phone, source) values ('+12025550199', 'reply')")
    csv = tmp_path / "contacts.csv"
    csv.write_text("ghl_contact_id,name,phone\nnew-1,Ada Example,+12025550150\nnew-2,Opted Out,+12025550199\n")
    return old, csv


def counts(db):
    return [db.execute(f"select count(*) as n from {t}").fetchone()["n"] for t in ("campaigns", "contacts", "messages", "opt_outs")]


def test_reset_replaces_everything_but_opt_outs(db, client, old_data, monkeypatch):
    old, csv = old_data
    monkeypatch.setattr("builtins.input", lambda _: "yes")
    result = reset(csv, client, db)

    assert counts(db) == [1, 1, 0, 1]
    assert (result["import"]["imported"], result["import"]["opted_out_skipped"]) == (1, 1)
    row = db.execute("select id, dry_run from campaigns").fetchone()
    assert str(row["id"]) == result["campaign"]["id"] != str(old)
    assert row["dry_run"] is False
    assert db.execute("select ghl_contact_id from contacts").fetchone()["ghl_contact_id"] == "new-1"


@pytest.mark.parametrize("answer", ["", "y", "no"])
def test_reset_changes_nothing_unless_confirmed(db, client, old_data, monkeypatch, answer):
    monkeypatch.setattr("builtins.input", lambda _: answer)
    with pytest.raises(SystemExit, match="Cancelled"):
        reset(old_data[1], client, db)
    assert counts(db) == [1, 1, 2, 1]


def test_reset_changes_nothing_when_the_csv_is_missing(db, client, old_data, tmp_path):
    with pytest.raises(SystemExit, match="not found"):
        reset(tmp_path / "missing.csv", client, db)
    assert counts(db) == [1, 1, 2, 1]


def test_reset_deletes_nothing_when_the_api_uses_another_database(db, old_data, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _: "yes")
    monkeypatch.setattr("time.sleep", lambda _: None)
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"id": str(uuid4())}))
    with httpx.Client(base_url="http://other", transport=transport) as other_api:
        with pytest.raises(SystemExit, match="another database"):
            reset(old_data[1], other_api, db)
    assert counts(db) == [1, 1, 2, 1]


def test_reset_waits_for_the_api_to_commit_the_new_campaign(db, old_data, monkeypatch):
    # The real API responds before it commits; TestClient hides that, so fake an API whose row shows up late.
    new = str(uuid4())
    monkeypatch.setattr("builtins.input", lambda _: "yes")
    monkeypatch.setattr("time.sleep", lambda _: db.execute(
        "insert into campaigns (id, name, daily_limit, timezone) values (%s, 'late', 1, 'UTC')", [new]
    ))
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"id": new, "imported": 0}))
    with httpx.Client(base_url="http://late", transport=transport) as late_api:
        reset(old_data[1], late_api, db)
    assert counts(db) == [1, 0, 0, 1]
    assert str(db.execute("select id from campaigns").fetchone()["id"]) == new


def test_reset_leaves_dry_run_on_when_the_import_fails(db, client, old_data, monkeypatch):
    _, csv = old_data
    csv.write_text("name\nAda Example\n")
    monkeypatch.setattr("builtins.input", lambda _: "yes")
    with pytest.raises(SystemExit, match="missing columns"):
        reset(csv, client, db)
    assert db.execute("select dry_run from campaigns").fetchone()["dry_run"] is True
