"""Task 24: three batches back to back never break the daily limit, the cooldown, or the send window."""
import pytest

from tests.test_messages import campaign, contact, ghl, send  # noqa: F401  (ghl is a fixture)


def run_batch(client, camp, cap=3):
    """What the n8n batch sender does: next-batch, then POST /messages for each contact."""
    r = client.get(f"/campaigns/{camp}/next-batch", params={"limit": cap})
    assert r.status_code == 200, r.text
    ids = [c["id"] for c in r.json()["contacts"]]
    for cid in ids:
        assert send(client, camp, cid).status_code == 200
    return ids


@pytest.mark.parametrize("dry_run", [True, False])
def test_three_batches_respect_daily_limit_and_never_repeat(db, client, ghl, dry_run):
    camp = campaign(db, dry_run=dry_run)
    db.execute("update campaigns set daily_limit = 5 where id = %s", [camp])
    for n in range(1, 9):
        contact(db, n)

    batches = [run_batch(client, camp) for _ in range(3)]
    assert [len(b) for b in batches] == [3, 2, 0]  # cap 3, then what's left of the limit, then nothing
    sent = [cid for b in batches for cid in b]
    assert len(set(sent)) == 5  # nobody twice

    stats = client.get(f"/campaigns/{camp}/stats").json()
    assert (stats["sent"], stats["dry_run"]) == ((0, 5) if dry_run else (5, 0))
    assert len(ghl.calls) == (0 if dry_run else 5)


def test_cooldown_keeps_todays_contacts_out_of_another_campaign(db, client, ghl):
    first = campaign(db)
    for n in range(1, 5):
        contact(db, n)
    sent = set(run_batch(client, first, cap=2))
    later = set(run_batch(client, campaign(db), cap=10))
    assert later and not later & sent  # only the two who weren't contacted


def test_nothing_goes_out_outside_the_window(db, client, ghl):
    camp = campaign(db)
    db.execute("update campaigns set window_start = '00:00:00', window_end = '00:00:01' where id = %s", [camp])
    contact(db)
    assert run_batch(client, camp) == []
