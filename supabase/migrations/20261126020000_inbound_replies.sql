-- A reply from an unknown sender, or from a contact no campaign has messaged, is still stored:
-- inbound rows may have no campaign or contact. Outbound rows still need both.
alter table messages alter column campaign_id drop not null, alter column contact_id drop not null;
alter table messages add constraint messages_outbound_has_campaign_and_contact
  check (direction = 'inbound' or (campaign_id is not null and contact_id is not null));

-- The sender's phone on inbound replies, so an unknown sender can still be found.
alter table messages add column from_phone text;
