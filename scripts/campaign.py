"""Set up and control a test campaign through the defib API (`reset` also uses DATABASE_URL). Settings come from .env. See: --help"""
import argparse
import json
import sys
import time
from pathlib import Path
from uuid import UUID

import httpx
import psycopg
from psycopg.rows import dict_row

ENV_FILE = Path(__file__).parent.parent / ".env"

# What `create` sends. Edit before running. The all-day window is for testing only.
CAMPAIGN = {
    "name": "Email test",
    "daily_limit": 3,
    "window_start": "00:00",
    "window_end": "23:59",
    "timezone": "America/New_York",
    "dry_run": True,
}

UPDATES = {
    "dry-run-on": {"dry_run": True},
    "dry-run-off": {"dry_run": False},
    "pause": {"status": "paused"},
    "resume": {"status": "active"},
}


def read_env(text: str) -> dict[str, str]:
    """KEY=value lines. Quotes are kept, same as `docker run --env-file`."""
    lines = (line.strip() for line in text.splitlines())
    return dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))


def setting(env: dict[str, str], key: str) -> str:
    return env.get(key) or sys.exit(f"{key} is not set in {ENV_FILE}")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="check the API URL and key")
    sub.add_parser("create", help="create a campaign from CAMPAIGN (dry run on)")
    sub.add_parser("import", help="import a contacts CSV").add_argument("csv", type=Path)
    sub.add_parser("next-batch", help="show up to 100 contacts the API would offer now").add_argument("campaign_id", type=UUID)
    for name, change in UPDATES.items():
        sub.add_parser(name, help=f"set {change}").add_argument("campaign_id", type=UUID)
    reset_cmd = sub.add_parser("reset", help="DELETE all contacts, messages and campaigns, then create, import and turn dry run off")
    reset_cmd.add_argument("csv", type=Path, nargs="?", default=Path("~/defib-test-contacts.csv"), help="default: %(default)s")
    reply = sub.add_parser("reply", help="send a fake GHL reply to the n8n webhook")
    reply.add_argument("ghl_contact_id")
    reply.add_argument("text")
    return parser.parse_args(argv)


def call_api(args: argparse.Namespace, api: httpx.Client) -> httpx.Response:
    if args.command == "check":
        return api.get("/auth/check")
    if args.command == "create":
        return api.post("/campaigns", json=CAMPAIGN)
    if args.command == "import":
        csv = args.csv.expanduser().read_bytes()
        return api.post("/contacts/import", content=csv, headers={"Content-Type": "text/csv"})
    if args.command == "next-batch":
        return api.get(f"/campaigns/{args.campaign_id}/next-batch", params={"limit": 100})
    return api.patch(f"/campaigns/{args.campaign_id}", json=UPDATES[args.command])


def read_json(response: httpx.Response) -> dict:
    if not response.is_success:
        sys.exit(f"{response.status_code} from {response.url}: {response.text[:500]}")
    try:
        return response.json()
    except ValueError:  # e.g. DEFIB_URL points at a website, not the API
        sys.exit(f"{response.url} did not return JSON: {response.text[:200]}")


def reset(csv: Path, api: httpx.Client, db: psycopg.Connection) -> dict:
    """Replace all contacts, messages and campaigns with one new campaign, dry run off. Keeps opt_outs.

    `db` must be in autocommit mode, so the new campaign is visible and no transaction stays open at the prompt.
    """

    def run(*argv: str) -> dict:
        return read_json(call_api(parse_args(list(argv)), api))

    csv = csv.expanduser()
    if not csv.is_file():
        sys.exit(f"{csv} not found. Nothing was changed.")
    run("check")
    counts = db.execute(
        """select (select count(*) from contacts) as contacts, (select count(*) from messages) as messages,
                  (select count(*) from campaigns) as campaigns"""
    ).fetchone()
    print(f"API:      {api.base_url}")
    print(f"Database: {db.info.user} at {db.info.host}")
    print(f"CSV:      {csv}")
    print(f"This permanently deletes {', '.join(f'{n} {table}' for table, n in counts.items())}. Opt-outs are kept.")
    print("Dry run will be OFF afterwards: if the API has GHL_MODE=live, n8n can send real messages to the CSV's contacts.")
    print("Make sure no n8n batch is running.")
    if input('Type "yes" to continue: ') != "yes":
        sys.exit("Cancelled. Nothing was changed.")

    # Created before deleting: if it doesn't show up in `db`, the API uses another database and we must not wipe this one.
    campaign_id = run("create")["id"]
    print(f"Created campaign {campaign_id} (dry run on)")
    for _ in range(20):  # up to 5s: the API commits just after it responds
        if db.execute("select 1 from campaigns where id = %s", [campaign_id]).fetchone():
            break
        time.sleep(0.25)
    else:
        sys.exit("The new campaign isn't in DATABASE_URL: DEFIB_URL probably uses another database. Nothing was deleted.")
    with db.transaction():
        db.execute("delete from messages")
        db.execute("delete from contacts")
        db.execute("delete from campaigns where id <> %s", [campaign_id])
    print("Deleted the old contacts, messages and campaigns")
    imported = run("import", str(csv))
    print(f"Imported {imported['imported']} contacts")
    # Last, so any failure above leaves the new campaign in dry run.
    return {"import": imported, "campaign": run("dry-run-off", campaign_id)}


def main() -> None:
    args = parse_args()
    env = read_env(ENV_FILE.read_text(encoding="utf-8-sig"))
    try:
        if args.command == "reply":
            response = httpx.post(
                setting(env, "N8N_WEBHOOK_URL"),
                headers={"X-Webhook-Secret": setting(env, "N8N_WEBHOOK_SECRET")},
                json={"contactId": args.ghl_contact_id, "body": args.text},
                timeout=30,
            )
        else:
            base_url = env.get("DEFIB_URL") or "http://localhost:8000"
            with httpx.Client(base_url=base_url, headers={"X-API-Key": setting(env, "API_KEY")}, timeout=30) as api:
                if args.command == "reset":
                    # prepare_threshold=None: same as app/db.py, for Supabase's transaction pooler
                    with psycopg.connect(
                        setting(env, "DATABASE_URL"), row_factory=dict_row, autocommit=True, prepare_threshold=None
                    ) as db:
                        print(json.dumps(reset(args.csv, api, db), indent=2))
                    return
                response = call_api(args, api)
    except httpx.RequestError as e:
        sys.exit(f"Request to {e.request.url} failed: {e}")
    except psycopg.OperationalError as e:
        sys.exit(f"Database error: {e}")
    print(json.dumps(read_json(response), indent=2))


if __name__ == "__main__":
    main()
