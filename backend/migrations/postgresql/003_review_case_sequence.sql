-- Aurora PostgreSQL migration 003
-- Concurrent allocation of generated review case identifiers.
-- Identifiers 001-003 are reserved for DemoAdminService.

CREATE SEQUENCE core.review_case_number_seq
    AS BIGINT
    INCREMENT BY 1
    MINVALUE 4
    START WITH 4
    CACHE 1
    NO CYCLE;

GRANT USAGE ON SEQUENCE core.review_case_number_seq
    TO aurora_app;
