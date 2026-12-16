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
