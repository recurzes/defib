# Defib

FastAPI service that decides who may be messaged, validates and sends SMS through GHL, and records everything in Supabase. n8n is the only caller.

## Run locally

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements-dev.txt   # macOS/Linux: .venv/bin/pip
cp .env.example .env                                  # then fill it in
API_KEY=dev-key DATABASE_URL=postgresql://... GHL_MODE=mock BUSINESS_NAME="Acme" .venv/Scripts/uvicorn app.main:app --reload
```

Tests: database tests need a throwaway Postgres (they wipe its `public` schema) and skip without one.

```bash
docker run -d --name defib-test-db -p 54329:5432 -e POSTGRES_PASSWORD=postgres postgres:17
TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:54329/postgres .venv/Scripts/python -m pytest
```

Or with Docker:

```bash
docker build -t defib .
docker run --rm -p 8000:8000 --env-file .env defib
```

## Database

Apply every file in `supabase/migrations/`, oldest first, to your Supabase project (SQL Editor → paste → Run).
`supabase/tests/check_constraints.sql` checks the uniqueness rules and rolls back, leaving no data.

## Deploy (Dokploy)

1. Dokploy → Create Application → Git provider → this repo, branch `main`, Build Type **Dockerfile**.
2. Environment → set `API_KEY` (generate with `python -c "import secrets; print(secrets.token_urlsafe(32))"`).
3. Domains / ports → container port `8000`. Expose it through your tunnel.
4. Health check: the Dockerfile's `HEALTHCHECK` hits `GET /health`.
5. Deploy, then check: `curl https://<tunnel-host>/health` → 200, and `curl https://<tunnel-host>/auth/check` → 401 without `X-API-Key`, 200 with it.

## Importing contacts

`POST /contacts/import` takes the CSV as the raw request body with `Content-Type: text/csv`.
Columns: `ghl_contact_id` and `phone` (required), `name`, `timezone` (IANA, e.g. `America/New_York`), `last_service`, `last_contact_at` (ISO date or datetime; no offset means UTC).

```bash
curl -X POST "$BASE_URL/contacts/import" -H "X-API-Key: $API_KEY" -H "Content-Type: text/csv" --data-binary @contacts.csv
```

## Sending

`POST /messages` with `{"campaign_id", "contact_id", "draft"}` is the only way an SMS leaves.

- A draft with a link, price or offer, or one that's too long, is replaced by a plain template (`fallback_reason` says why).
- The opt-out line is always appended by the server.
- `200`: stored message (`sent`, or `queued` + `dry_run: true`). A repeat call returns the same row.
- `422`: blocked, don't retry (`code`: `opted_out`, `campaign_paused`, `contact_not_found`, `ghl_rejected`, `ghl_timeout`, ...).
- `503` + `Retry-After`: retry with backoff (`ghl_unavailable`, `send_in_progress`).
- With `dry_run` on, nothing is sent. Turning it off and calling again sends for real and replaces the dry-run row.

## Replies

`POST /replies` with `{"ghl_contact_id", "phone", "body", "ghl_message_id"}` (all optional; n8n maps GHL's inbound webhook to these).

- Matched to a contact by `ghl_contact_id`, then by phone, and to the campaign that last sent them an SMS. An unknown sender is stored anyway.
- A stop keyword opts the number out before the call returns. Response `201` with the reply row, plus `opt_out: true|false`.
- Stop rule: the whole message is `STOP`, `STOPALL`, `UNSUBSCRIBE`, `CANCEL`, `END` or `QUIT` (any case, punctuation ignored), or it starts with `stop`, `stopall` or `unsubscribe` ("Stop please").

`PATCH /replies/{id}/intent` with `{"intent": "interested" | "question" | "not_interested" | "unclear"}` saves the AI's label and tags the GHL contact `defib:<intent>`.

- `200` with `tagged: true|false` (unknown senders can't be tagged). `409 opted_out` for an opt-out reply. `503` + `Retry-After` if GHL is down: the intent is saved, call again to tag.

`GET /campaigns/{id}/stats[?date=YYYY-MM-DD]` returns `sent`, `blocked`, `blocked_reasons`, `failed`, `dry_run`, `replies`, `opt_outs`, `interested`. `date` is a day in the campaign's timezone.

## n8n workflows

`n8n/workflows/` holds three exported workflows (no secrets); `n8n/prompts/` holds the AI prompts they embed.

| Workflow | Trigger | Does |
| --- | --- | --- |
| `defib - Daily batch sender` | Weekdays 9:00 (+ manual) | `next-batch` → draft each message with OpenRouter → `POST /messages` (retry 429/503 3 times, skip 422) → Slack digest from `stats` |
| `defib - Reply handler` | GHL inbound webhook | `POST /replies` → STOP: Slack note, stop. Else classify with OpenRouter → `PATCH /replies/{id}/intent` → Slack alert for interested / question / unclear |
| `defib - Error alert` | Error Trigger | Slack alert; if the batch sender failed, pauses the campaign |

Setup:
1. Create four credentials in n8n (names must match):
   - `defib API key`: Header Auth, name `X-API-Key`, value = `API_KEY`
   - `OpenRouter API key`: Header Auth, name `Authorization`, value `Bearer <OpenRouter key>`
   - `Slack bot`: Slack API, a bot token with `chat:write`, bot invited to the channel
   - `GHL webhook secret`: Header Auth, any header name/value; GHL must send the same header
2. Import the three files. Import `defib - Error alert` first, then pick it under **Settings → Error workflow** in the other two.
3. Edit the **Config** node in each workflow (API URL, campaign id, Slack channel, ...). Set the batch sender's **Settings → Timezone** to the campaign's timezone.
4. Publish all three. The error workflow must be published too, or n8n won't run it.
5. In GHL, send inbound messages to the reply handler's production webhook URL with the secret header.

Edit a prompt in `n8n/prompts/` and in the workflow's prompt node together; `tests/test_n8n_workflows.py` fails if they differ.
