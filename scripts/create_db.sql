-- ---------------------------------------------------------------------------
-- Purple Setup Scanner - database bootstrap
--
-- Creates the application database. It does NOT create any tables: the table
-- layout is owned by Alembic migrations (see services/scanner/migrations) and
-- is applied with `alembic upgrade head`.
--
-- Run it against the "postgres" maintenance database, as a superuser:
--
--   Windows PowerShell:
--     & "C:\Program Files\PostgreSQL\18\bin\psql.exe" -U postgres -h localhost `
--         -d postgres -f scripts\create_db.sql
--
--   Git Bash / Linux / macOS:
--     psql -U postgres -h localhost -d postgres -f scripts/create_db.sql
--
-- The one-liner equivalent, if you would rather not use this file:
--
--     psql -U postgres -h localhost -c "CREATE DATABASE purple_scanner;"
--
-- PostgreSQL has no "CREATE DATABASE IF NOT EXISTS", so the \gexec trick below
-- is used to make this file safe to run twice.
-- ---------------------------------------------------------------------------

-- Create the database only when it does not already exist.
SELECT 'CREATE DATABASE purple_scanner'
WHERE NOT EXISTS (
    SELECT 1 FROM pg_database WHERE datname = 'purple_scanner'
)\gexec

-- ---------------------------------------------------------------------------
-- OPTIONAL: a dedicated, non-superuser application role.
--
-- The default DATABASE_URL in .env.example connects as the "postgres"
-- superuser, which is fine for a local developer machine. For anything shared
-- or internet-reachable, create a role that owns only this database instead,
-- then point DATABASE_URL at it:
--
--   DATABASE_URL=postgresql+psycopg://purple_scanner:CHANGE_ME@localhost:5432/purple_scanner
--
-- Uncomment the block below and replace CHANGE_ME with a real password before
-- running it. The role needs ownership (not just CONNECT) because Alembic
-- migrations create and alter tables.
-- ---------------------------------------------------------------------------

-- SELECT 'CREATE ROLE purple_scanner LOGIN PASSWORD ''CHANGE_ME'''
-- WHERE NOT EXISTS (
--     SELECT 1 FROM pg_roles WHERE rolname = 'purple_scanner'
-- )\gexec
--
-- ALTER DATABASE purple_scanner OWNER TO purple_scanner;
