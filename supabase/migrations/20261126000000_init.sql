-- defib: the four core tables.

create table contacts (
  id              uuid primary key default gen_random_uuid(),
  ghl_contact_id  text not null unique,
  name            text,
  phone           text not null,
  timezone        text,
  last_service    text,
  last_contact_at timestamptz,
  status          text not null default 'eligible'
                  check (status in ('eligible', 'contacted', 'replied', 'opted_out', 'converted')),
  created_at      timestamptz not null default now()
);

create table campaigns (
  id           uuid primary key default gen_random_uuid(),
  name         text not null,
  daily_limit  integer not null check (daily_limit > 0),
  window_start time not null default '09:00',
  window_end   time not null default '18:00',
  timezone     text not null,
  dry_run      boolean not null default true,  -- safe by default: new campaigns send nothing
  status       text not null default 'active' check (status in ('active', 'paused')),
  created_at   timestamptz not null default now(),
  check (window_start < window_end)
);

create table messages (
  id             uuid primary key default gen_random_uuid(),
  campaign_id    uuid not null references campaigns (id),
  contact_id     uuid not null references contacts (id),
  direction      text not null check (direction in ('outbound', 'inbound')),
  body           text not null,
  status         text check (status in ('queued', 'sent', 'failed', 'blocked')),
  block_reason   text,
  intent         text check (intent in ('opt_out', 'interested', 'question', 'not_interested', 'unclear')),
  ghl_message_id text,
  created_at     timestamptz not null default now()
);

-- One outbound message per contact per campaign: blocks double sends.
create unique index messages_one_outbound_per_contact
  on messages (campaign_id, contact_id) where direction = 'outbound';

-- Permanent do-not-message list; imports and campaigns never delete from it.
create table opt_outs (
  phone      text primary key,
  source     text not null,
  created_at timestamptz not null default now()
);

-- Lock the tables away from Supabase's public anon/authenticated API.
-- The API connects with a role that bypasses RLS, so it is unaffected.
alter table contacts  enable row level security;
alter table campaigns enable row level security;
alter table messages  enable row level security;
alter table opt_outs  enable row level security;
