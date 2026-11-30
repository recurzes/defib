from datetime import datetime
from uuid import UUID

import psycopg

from app import config
from app.messages import RETRYABLE

# Outbound rows that count toward the daily limit.
COUNTED_STATUSES = ("queued", "sent")
# Dry-run rows only matter while the campaign is still in dry run: once it goes live they
# neither use up the daily limit nor hide the contact (POST /messages replaces them).


def eligible_contacts(db: psycopg.Connection, campaign_id: UUID, now: datetime, limit: int) -> list[dict] | None:
    """Who may be messaged right now for this campaign. None if the campaign doesn't exist."""
    campaign = db.execute(
        """select c.status, c.daily_limit,
                  (select count(*) from messages m
                    where m.campaign_id = c.id and m.direction = 'outbound'
                      and m.status = any(%(counted)s)
                      and (not m.dry_run or c.dry_run)
                      -- "today" is midnight-to-midnight in the campaign's timezone
                      and m.created_at >= date_trunc('day', %(now)s at time zone c.timezone) at time zone c.timezone
                  ) as sent_today
             from campaigns c where c.id = %(id)s""",
        {"id": campaign_id, "now": now, "counted": list(COUNTED_STATUSES)},
    ).fetchone()
    if campaign is None:
        return None
    remaining = min(limit, campaign["daily_limit"] - campaign["sent_today"])
    if campaign["status"] != "active" or remaining <= 0:
        return []

    return db.execute(
        """select ct.id, ct.ghl_contact_id, ct.name, ct.phone, coalesce(ct.timezone, c.timezone) as timezone,
                  ct.last_service, ct.last_contact_at,
                  floor(extract(epoch from %(now)s - ct.last_contact_at) / 86400)::int as days_since_last_contact
             from contacts ct
             join campaigns c on c.id = %(id)s
            -- replied/converted contacts are handled by a human; opted_out never gets messaged
            where ct.status in ('eligible', 'contacted')
              and not exists (select 1 from opt_outs o where o.phone = ct.phone)
              and (ct.last_contact_at is null or ct.last_contact_at < %(now)s - make_interval(days => %(cooldown)s))
              and not exists (select 1 from messages m
                               where m.campaign_id = c.id and m.contact_id = ct.id and m.direction = 'outbound'
                                 and (not m.dry_run or c.dry_run)
                                 -- GHL was down, nothing went out: POST /messages sends it again
                                 and not (m.status = 'failed' and m.block_reason is not distinct from %(retryable)s))
              and (%(now)s at time zone coalesce(ct.timezone, c.timezone))::time >= c.window_start
              and (%(now)s at time zone coalesce(ct.timezone, c.timezone))::time < c.window_end
            order by ct.last_contact_at nulls first, ct.id
            limit %(remaining)s""",
        {"id": campaign_id, "now": now, "cooldown": config.COOLDOWN_DAYS, "remaining": remaining, "retryable": RETRYABLE},
    ).fetchall()
