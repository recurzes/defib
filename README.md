# defib

**Old leads sit untouched while the business pays for new ones.** defib wakes them up: a scheduled job picks leads who went quiet, sends each one a short AI-personalized SMS, handles their replies, honors opt-outs instantly, and alerts a human when someone is interested.

Built for service businesses and GoHighLevel (GHL) agencies sitting on old contact lists. SMS only, one campaign at a time, and a human handles every "interested" reply.

**Demo video:** _Loom link goes here after recording._

## How it works

n8n handles timing, AI drafting and alerts. FastAPI is the only service that decides who gets messaged, sends through GHL, and records the result in Supabase. Every SMS leaves through FastAPI, so the opt-out check can't be bypassed.

```mermaid
flowchart LR
  subgraph n8n
    B[Daily batch sender]
    R[Reply handler]
    E[Error alert]
  end
  API[FastAPI<br/>decides, validates, sends]
  DB[(Supabase Postgres)]
  GHL[GoHighLevel]
  OR[OpenRouter]
  SL[Slack]

  B -- "next-batch, messages, stats" --> API
  R -- "replies, intent" --> API
  E -- "pause campaign" --> API
  API --> DB
  API -- "send SMS, tag contact" --> GHL
  GHL -- "inbound SMS webhook" --> R
  B -- "draft" --> OR
  R -- "classify" --> OR
  B & R & E --> SL
```

1. **Batch sender** (weekdays at the start of the send window): asks the API for eligible contacts, has OpenRouter draft a message for each, and posts each draft to `POST /messages`. The API validates the draft, re-checks the opt-out list, sends through GHL and stores the result. A Slack digest follows.
2. **Reply handler** (GHL webhook): stores the reply with `POST /replies`. A STOP is recorded on the spot, with no AI involved. Other replies are classified by OpenRouter, saved, tagged in GHL, and sent to Slack if a human should look.
3. **Error alert:** when the batch sender fails, posts to Slack and pauses the campaign until a human resumes it.

## Three decisions worth defending

- **AI output is validated server-side.** The AI writes a suggestion; FastAPI decides what goes out. Drafts with links, prices, discounts or offers, or that run too long, are replaced by a plain template, and the reason is stored. The opt-out line is appended by the server, never by the AI.
- **Opt-out is checked twice.** A STOP reply writes to `opt_outs` before the webhook call returns, and `POST /messages` re-checks the list right before sending, so a STOP that lands mid-batch still blocks the send. Opt-outs live in their own table, so re-importing contacts can never bring someone back.
- **Dry run before every campaign.** New campaigns start with `dry_run` on: the whole flow runs and drafts are stored, but nothing is sent. Review the drafts, then turn it off.

Also enforced in code, not in n8n:
- **One send per contact per campaign.** A unique key makes repeat calls return the stored result, so n8n retries are safe.
- **Send limits.** A per-campaign daily limit, a per-run cap, a cooldown between contacts, and a send window in each contact's timezone (default 9:00-18:00).
- **Circuit breaker.** A failed batch pauses the campaign.
- **Retries.** 3 tries with back-off on `429`/`503`; a blocked message is never retried.

## Results (test data)

Failure drills and a limits stress test were run locally against stand-ins for GHL and OpenRouter. No real SMS were sent, so treat these as **test data**. Full log: [docs/drills.md](docs/drills.md).

| Check | Result |
|-------|--------|
| GHL down | 3 tries per contact, then Slack alert and campaign paused; 0 SMS sent |
| AI returns a link / price / discount / too-long draft | Template used every time, reason stored, run continued |
| Batch sender triggered twice at once | 6 contacts, 6 SMS, nobody twice |
| STOP reply mid-batch | That contact blocked (`422`), the rest sent |
| 3 batches back to back, daily limit 5, cap 3 | 3, then 2, then 0 sent; cooldown and window held; two GHL `429`s absorbed by back-off |

One bug turned up and was fixed: after a GHL outage, contacts whose send had failed were never offered again in that campaign.

## Setup

### 1. What you need
- Python 3.13 and Docker
- A Supabase project (Postgres)
- A server for the API (these steps use Dokploy) and a public HTTPS route to it (e.g. a Cloudflare Tunnel)
- An n8n instance (self-hosted is fine; tested on n8n 2.49)
- A GHL sub-account that can send SMS. **Send one test SMS by hand first:** carrier registration can take days.
- An OpenRouter API key and a Slack app with a bot token (`chat:write`)

### 2. Environment variables (API)

| Variable | Required | What it's for | How to get it |
|----------|----------|---------------|---------------|
| `API_KEY` | Yes, secret | Shared key n8n sends in `X-API-Key` | `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `DATABASE_URL` | Yes, secret | Supabase Postgres | Supabase → Connect → Transaction pooler (port 6543) |
| `GHL_MODE` | Yes | `mock` sends nothing (fake ids); `live` sends through GHL | Start with `mock` |
| `GHL_API_TOKEN` | When `live`, secret | GHL API auth (send SMS, tag contacts) | GHL sub-account → Settings → Private Integrations |
| `BUSINESS_NAME` | Yes | Name in the opt-out line | Your business |
| `OPT_OUT_TEMPLATE` | No | Opt-out wording; `{business}` is replaced; must contain `STOP` | Default `- {business}. Reply STOP to opt out.` |
| `MESSAGE_CHANNEL` | No | `sms` (default) or `email`; email goes to the GHL contact's email (for sandboxes that can't send SMS) | Default `sms` |
| `EMAIL_SUBJECT` | No | Subject line when `MESSAGE_CHANNEL=email` | Default `A note from {BUSINESS_NAME}` |
| `COOLDOWN_DAYS` | No | Days a contact is skipped after being contacted | Default `30` |
| `DEFAULT_PHONE_REGION` | No | Region for numbers without `+country` | Default `US` |
| `GHL_BASE_URL` | No | Only for failure drills (a dead address simulates GHL down) | Leave unset |

The app refuses to start without the required ones. Copy `.env.example` to `.env` for local runs; never commit `.env`.

### 3. Database
Apply every file in `supabase/migrations/`, oldest first (Supabase → SQL Editor → paste → Run). `supabase/tests/check_constraints.sql` checks the uniqueness rules and rolls back, leaving no data.

### 4. Run locally
```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements-dev.txt   # macOS/Linux: .venv/bin/pip
cp .env.example .env                                  # then fill it in
docker build -t defib .
docker run --rm -p 8000:8000 --env-file .env defib
curl localhost:8000/health                            # {"status":"ok"}
```

### 5. Deploy (Dokploy)
1. Dokploy → Create Application → Git provider → this repo, branch `main`, Build Type **Dockerfile**.
2. Environment → the variables above (`GHL_MODE=mock` until the dry run looks right).
3. Domains → your tunnel hostname, container port `8000`.
4. Health check: the Dockerfile's `HEALTHCHECK` hits `GET /health`.
5. Deploy, then check: `curl https://<host>/health` → 200; `curl https://<host>/auth/check` → 401 without `X-API-Key`, 200 with it.

### 6. n8n workflows
`n8n/workflows/` holds three exported workflows (no secrets); `n8n/prompts/` holds the AI prompts they embed.

1. Create four credentials in n8n. The names must match:
   - `defib API key`: Header Auth, name `X-API-Key`, value = your `API_KEY`
   - `OpenRouter API key`: Header Auth, name `Authorization`, value `Bearer <OpenRouter key>`
   - `Slack bot`: Slack API, bot token with `chat:write`; invite the bot to your channel
   - `GHL webhook secret`: Header Auth, any header name and a long random value
2. Import `defib-error-alert.json` first, then `defib-daily-batch-sender.json` and `defib-reply-handler.json`. Pick the credential on any node that shows a warning.
3. In the batch sender and the reply handler: **Settings → Error workflow** → `defib - Error alert`.
4. Edit the **Config** node in each workflow: API URL, campaign id (the same in the batch sender and the error alert), per-run cap, Slack channel, timezone. Set the batch sender's **Settings → Timezone** to the campaign's timezone.
5. Publish all three. **The error workflow must be published too**, or n8n won't run it.

Edit a prompt in `n8n/prompts/` and in the workflow's prompt node together; `tests/test_n8n_workflows.py` fails if they differ.

### 7. GHL inbound webhook
Send inbound SMS to the reply handler's **Production URL** (its "GHL inbound message" node), with the header from the `GHL webhook secret` credential. One way: a GHL workflow with the "Customer Replied" trigger and a Custom Webhook action (POST). Its JSON body should carry `contactId`, `phone`, `body`, `messageId`, `conversationId` and `locationId` (TODO: verify the merge-field names in your GHL account). Requests without the header get `403`.

### 8. First campaign
1. Create it: `POST /campaigns` with `{"name", "daily_limit", "timezone"}`. It starts in dry run.
2. Import contacts (below), and put the campaign id in the n8n Config nodes.
3. Run the batch sender by hand and review the drafts:
   ```sql
   select c.name, m.status, m.block_reason, m.fallback_reason, m.body
   from messages m join contacts c on c.id = m.contact_id
   where m.campaign_id = '<campaign id>' order by m.created_at;
   ```
4. When they look right: `GHL_MODE=live`, then `PATCH /campaigns/{id}` with `{"dry_run": false}`. Start with your own test numbers.

## API

Every route except `/health` needs the `X-API-Key` header. Errors are JSON `{code, message}`: `422` means blocked or invalid (don't retry), `503` + `Retry-After` means try again later.

| Method | Route | Does |
|--------|-------|------|
| `POST` | `/campaigns` | Creates a campaign: daily limit, send window, timezone, `dry_run` (on by default) |
| `PATCH` | `/campaigns/{id}` | Pauses or resumes a campaign, changes limits, window, dry run |
| `POST` | `/contacts/import` | Imports a CSV: normalizes phones, skips duplicates, invalid rows and opted-out numbers |
| `GET` | `/campaigns/{id}/next-batch?limit=N` | Up to N contacts that may be messaged now |
| `POST` | `/messages` | Validates the draft, re-checks opt-out, sends through GHL, stores the result; repeat calls return it |
| `POST` | `/replies` | Stores an inbound reply; a stop keyword records the opt-out immediately |
| `PATCH` | `/replies/{id}/intent` | Saves the AI's classification and tags the contact in GHL |
| `GET` | `/campaigns/{id}/stats[?date=YYYY-MM-DD]` | Sent, blocked (with reasons), failed, dry-run drafts, replies, opt-outs, interested |
| `GET` | `/health` | Liveness check |

### Importing contacts
`POST /contacts/import` takes the CSV as the raw body with `Content-Type: text/csv`. Columns: `ghl_contact_id` and `phone` (required), `name`, `timezone` (IANA, e.g. `America/New_York`), `last_service`, `last_contact_at` (ISO date or datetime; no offset means UTC).

```bash
curl -X POST "$BASE_URL/contacts/import" -H "X-API-Key: $API_KEY" -H "Content-Type: text/csv" --data-binary @contacts.csv
```

`demo/contacts.csv` is a 30-row synthetic list used in the demo, with fictional 202-555-01xx numbers. It includes two duplicates, one invalid phone, and one number (`+1 202-555-0199`) to opt out first with a STOP reply. Replace the first rows' `ghl_contact_id` and `phone` with your own GHL test contacts before sending for real.

### Sending
`POST /messages` with `{"campaign_id", "contact_id", "draft"}` is the only way an SMS leaves.
- A draft with a link, price or offer, or one that's too long (306 characters including the opt-out line), is replaced by a template; `fallback_reason` says why.
- `200`: stored message (`sent`, or `queued` + `dry_run: true`). A repeat call returns the same row.
- `422`: blocked (`opted_out`, `campaign_paused`, `contact_not_found`, `ghl_rejected`, `ghl_timeout`, ...).
- `503` + `Retry-After`: GHL unavailable or a send in progress; retry with back-off.

### Replies
`POST /replies` with `{"ghl_contact_id", "phone", "body", "ghl_message_id"}` (all optional). It is matched to a contact by GHL id, then by phone. An unknown sender is stored anyway. Response `201` with `opt_out` and `contact_name`.
- Stop rule: the whole message is `STOP`, `STOPALL`, `UNSUBSCRIBE`, `CANCEL`, `END` or `QUIT` (any case, punctuation ignored), or it starts with `stop`, `stopall` or `unsubscribe`.

`PATCH /replies/{id}/intent` with `{"intent": "interested" | "question" | "not_interested" | "unclear"}` saves the label and tags the GHL contact `defib:<intent>`. An opt-out reply can't be changed (`409`).

## Data model

Four tables. Opt-outs get their own table so a contact re-import can never bring someone back.

| Table | Key columns | Why it exists |
|-------|-------------|---------------|
| `contacts` | `id`, `ghl_contact_id` (unique), `name`, `phone`, `timezone`, `last_service`, `last_contact_at`, `status` | The imported leads. Status: `eligible`, `contacted`, `replied`, `opted_out`, `converted` |
| `campaigns` | `id`, `name`, `daily_limit`, `window_start`, `window_end`, `timezone`, `dry_run`, `status` | Send limits, allowed hours, dry-run and pause switches |
| `messages` | `id`, `campaign_id`, `contact_id`, `direction`, `body`, `status`, `block_reason`, `fallback_reason`, `intent`, `dry_run`, `ghl_message_id`, `from_phone` | Every outbound and inbound message; one outbound per contact per campaign (unique key) |
| `opt_outs` | `phone` (primary key), `source`, `created_at` | Permanent do-not-message list |

## Tests

Database tests need a throwaway Postgres; they wipe its `public` schema, and are skipped without one.

```bash
docker run -d --name defib-test-db -p 54329:5432 -e POSTGRES_PASSWORD=postgres postgres:17
TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:54329/postgres .venv/Scripts/python -m pytest
```

Tests always force `GHL_MODE=mock`, so they can never send a real SMS.

## SMS rules

SMS marketing rules vary by country and carrier, and this is not legal advice. Only message contacts who have consented to hear from you, and use your own test numbers for demos.
