"""PostgreSQL connection management for Aurora."""

import os

import psycopg
from psycopg.rows import dict_row


def get_connection():
    """Open a PostgreSQL connection using application credentials."""

    dsn = os.environ.get("AURORA_POSTGRES_DSN")

    if not dsn or not dsn.strip():
        raise RuntimeError(
            "AURORA_POSTGRES_DSN is required"
        )

    return psycopg.connect(
        dsn,
        row_factory=dict_row,
        connect_timeout=5,
        application_name="aurora-backend",
    )
