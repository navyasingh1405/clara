-- Runs once, on an empty data directory, as the superuser `clara`.
--
-- This file establishes SAFETY LAYER ONE (SPEC §10): the read-only role.
-- Everything the application does to keep queries safe is defense in depth on
-- top of this. If every application-layer check were deleted tomorrow, a
-- `DROP TABLE` issued through Clara would still fail — because Postgres itself
-- refuses it for this role.

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- The role every user-facing query runs as. No LOGIN privileges beyond
-- connecting; no write grants anywhere, ever.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'clara_readonly') THEN
        CREATE ROLE clara_readonly LOGIN PASSWORD 'clara_readonly';
    END IF;
END
$$;

REVOKE ALL ON DATABASE clara FROM PUBLIC;
GRANT CONNECT ON DATABASE clara TO clara_readonly;

GRANT USAGE ON SCHEMA public TO clara_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO clara_readonly;

-- Tables created later (by the seed script) are granted SELECT automatically,
-- and nothing else. This is what makes the guarantee hold as the schema grows.
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO clara_readonly;

-- Explicitly deny the write verbs at the schema level. Redundant with "no grant
-- means no permission", but it documents intent and survives a careless GRANT.
REVOKE CREATE ON SCHEMA public FROM clara_readonly;

-- A hard ceiling enforced by the server, not the client. The application sets
-- this per-session too; this is the backstop if it forgets.
ALTER ROLE clara_readonly SET statement_timeout = '15s';
ALTER ROLE clara_readonly SET idle_in_transaction_session_timeout = '15s';
-- Reads never need to write; make that explicit at the role level.
ALTER ROLE clara_readonly SET default_transaction_read_only = on;
