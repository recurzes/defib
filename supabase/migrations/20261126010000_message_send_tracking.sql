-- Dry-run rows are stored like real ones but never sent; this flag tells them apart.
alter table messages add column dry_run boolean not null default false;
-- Why the AI draft was replaced by the template (validator reason code), null if the draft was used.
alter table messages add column fallback_reason text;
