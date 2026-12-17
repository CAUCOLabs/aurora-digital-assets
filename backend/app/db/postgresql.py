"""PostgreSQL connection management for Aurora."""

import psycopg
from psycopg.rows import dict_row

from app.core.storage_config import get_postgresql_dsn


def get_connection():
    """Open a PostgreSQL connection using application credentials."""

    dsn = get_postgresql_dsn()

    return psycopg.connect(
        dsn,
        row_factory=dict_row,
        connect_timeout=5,
        application_name="aurora-backend",
    )
