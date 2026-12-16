-- Aurora PostgreSQL migration 002
-- Concurrent allocation of generated audit event identifiers.
-- Identifiers 001-004 are reserved for DemoAdminService.

CREATE SEQUENCE core.audit_event_number_seq
    AS BIGINT
    INCREMENT BY 1
    MINVALUE 5
    START WITH 5
    CACHE 1
    NO CYCLE;

GRANT USAGE ON SEQUENCE core.audit_event_number_seq
    TO aurora_app;
