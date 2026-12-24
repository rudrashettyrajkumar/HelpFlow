-- The browser role that 002, 003 and 005 revoke from and grant to.
--
-- Supabase creates `anon` itself. Neon and plain Postgres do not have it, and the
-- later files would stop with "role anon does not exist". It cannot log in and ends
-- up with no privileges (007). Membership lets assert_*.sql test as this role.

begin;

do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'anon') then
    create role anon nologin;
    execute format('grant anon to %I', current_user);
  end if;
end $$;

commit;
