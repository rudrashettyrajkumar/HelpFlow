-- Remove public (anon / authenticated) access to the dashboard views.
--
-- 002 and 005 granted SELECT on these views to `anon`. The views run as their
-- owner, so base-table RLS does not apply to them, and they carry no tenant
-- predicate: anyone holding the anon key (it ships in the portal's JavaScript)
-- could read every tenant's conversation previews, questions and activity.
-- "Tenant-scoped" was only a filter in browser code.
--
-- The console now reads through FastAPI (`GET /conversations`,
-- `GET /admin/analytics`), which checks workspace ownership. No browser role
-- needs anything in this schema.
--
-- Three layers, so one mistake does not reopen the hole:
--   1. revoke every grant on the views;
--   2. security_invoker: even if a grant returns, base-table RLS applies to the
--      caller (Postgres 15+);
--   3. stop Supabase's default privileges from granting future tables/views.
--
-- Additive and idempotent. 002/005 re-grant when re-run, so always apply the
-- files through scripts/apply-sql.sh, which runs them in ONE transaction.

begin;

do $$
declare
  role_name text;
begin
  -- `authenticated` exists on Supabase but not necessarily on plain Postgres.
  foreach role_name in array array['anon', 'authenticated'] loop
    if exists (select 1 from pg_roles where rolname = role_name) then
      execute format(
        'revoke all on v_conversations, v_funnel, v_gaps, v_events, v_gap_clusters from %I',
        role_name
      );
      execute format(
        'revoke all on tenants, sources, conversations, messages, escalations, events, '
        'users, premium_leads, gap_clusters from %I',
        role_name
      );
      execute format(
        'alter default privileges in schema public revoke all on tables from %I', role_name
      );
    end if;
  end loop;
end $$;

revoke all on v_conversations, v_funnel, v_gaps, v_events, v_gap_clusters from public;

alter view v_conversations set (security_invoker = true);
alter view v_funnel        set (security_invoker = true);
alter view v_gaps          set (security_invoker = true);
alter view v_events        set (security_invoker = true);
alter view v_gap_clusters  set (security_invoker = true);

commit;
