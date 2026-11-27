# Failure drills and limits stress test

> **Test data.** Run on 2026-11-26 on a local machine: n8n 2.49.6 in Docker, the defib API image in `GHL_MODE=live`
> pointed at a local GHL stand-in that counts every SMS it receives, a local OpenRouter stand-in, and a fake Slack token.
> No real SMS were sent and no real people were involved. Slack messages were built but rejected (`invalid_auth`).

## Failure drills (task 23)

| Drill | How | Expected | Result |
|-------|-----|----------|--------|
| GHL down | `GHL_BASE_URL=http://127.0.0.1:9` (nothing listening), batch sender on a schedule | `503`, 3 tries, error alert, campaign paused | **Pass.** 3 × `POST /messages 503` per contact (5 s, 10 s back-off), run failed with `Send failed for Lead02 Example (...): 503 ghl_unavailable`, error alert ran, `PATCH /campaigns/{id} 200`, campaign `paused` ~100 s after the run started. 0 SMS reached GHL. The next scheduled run got an empty batch (paused). |
| AI returns bad text | OpenRouter stand-in returns a link, a price, a discount and a 300+ char draft, then a clean one | Template used, reason stored, run continues | **Pass.** `fallback_reason`: `contains_link`, `contains_price`, `contains_offer`, `too_long`, and none for the clean draft. All 5 sent, run finished, digest built. |
| Duplicate run | Two batch runs started at the same moment, 6 contacts, live | No contact gets a second SMS | **Pass.** Both runs went through all 6 contacts; GHL received 6 SMS, max 1 per contact. The second run hit `503 send_in_progress` once, backed off, then got the stored result. |
| STOP reply mid-batch | STOP sent to the reply handler's webhook after the first SMS of a 4-contact batch | That contact's send → `422`, nothing sent | **Pass.** Opt-out stored (`source: reply`); that contact's row is `blocked / opted_out`; the other 3 sent; GHL received 3 SMS. |

### Bug found and fixed
- **After a GHL outage, failed contacts were never retried in that campaign.** `next-batch` hid every contact with an outbound row in the campaign, including `failed / ghl_unavailable`, although `POST /messages` is built to re-send exactly those.
- **Fix:** `app/eligibility.py` offers a contact again when its only row is `failed / ghl_unavailable` (nothing went out). `ghl_rejected` and `ghl_timeout` stay excluded (never retry; may already have been sent).
- **Regression test:** `test_send_that_failed_because_ghl_was_down_is_offered_again` in `tests/test_next_batch.py`.
- **Checked end to end:** GHL down → both contacts `failed / ghl_unavailable` → GHL back, campaign resumed → `next-batch` offered both → both sent, 1 SMS each.

### Other notes
- A STOP from a contact the campaign hasn't texted yet isn't linked to that campaign, so that campaign's `opt_outs` stat doesn't count it. The opt-out itself works.
- The OpenRouter stand-in stalled once (30 s timeout); n8n's retry on that node recovered and the run continued.

## Limits stress test (task 24)

Campaign `daily_limit` 5, per-run cap 3, 8 eligible contacts, three batch runs back to back.

| Run | Dry run: stats after | Live: stats after |
|-----|----------------------|-------------------|
| 1 | `dry_run 3` | `sent 3` |
| 2 | `dry_run 5` | `sent 5` |
| 3 | `dry_run 5` (empty batch) | `sent 5` (empty batch) |

- **Daily limit:** never exceeded; `sent` stopped at 5 in both modes.
- **Nobody twice:** 5 SMS delivered, 5 distinct contacts.
- **Cooldown:** a second campaign the same day offered only the 3 contacts not texted today.
- **Window:** a campaign whose window excluded the current time returned an empty batch.
- **429s:** the GHL stand-in answered the first 2 SMS with `429` (`Retry-After: 2`). The API returned `503` + `Retry-After`, n8n backed off twice, the third try sent. Live run 1 took 60 s, 30 s of it the stand-in stall noted above.
- **Not measured:** GHL's real rate limits. Re-run this against your GHL account with your own test numbers before a real campaign.

The same scenarios are automated in `tests/test_limits.py`, `tests/test_messages.py` and `tests/test_stop_reply.py`.
