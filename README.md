# Defib

FastAPI service that decides who may be messaged, validates and sends SMS through GHL, and records everything in Supabase. n8n is the only caller.

## Run locally

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements-dev.txt   # macOS/Linux: .venv/bin/pip
cp .env.example .env                                  # then set API_KEY and DATABASE_URL
API_KEY=dev-key DATABASE_URL=postgresql://... .venv/Scripts/uvicorn app.main:app --reload
```

Tests: database tests need a throwaway Postgres (they wipe its `public` schema) and skip without one.

```bash
docker run -d --name defib-test-db -p 54329:5432 -e POSTGRES_PASSWORD=postgres postgres:17
TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:54329/postgres .venv/Scripts/python -m pytest
```

Or with Docker:

```bash
docker build -t defib .
docker run --rm -p 8000:8000 -e API_KEY=dev-key -e DATABASE_URL=postgresql://... defib
```

## Database

Apply `supabase/migrations/20261126000000_init.sql` to your Supabase project (SQL Editor → paste → Run).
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
