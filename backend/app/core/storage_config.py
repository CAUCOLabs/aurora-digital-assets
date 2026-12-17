"""Central persistence configuration for Aurora."""

import os
from pathlib import Path
from typing import Literal


StorageBackend = Literal["sqlite", "postgresql"]

LEGACY_BACKEND_VARIABLES = (
    "AURORA_AUTH_BACKEND",
    "AURORA_AUDIT_BACKEND",
    "AURORA_REVIEW_BACKEND",
)


def resolve_dsn(variable: str) -> str:
    """Resolve a DSN from an environment variable or a secret file."""

    file_variable = f"{variable}_FILE"

    if variable in os.environ and file_variable in os.environ:
        raise RuntimeError(
            f"{variable} and {file_variable} are mutually exclusive"
        )

    if file_variable in os.environ:
        filename = os.environ[file_variable]

        if not filename.strip():
            raise RuntimeError(
                f"{file_variable} must specify a file"
            )

        try:
            dsn = Path(filename).read_text(
                encoding="utf-8"
            ).rstrip("\r\n")
        except (OSError, UnicodeError, ValueError):
            raise RuntimeError(
                f"Unable to read {file_variable}"
            ) from None

        if not dsn.strip():
            raise RuntimeError(
                f"{file_variable} contains an empty DSN"
            )

        return dsn

    dsn = os.environ.get(variable)

    if not dsn or not dsn.strip():
        raise RuntimeError(f"{variable} is required")

    return dsn


def get_postgresql_dsn() -> str:
    """Return application credentials without exposing their value."""

    return resolve_dsn("AURORA_POSTGRES_DSN")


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
