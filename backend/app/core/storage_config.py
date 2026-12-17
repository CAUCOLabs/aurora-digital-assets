"""Central persistence configuration for Aurora."""

import os
from typing import Literal


StorageBackend = Literal["sqlite", "postgresql"]

LEGACY_BACKEND_VARIABLES = (
    "AURORA_AUTH_BACKEND",
    "AURORA_AUDIT_BACKEND",
    "AURORA_REVIEW_BACKEND",
)


def get_postgresql_dsn() -> str:
    """Return application credentials without exposing their value."""

    dsn = os.environ.get("AURORA_POSTGRES_DSN")

    if not dsn or not dsn.strip():
        raise RuntimeError(
            "AURORA_POSTGRES_DSN is required"
        )

    return dsn


def get_storage_backend() -> StorageBackend:
    """Resolve and validate the application persistence backend."""

    legacy_variables = [
        name
        for name in LEGACY_BACKEND_VARIABLES
        if name in os.environ
    ]

    if legacy_variables:
        raise RuntimeError(
            "Legacy storage selectors are unsupported: "
            + ", ".join(legacy_variables)
            + ". Use AURORA_STORAGE_BACKEND."
        )

    backend = os.environ.get(
        "AURORA_STORAGE_BACKEND",
        "sqlite",
    ).strip().lower()

    if backend == "sqlite":
        return "sqlite"

    if backend == "postgresql":
        get_postgresql_dsn()
        return "postgresql"

    raise RuntimeError(
        "Invalid AURORA_STORAGE_BACKEND; "
        "expected sqlite or postgresql"
    )
