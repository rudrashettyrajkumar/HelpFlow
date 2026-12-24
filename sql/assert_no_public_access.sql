-- Proves no browser-facing role can read tenant data (007). Read-only apart
-- from a throwaway table, and rolled back at the end.
--
-- Run:  psql "$SUPABASE_DB_URL" -v ON_ERROR_STOP=1 -f sql/assert_no_public_access.sql

\set ON_ERROR_STOP on
begin;

create table assert_future_table (id int);

do $$
declare
  role_name text;
  relation  text;
begin
  foreach role_name in array array['anon', 'authenticated'] loop
    continue when not exists (select 1 from pg_roles where rolname = role_name);
    foreach relation in array array[
      'v_conversations', 'v_funnel', 'v_gaps', 'v_events', 'v_gap_clusters',
      'tenants', 'sources', 'conversations', 'messages', 'escalations', 'events',
      'users', 'premium_leads', 'gap_clusters', 'chunks', 'assert_future_table'
    ] loop
      if has_table_privilege(role_name, relation, 'select, insert, update, delete') then
        raise exception 'ASSERT FAIL: % still has access to %', role_name, relation;
      end if;
    end loop;
    raise notice 'OK: % has no access to any table or view', role_name;
  end loop;
end $$;

do $$
declare
  open_views text;
begin
  select string_agg(relname, ', ') into open_views
    from pg_class
   where relkind = 'v' and relnamespace = 'public'::regnamespace and relname like 'v\_%'
     and not coalesce('security_invoker=true' = any(reloptions), false);
  if open_views is not null then
    raise exception 'ASSERT FAIL: views without security_invoker: %', open_views;
  end if;
  raise notice 'OK: every v_* view is security_invoker';
end $$;

rollback;
