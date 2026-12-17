"""Transaction coordination for prototype audit and review data."""

from psycopg import Connection


LOCK_NAMESPACE = 731820
LOCK_RESOURCE = 2


def _validate_connection(connection: Connection) -> None:
    if connection.closed:
        raise RuntimeError(
            "Coordination requires an open connection"
        )

    if connection.autocommit:
        raise RuntimeError(
            "Coordination requires a transaction"
        )


def lock_operational_data(connection: Connection) -> None:
    """Acquire shared access before case locks, reads or writes."""

    _validate_connection(connection)

    connection.execute(
        """
        SELECT pg_catalog.pg_advisory_xact_lock_shared(
            %s::integer,
            %s::integer
        )
        """,
        (LOCK_NAMESPACE, LOCK_RESOURCE),
    )


def lock_administrative_data(connection: Connection) -> None:
    """Acquire exclusive access before administrative mutations."""

    _validate_connection(connection)

    connection.execute(
        """
        SELECT pg_catalog.pg_advisory_xact_lock(
            %s::integer,
            %s::integer
        )
        """,
        (LOCK_NAMESPACE, LOCK_RESOURCE),
    )
