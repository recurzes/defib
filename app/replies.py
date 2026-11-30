import re
from typing import Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.contacts import normalize_phone
from app.db import get_db
from app.errors import ApiError
from app.ghl import GHLFailed, GHLRetryable, get_ghl

router = APIRouter(prefix="/replies")

# A whole message that is a stop keyword ("STOP", " stop ", "Stop!"), or one that starts with an unambiguous one
# ("Stop please", "unsubscribe me"). END / QUIT / CANCEL only count alone: "End of the month works" is a normal reply.
STOP_RE = re.compile(r"^\W*(?:(?:stop|stopall|unsubscribe)\b.*|(?:cancel|end|quit)\W*)$", re.IGNORECASE | re.DOTALL)


def is_stop(text: str) -> bool:
    return bool(STOP_RE.match(text.strip()))


class ReplyIn(BaseModel):
    # n8n maps GHL's inbound webhook to these fields. Both ids are optional: an unknown sender is stored anyway.
    ghl_contact_id: str | None = None
    phone: str | None = None
    body: str = ""
    ghl_message_id: str | None = None


class IntentIn(BaseModel):
    intent: Literal["interested", "question", "not_interested", "unclear"]  # opt_out is set only by a stop keyword


@router.post("", status_code=201)
def receive_reply(body: ReplyIn, db: psycopg.Connection = Depends(get_db)) -> dict:
    phone = normalize_phone(body.phone) if body.phone else None
    contact = None
    if body.ghl_contact_id:
        contact = db.execute("select id, phone, name from contacts where ghl_contact_id = %s", [body.ghl_contact_id]).fetchone()
    if contact is None and phone:
        contact = db.execute("select id, phone, name from contacts where phone = %s order by created_at limit 1", [phone]).fetchone()

    campaign_id = None
    if contact:  # the campaign that last actually texted them
        last = db.execute(
            """select campaign_id from messages
                where contact_id = %s and direction = 'outbound' and status = 'sent'
                order by created_at desc limit 1""",
            [contact["id"]],
        ).fetchone()
        campaign_id = last and last["campaign_id"]

    opt_out = is_stop(body.body)
    row = db.execute(
        """insert into messages (campaign_id, contact_id, direction, body, intent, ghl_message_id, from_phone)
           values (%s, %s, 'inbound', %s, %s, %s, %s) returning *""",
        [campaign_id, contact and contact["id"], body.body, "opt_out" if opt_out else None, body.ghl_message_id,
         phone or body.phone],
    ).fetchone()

    if opt_out:
        phones = {p for p in (contact and contact["phone"], phone) if p}
        for p in phones:
            db.execute("insert into opt_outs (phone, source) values (%s, 'reply') on conflict do nothing", [p])
    if contact:
        db.execute(
            """update contacts set status = case
                 when %s then 'opted_out'
                 when status in ('opted_out', 'converted') then status
                 else 'replied' end
               where id = %s""",
            [opt_out, contact["id"]],
        )
    db.commit()  # the opt-out is durable before n8n hears back
    return row | {"opt_out": opt_out, "contact_name": contact and contact["name"]}  # name for the Slack alert


@router.patch("/{reply_id}/intent")
def set_intent(reply_id: UUID, body: IntentIn, db: psycopg.Connection = Depends(get_db), ghl=Depends(get_ghl)) -> dict:
    reply = db.execute(
        """select m.intent, c.ghl_contact_id from messages m left join contacts c on c.id = m.contact_id
            where m.id = %s and m.direction = 'inbound'""",
        [reply_id],
    ).fetchone()
    if reply is None:
        raise HTTPException(404, "Reply not found")
    if reply["intent"] == "opt_out":
        raise ApiError(409, "opted_out", "Reply is an opt-out; its intent can't be changed")
    row = db.execute("update messages set intent = %s where id = %s returning *", [body.intent, reply_id]).fetchone()
    db.commit()  # the intent is saved even if tagging fails

    if reply["ghl_contact_id"] is None:  # unknown sender: nothing to tag
        return row | {"tagged": False}
    try:
        ghl.add_tag(reply["ghl_contact_id"], f"defib:{body.intent}")
    except GHLRetryable as e:
        raise ApiError(503, "ghl_unavailable", f"Intent saved; tagging failed: {e}", retry_after=e.retry_after)
    except GHLFailed as e:
        raise ApiError(422, e.code, f"Intent saved; tagging failed: {e}")
    return row | {"tagged": True}
