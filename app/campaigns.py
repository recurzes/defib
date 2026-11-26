from datetime import UTC, date, datetime, time
from typing import Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query
from psycopg import sql
from pydantic import BaseModel, Field, model_validator

from app.db import get_db
from app.eligibility import eligible_contacts
from app.timezone import Timezone

router = APIRouter(prefix="/campaigns")


class CampaignCreate(BaseModel):
    name: str = Field(min_length=1)
    daily_limit: int = Field(gt=0)
    window_start: time = time(9)
    window_end: time = time(18)
    timezone: Timezone
    dry_run: bool = True  # every new campaign starts in dry run

    @model_validator(mode="after")
    def window_order(self):
        if self.window_start >= self.window_end:
            raise ValueError("window_start must be before window_end")
        return self


class CampaignUpdate(BaseModel):
    # Omitted or null fields are left unchanged.
    daily_limit: int | None = Field(None, gt=0)
    window_start: time | None = None
    window_end: time | None = None
    timezone: Timezone | None = None
    dry_run: bool | None = None
    status: Literal["active", "paused"] | None = None


@router.post("", status_code=201)
def create_campaign(body: CampaignCreate, db: psycopg.Connection = Depends(get_db)) -> dict:
    return db.execute(
        """insert into campaigns (name, daily_limit, window_start, window_end, timezone, dry_run)
           values (%(name)s, %(daily_limit)s, %(window_start)s, %(window_end)s, %(timezone)s, %(dry_run)s)
           returning *""",
        body.model_dump(),
    ).fetchone()


@router.patch("/{campaign_id}")
def update_campaign(campaign_id: UUID, body: CampaignUpdate, db: psycopg.Connection = Depends(get_db)) -> dict:
    changes = body.model_dump(exclude_none=True)
    if not changes:
        raise HTTPException(422, "No fields to update")
    # Column names come from the model's fields, never from raw input.
    assignments = sql.SQL(", ").join(sql.SQL("{} = {}").format(sql.Identifier(k), sql.Placeholder(k)) for k in changes)
    try:
        row = db.execute(
            sql.SQL("update campaigns set {} where id = %(id)s returning *").format(assignments),
            {**changes, "id": campaign_id},
        ).fetchone()
    except psycopg.errors.CheckViolation:
        raise HTTPException(422, "window_start must be before window_end")
    if row is None:
        raise HTTPException(404, "Campaign not found")
    return row


@router.get("/{campaign_id}/next-batch")
def next_batch(
    campaign_id: UUID,
    limit: int = Query(ge=1, description="Per-run cap"),
    db: psycopg.Connection = Depends(get_db),
) -> dict:
    contacts = eligible_contacts(db, campaign_id, datetime.now(UTC), limit)
    if contacts is None:
        raise HTTPException(404, "Campaign not found")
    return {"contacts": contacts}


@router.get("/{campaign_id}/stats")
def stats(
    campaign_id: UUID,
    day: date | None = Query(None, alias="date", description="Only this day, in the campaign's timezone"),
    db: psycopg.Connection = Depends(get_db),
) -> dict:
    campaign = db.execute("select timezone from campaigns where id = %s", [campaign_id]).fetchone()
    if campaign is None:
        raise HTTPException(404, "Campaign not found")
    where = """from messages where campaign_id = %(id)s
                and (%(day)s::date is null or (created_at at time zone %(tz)s)::date = %(day)s)"""
    params = {"id": campaign_id, "day": day, "tz": campaign["timezone"]}
    # Dry-run drafts stay 'queued' and get their own count, so they never inflate 'sent'.
    # A block is a block in dry run too: nothing went out, and the digest lists why.
    counts = db.execute(
        f"""select
              count(*) filter (where direction = 'outbound' and status = 'sent' and not dry_run) as sent,
              count(*) filter (where direction = 'outbound' and status = 'blocked') as blocked,
              count(*) filter (where direction = 'outbound' and status = 'failed' and not dry_run) as failed,
              count(*) filter (where direction = 'outbound' and status = 'queued' and dry_run) as dry_run,
              count(*) filter (where direction = 'inbound') as replies,
              count(*) filter (where direction = 'inbound' and intent = 'opt_out') as opt_outs,
              count(*) filter (where direction = 'inbound' and intent = 'interested') as interested
            {where}""",
        params,
    ).fetchone()
    reasons = db.execute(
        f"select block_reason, count(*) {where} and direction = 'outbound' and status = 'blocked' group by block_reason",
        params,
    ).fetchall()
    return {"campaign_id": campaign_id, "date": day} | counts | {
        "blocked_reasons": {r["block_reason"]: r["count"] for r in reasons}
    }
