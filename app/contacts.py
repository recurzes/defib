import csv
import io
from datetime import UTC, datetime

import phonenumbers
import psycopg
from fastapi import APIRouter, Body, Depends, HTTPException

from app import config
from app.db import get_db
from app.timezone import is_valid_timezone

router = APIRouter(prefix="/contacts")

REQUIRED_COLUMNS = {"ghl_contact_id", "phone"}


def normalize_phone(raw: str) -> str | None:
    """E.164 (+15551234567), or None if it isn't a valid number."""
    try:
        number = phonenumbers.parse(raw, config.DEFAULT_PHONE_REGION)
    except phonenumbers.NumberParseException:
        return None
    if not phonenumbers.is_valid_number(number):
        return None
    return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)


def parse_row(row: dict) -> tuple[dict | None, str | None]:
    """Returns (contact, None) or (None, reason)."""
    def field(name: str) -> str | None:
        return (row.get(name) or "").strip() or None

    ghl_contact_id = field("ghl_contact_id")
    if not ghl_contact_id:
        return None, "missing ghl_contact_id"
    phone = normalize_phone(field("phone") or "")
    if not phone:
        return None, f"invalid phone: {field('phone') or '(empty)'}"
    timezone = field("timezone")
    if timezone and not is_valid_timezone(timezone):
        return None, f"invalid timezone: {timezone}"
    last_contact_at = field("last_contact_at")
    if last_contact_at:
        try:
            parsed = datetime.fromisoformat(last_contact_at)
        except ValueError:
            return None, f"invalid last_contact_at: {last_contact_at}"
        last_contact_at = parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)  # no offset → UTC
    return {
        "ghl_contact_id": ghl_contact_id,
        "name": field("name"),
        "phone": phone,
        "timezone": timezone,
        "last_service": field("last_service"),
        "last_contact_at": last_contact_at,
    }, None


@router.post("/import")
def import_contacts(
    body: bytes = Body(media_type="text/csv"),
    db: psycopg.Connection = Depends(get_db),
) -> dict:
    try:
        reader = csv.DictReader(io.StringIO(body.decode("utf-8-sig")))  # -sig strips Excel's BOM
        missing = REQUIRED_COLUMNS - set(reader.fieldnames or [])
        if missing:
            raise HTTPException(422, f"CSV is missing columns: {', '.join(sorted(missing))}")
        rows = list(enumerate(reader, start=2))  # line 1 is the header
    except (UnicodeDecodeError, csv.Error) as e:
        raise HTTPException(422, f"Could not read CSV: {e}")

    invalid, duplicates = [], 0
    candidates, seen_ids, seen_phones = [], set(), set()
    for line, row in rows:
        contact, reason = parse_row(row)
        if reason:
            invalid.append({"row": line, "reason": reason})
        elif contact["ghl_contact_id"] in seen_ids or contact["phone"] in seen_phones:
            duplicates += 1
        else:
            seen_ids.add(contact["ghl_contact_id"])
            seen_phones.add(contact["phone"])
            candidates.append(contact)

    phones = [c["phone"] for c in candidates]
    opted_out = {r["phone"] for r in db.execute("select phone from opt_outs where phone = any(%s)", [phones])}
    existing = db.execute(
        "select ghl_contact_id, phone from contacts where ghl_contact_id = any(%s) or phone = any(%s)",
        [[c["ghl_contact_id"] for c in candidates], phones],
    ).fetchall()
    existing_ids = {r["ghl_contact_id"] for r in existing}
    existing_phones = {r["phone"] for r in existing}

    imported = opted_out_skipped = 0
    for c in candidates:
        if c["phone"] in opted_out:
            opted_out_skipped += 1
        elif c["ghl_contact_id"] in existing_ids or c["phone"] in existing_phones:
            duplicates += 1
        else:
            inserted = db.execute(
                """insert into contacts (ghl_contact_id, name, phone, timezone, last_service, last_contact_at)
                   values (%(ghl_contact_id)s, %(name)s, %(phone)s, %(timezone)s, %(last_service)s, %(last_contact_at)s)
                   on conflict (ghl_contact_id) do nothing returning id""",
                c,
            ).fetchone()
            if inserted:
                imported += 1
            else:  # another import added it after our check
                duplicates += 1

    return {
        "imported": imported,
        "duplicates_skipped": duplicates,
        "opted_out_skipped": opted_out_skipped,
        "invalid": invalid,
    }
