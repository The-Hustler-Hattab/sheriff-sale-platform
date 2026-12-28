-- Run as DBA. Set login passwords separately with psql \password.
BEGIN;
DO $$
BEGIN
 IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='sheriff_avm') THEN
   CREATE ROLE sheriff_avm LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
 END IF;
 IF EXISTS (SELECT FROM pg_roles WHERE rolname='sheriff_avm' AND
 (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls OR NOT rolcanlogin))
 OR EXISTS (SELECT FROM pg_auth_members WHERE member='sheriff_avm'::regrole)
 THEN RAISE EXCEPTION 'Unsafe worker role'; END IF;
END $$;
COMMIT;
