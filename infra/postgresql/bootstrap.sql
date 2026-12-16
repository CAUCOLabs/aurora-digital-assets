-- Aurora PostgreSQL bootstrap.
-- Execute as database administrator on a fresh aurora database.
-- Application credentials must be provisioned separately.

BEGIN;

CREATE ROLE aurora_migrator
    NOLOGIN
    NOSUPERUSER
    NOCREATEDB
    NOCREATEROLE
    NOREPLICATION
    NOBYPASSRLS;

CREATE ROLE aurora_app
    NOLOGIN
    NOSUPERUSER
    NOCREATEDB
    NOCREATEROLE
    NOREPLICATION
    NOBYPASSRLS;

REVOKE ALL ON DATABASE aurora FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM PUBLIC;

GRANT CONNECT ON DATABASE aurora
    TO aurora_migrator, aurora_app;

CREATE SCHEMA core AUTHORIZATION aurora_migrator;
CREATE SCHEMA evidence AUTHORIZATION aurora_migrator;

CREATE SCHEMA migration AUTHORIZATION aurora_migrator;

REVOKE ALL ON SCHEMA migration FROM PUBLIC;
REVOKE ALL ON SCHEMA migration FROM aurora_app;

SET LOCAL ROLE aurora_migrator;

CREATE TABLE migration.schema_migrations (
    version INTEGER PRIMARY KEY CHECK (version > 0),
    filename TEXT NOT NULL UNIQUE,
    checksum_sha256 TEXT NOT NULL
        CHECK (checksum_sha256 ~ '^[0-9a-f]{64}$'),
    applied_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

RESET ROLE;

REVOKE ALL ON TABLE migration.schema_migrations
    FROM PUBLIC, aurora_app;



REVOKE ALL ON SCHEMA core, evidence FROM PUBLIC;

GRANT USAGE ON SCHEMA core, evidence TO aurora_app;

ALTER DEFAULT PRIVILEGES
    FOR ROLE aurora_migrator
    IN SCHEMA core, evidence
    GRANT SELECT, INSERT, UPDATE, DELETE
    ON TABLES TO aurora_app;

ALTER DEFAULT PRIVILEGES
    FOR ROLE aurora_migrator
    IN SCHEMA core, evidence
    GRANT USAGE ON SEQUENCES TO aurora_app;

ALTER ROLE aurora_migrator
    IN DATABASE aurora SET search_path = pg_catalog;

ALTER ROLE aurora_app
    IN DATABASE aurora SET search_path = pg_catalog;

COMMIT;
