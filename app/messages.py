from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app import config
from app.db import get_db
from app.drafts import finalize
from app.errors import ApiError
from app.ghl import GHLFailed, GHLRetryable, get_ghl

router = APIRouter(prefix="/messages")

RETRYABLE = "ghl_unavailable"  # block_reason of a failed send that a repeat call may try again


class MessageIn(BaseModel):
    campaign_id: UUID
    contact_id: UUID
    draft: str = Field("", max_length=5000)  # the AI's text; an empty or bad draft gets the template


def stored_result(row: dict) -> dict:
    if row["status"] in ("blocked", "failed"):
        raise ApiError(422, row["block_reason"], f"Message {row['status']}: {row['block_reason']}")
    return row


@router.post("")
def send_message(body: MessageIn, db: psycopg.Connection = Depends(get_db), ghl=Depends(get_ghl)) -> dict:
    campaign = db.execute("select status, dry_run from campaigns where id = %s", [body.campaign_id]).fetchone()
    if campaign is None:
        raise ApiError(422, "campaign_not_found", "Campaign not found")
    contact = db.execute(
        "select ghl_contact_id, name, phone, status, last_service from contacts where id = %s", [body.contact_id]
    ).fetchone()
    if contact is None:
        raise ApiError(422, "contact_not_found", "Contact not found")
    if campaign["status"] != "active":
        raise ApiError(422, "campaign_paused", "Campaign is paused")
    dry_run = campaign["dry_run"]

    # Claim the one outbound slot for this campaign + contact. The partial unique index makes this atomic:
    # a concurrent call waits here, then finds our row.
    row = db.execute(
        """insert into messages (campaign_id, contact_id, direction, body, status, dry_run)
           values (%s, %s, 'outbound', '', 'queued', %s)
           on conflict (campaign_id, contact_id) where direction = 'outbound' do nothing
           returning *""",
        [body.campaign_id, body.contact_id, dry_run],
    ).fetchone()
    if row is None:
        row = db.execute(
            """select * from messages
                where campaign_id = %s and contact_id = %s and direction = 'outbound' for update""",
            [body.campaign_id, body.contact_id],
        ).fetchone()
        retry_failed_send = row["status"] == "failed" and row["block_reason"] == RETRYABLE
        replace_dry_run = row["dry_run"] and not dry_run  # campaign went live after a dry run
        if not (retry_failed_send or replace_dry_run):
            if row["status"] == "queued" and not row["dry_run"]:
                # Another call is sending, or a send ended with an unknown outcome: never send again.
                raise ApiError(503, "send_in_progress", "A send for this contact is already in progress", retry_after=5)
            return stored_result(row)

    text, fallback_reason = finalize(body.draft, contact["name"], contact["last_service"])
    # Re-check right before sending: a STOP that landed mid-batch still blocks this message.
    opted_out = contact["status"] == "opted_out" or db.execute(
        "select 1 from opt_outs where phone = %s", [contact["phone"]]
    ).fetchone()
    status, block_reason = ("blocked", "opted_out") if opted_out else ("queued", None)
    row = db.execute(
        """update messages
              set body = %s, status = %s, block_reason = %s, fallback_reason = %s, dry_run = %s,
                  ghl_message_id = null, created_at = now()
            where id = %s returning *""",
        [text, status, block_reason, fallback_reason, dry_run, row["id"]],
    ).fetchone()
    db.commit()  # the claim is durable before GHL is called

    if opted_out:
        raise ApiError(422, "opted_out", "Contact has opted out")
    if dry_run:
        return row  # full flow ran, nothing sent; contact stays as it was

    try:
        send = ghl.send_email if config.MESSAGE_CHANNEL == "email" else ghl.send_sms
        ghl_message_id = send(contact["ghl_contact_id"], text)
    except GHLRetryable as e:
        db.execute("update messages set status = 'failed', block_reason = %s where id = %s", [RETRYABLE, row["id"]])
        db.commit()
        raise ApiError(503, RETRYABLE, str(e), retry_after=e.retry_after)
    except GHLFailed as e:
        db.execute("update messages set status = 'failed', block_reason = %s where id = %s", [e.code, row["id"]])
        db.commit()
        raise ApiError(422, e.code, str(e))

    row = db.execute(
        "update messages set status = 'sent', ghl_message_id = %s where id = %s returning *", [ghl_message_id, row["id"]]
    ).fetchone()
    db.execute(
        """update contacts
              set last_contact_at = now(), status = case when status = 'eligible' then 'contacted' else status end
            where id = %s""",
        [body.contact_id],
    )
    return row
