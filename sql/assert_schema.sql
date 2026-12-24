-- HelpFlow schema assertions (spec E1 Required tests / acceptance).
-- Proves: (1) the conversations.status CHECK enum, (2) the UNIQUE
-- (tenant_id, channel, external_ref) key, (3) email masking in the view. Who may
-- read the views is covered by assert_no_public_access.sql. Non-destructive: everything runs in one transaction
-- that ROLLBACKs at the end, so it's safe to run against any environment.
--
-- Run:  psql "$SUPABASE_DB_URL" -v ON_ERROR_STOP=1 -f sql/assert_schema.sql
-- Paste the transcript into the session summary.

\set ON_ERROR_STOP on
begin;

\echo '=== seed a throwaway tenant + conversation + message ==='
insert into tenants (id, name, website_url)
  values ('00000000-0000-0000-0000-0000000000aa', 'Assert Co', 'https://assert.example');
insert into conversations (id, tenant_id, channel, external_ref, customer_email)
  values ('00000000-0000-0000-0000-0000000000b1',
          '00000000-0000-0000-0000-0000000000aa', 'web', 'sess-1', 'john@acme.com');
insert into messages (conversation_id, role, body)
  values ('00000000-0000-0000-0000-0000000000b1', 'user', 'do you ship to Canada?');

\echo
\echo '=== 1. CHECK: status=''bogus'' must be rejected ==='
do $$ begin
  begin
    insert into conversations (tenant_id, channel, external_ref, status)
      values ('00000000-0000-0000-0000-0000000000aa', 'web', 'sess-bogus', 'bogus');
    raise exception 'ASSERT FAIL: bogus status was accepted';
  exception when check_violation then
    raise notice 'OK: status CHECK rejected ''bogus''';
  end;
end $$;

\echo
\echo '=== 2. UNIQUE: duplicate (tenant_id, channel, external_ref) must be rejected ==='
do $$ begin
  begin
    insert into conversations (tenant_id, channel, external_ref)
      values ('00000000-0000-0000-0000-0000000000aa', 'web', 'sess-1');
    raise exception 'ASSERT FAIL: duplicate (tenant,channel,external_ref) was accepted';
  exception when unique_violation then
    raise notice 'OK: UNIQUE rejected the duplicate find-or-create key';
  end;
end $$;

\echo
\echo '=== 3. v_conversations masks the customer email ==='
do $$
declare
  masked text;
begin
  select customer_email into masked from v_conversations
   where tenant_id = '00000000-0000-0000-0000-0000000000aa';
  if masked is distinct from 'j***@acme.com' then
    raise exception 'ASSERT FAIL: expected j***@acme.com, got %', masked;
  end if;
  raise notice 'OK: email masked as %', masked;
end $$;

\echo
\echo '=== rollback (non-destructive) ==='
rollback;
