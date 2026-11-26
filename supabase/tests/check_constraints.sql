-- Checks the task-02 constraints. Runs in a transaction and rolls back, so it leaves no data.
-- Raises an exception if any rule does not hold; prints "constraints ok" when all pass.
begin;

do $$
declare
  camp uuid;
  cont uuid;
begin
  insert into campaigns (name, daily_limit, timezone) values ('check', 10, 'UTC') returning id into camp;
  insert into contacts (ghl_contact_id, phone) values ('check-1', '+15550000000') returning id into cont;

  insert into messages (campaign_id, contact_id, direction, body, status) values (camp, cont, 'outbound', 'hi', 'sent');
  begin
    insert into messages (campaign_id, contact_id, direction, body, status) values (camp, cont, 'outbound', 'hi again', 'sent');
    raise exception 'FAIL: second outbound message was allowed';
  exception when unique_violation then null;
  end;

  insert into messages (campaign_id, contact_id, direction, body) values (camp, cont, 'inbound', 'reply 1');
  insert into messages (campaign_id, contact_id, direction, body) values (camp, cont, 'inbound', 'reply 2');

  insert into opt_outs (phone, source) values ('+15550000000', 'check');
  begin
    insert into opt_outs (phone, source) values ('+15550000000', 'check');
    raise exception 'FAIL: duplicate opt_outs phone was allowed';
  exception when unique_violation then null;
  end;

  raise notice 'constraints ok';
end $$;

rollback;
