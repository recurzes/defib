import uuid

CAMPAIGN = {"name": "Spring reactivation", "daily_limit": 50, "timezone": "America/New_York"}


def create(client, **overrides):
    r = client.post("/campaigns", json={**CAMPAIGN, **overrides})
    assert r.status_code == 201, r.text
    return r.json()


def test_create_returns_stored_campaign_with_defaults(db, client):
    c = create(client)
    assert c["name"] == "Spring reactivation"
    assert c["window_start"] == "09:00:00" and c["window_end"] == "18:00:00"
    assert c["dry_run"] is True
    assert c["status"] == "active"
    assert db.execute("select count(*) from campaigns").fetchone()["count"] == 1


def test_create_rejects_bad_input(db, client):
    for bad in [
        {"daily_limit": 0},
        {"window_start": "18:00", "window_end": "09:00"},
        {"timezone": "Mars/Olympus"},
        {"name": ""},
    ]:
        r = client.post("/campaigns", json={**CAMPAIGN, **bad})
        assert r.status_code == 422, bad
        assert set(r.json()) == {"code", "message"}


def test_pause_and_resume(db, client):
    c = create(client)
    assert client.patch(f"/campaigns/{c['id']}", json={"status": "paused"}).json()["status"] == "paused"
    assert client.patch(f"/campaigns/{c['id']}", json={"status": "active"}).json()["status"] == "active"


def test_update_limits_window_and_dry_run(db, client):
    c = create(client)
    r = client.patch(
        f"/campaigns/{c['id']}",
        json={"daily_limit": 10, "window_start": "10:00", "window_end": "16:30", "dry_run": False},
    )
    assert r.status_code == 200
    body = r.json()
    assert (body["daily_limit"], body["window_start"], body["window_end"], body["dry_run"]) == (10, "10:00:00", "16:30:00", False)
    assert body["name"] == "Spring reactivation"  # untouched


def test_patch_rejects_window_that_crosses_stored_end(db, client):
    c = create(client)
    r = client.patch(f"/campaigns/{c['id']}", json={"window_start": "19:00"})
    assert r.status_code == 422
    assert "window_start" in r.json()["message"]


def test_patch_rejects_bad_values_and_empty_body(db, client):
    c = create(client)
    assert client.patch(f"/campaigns/{c['id']}", json={"daily_limit": -1}).status_code == 422
    assert client.patch(f"/campaigns/{c['id']}", json={"status": "deleted"}).status_code == 422
    assert client.patch(f"/campaigns/{c['id']}", json={}).status_code == 422


def test_patch_unknown_id_is_404(db, client):
    r = client.patch(f"/campaigns/{uuid.uuid4()}", json={"status": "paused"})
    assert r.status_code == 404
    assert r.json()["code"] == "not_found"


def test_campaign_routes_need_key(client):
    r = client.post("/campaigns", json=CAMPAIGN, headers={"X-API-Key": "wrong"})
    assert r.status_code == 401
