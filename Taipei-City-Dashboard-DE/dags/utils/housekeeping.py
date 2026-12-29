import logging
import re
from dataclasses import dataclass
from typing import Iterable, Optional, Sequence, Tuple, Union

from sqlalchemy import create_engine
from sqlalchemy.sql import text as sa_text

logger = logging.getLogger(__name__)


_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _validate_identifier(name: str, kind: str) -> None:
    if not isinstance(name, str) or not name:
        raise ValueError(f"{kind} must be a non-empty string")
    if not _IDENTIFIER_RE.match(name):
        raise ValueError(
            f"Invalid {kind} '{name}'. Only letters, numbers, underscore are allowed, "
            "and it must not start with a number."
        )


def _parse_table_name(table_name: str, default_schema: str = "public") -> Tuple[str, str]:
    """Return (schema, table). Accepts 'table' or 'schema.table'."""
    if not isinstance(table_name, str) or not table_name:
        raise ValueError("table_name must be a non-empty string")

    if "." in table_name:
        schema, table = table_name.split(".", 1)
    else:
        schema, table = default_schema, table_name

    _validate_identifier(schema, "schema")
    _validate_identifier(table, "table")
    return schema, table


def _normalize_table_names(table_names: Union[str, Sequence[str]]) -> Sequence[str]:
    if isinstance(table_names, str):
        return [table_names]
    if isinstance(table_names, (list, tuple)):
        return [t for t in table_names if t]
    raise ValueError("table_names must be a table name string or a list/tuple of table names")


@dataclass(frozen=True)
class HousekeepingConfig:
    retention_months: int = 6
    time_column: str = "data_time"
    time_cast: str = "::timestamptz"
    default_schema: str = "public"
    ignore_missing_table: bool = True
    vacuum_analyze: bool = True
    # Upper bound of rows deleted from one table in one run; a backlog is cleared over several runs.
    max_delete_rows: int = 5_000_000


class PostgresHousekeeper:
    def __init__(self, config: HousekeepingConfig):
        self._config = config
        _validate_identifier(self._config.time_column, "time_column")
        _validate_identifier(self._config.default_schema, "default_schema")

        if not isinstance(self._config.retention_months, int) or self._config.retention_months <= 0:
            raise ValueError("retention_months must be a positive integer")
        if not isinstance(self._config.max_delete_rows, int) or self._config.max_delete_rows <= 0:
            raise ValueError("max_delete_rows must be a positive integer")

    def cleanup_table(self, engine, table_name: str) -> int:
        """Delete rows older than N months in place. Returns the number of deleted rows.

        The table is never rebuilt, so its indexes, defaults, constraints and pg_stat counters
        survive, and no free disk space the size of the table is needed. Rows whose time column
        is NULL are kept.

        ponytail: at most `max_delete_rows` rows per table per run, so a backlog (first run, or
        after the DAG was paused) cannot flood WAL on a nearly full disk; it is cleared over the
        following runs. Without an index on the time column each run is one sequential scan.
        Add an index or partition by time if that scan becomes too slow.
        """

        schema, table = _parse_table_name(table_name, default_schema=self._config.default_schema)
        qualified_table = f'"{schema}"."{table}"'
        time_expr = f'"{self._config.time_column}"{self._config.time_cast or ""}'
        months = int(self._config.retention_months)
        limit = int(self._config.max_delete_rows)

        with engine.begin() as conn:
            exists = conn.execute(sa_text("SELECT to_regclass(:name)"), {"name": qualified_table}).scalar()
            if exists is None:
                if self._config.ignore_missing_table:
                    logger.warning("Housekeeping skipped missing table %s.%s", schema, table)
                    return 0
                raise ValueError(f"Housekeeping table {schema}.{table} does not exist")

            deleted = conn.execute(
                sa_text(
                    f"""
                    DELETE FROM {qualified_table}
                    WHERE ctid = ANY (ARRAY(
                        SELECT ctid FROM {qualified_table}
                        WHERE {time_expr} < NOW() - INTERVAL '{months} months'
                        LIMIT {limit}
                    ))
                    """
                )
            ).rowcount

        logger.info(
            "Housekeeping deleted %s rows older than %s months from %s.%s%s",
            deleted,
            months,
            schema,
            table,
            " (limit reached, backlog continues next run)" if deleted >= limit else "",
        )

        if self._config.vacuum_analyze and deleted:
            # VACUUM makes the freed space reusable by new rows; it must run outside a transaction block.
            conn = engine.connect().execution_options(isolation_level="AUTOCOMMIT")
            try:
                conn.execute(sa_text(f"VACUUM (ANALYZE) {qualified_table}"))
                logger.info("Housekeeping VACUUM (ANALYZE) done on %s.%s", schema, table)
            finally:
                conn.close()

        return deleted

    def cleanup_tables(self, engine, table_names: Iterable[str]) -> int:
        """Clean every table. A failing table does not stop the others; raises at the end if any failed."""
        total = 0
        failed = []
        for name in table_names:
            try:
                total += self.cleanup_table(engine, name)
            except Exception:
                logger.exception("Housekeeping failed on table %s", name)
                failed.append(str(name))
        if failed:
            raise RuntimeError(f"Housekeeping failed on: {', '.join(failed)}")
        return total


def _config_from_dag_infos(dag_infos: Optional[dict]) -> HousekeepingConfig:
    if not dag_infos:
        return HousekeepingConfig()

    return HousekeepingConfig(
        retention_months=int(dag_infos.get("housekeeping_retention_months", 6)),
        time_column=str(dag_infos.get("housekeeping_time_column", "data_time")),
        time_cast=str(dag_infos.get("housekeeping_time_cast", "::timestamptz")),
        default_schema=str(dag_infos.get("housekeeping_default_schema", "public")),
        ignore_missing_table=bool(dag_infos.get("housekeeping_ignore_missing_table", True)),
        vacuum_analyze=bool(dag_infos.get("housekeeping_vacuum_analyze", True)),
        max_delete_rows=int(dag_infos.get("housekeeping_max_delete_rows", 5_000_000)),
    )


def housekeep_tables(
    table_names: Union[str, Sequence[str]],
    **kwargs,
) -> int:
    """Airflow-friendly housekeeping entrypoint (delete expired rows in place).

    Usage inside ETL function:
        from utils.housekeeping import housekeep_tables
        housekeep_tables(history_table, **kwargs)

    Required in kwargs:
        ready_data_db_uri (from CommonDag)

    Optional in kwargs:
        dag_infos: can include:
          - housekeeping_retention_months (default 6)
          - housekeeping_time_column (default 'data_time')
          - housekeeping_default_schema (default 'public')
          - housekeeping_ignore_missing_table (default True)
          - housekeeping_vacuum_analyze (default True)
          - housekeeping_max_delete_rows (default 5,000,000 per table per run)

    Returns:
        Total deleted rows.
    """

    ready_data_db_uri = kwargs.get("ready_data_db_uri")
    if not ready_data_db_uri:
        raise ValueError("Missing ready_data_db_uri in kwargs")

    dag_infos = kwargs.get("dag_infos")
    config = _config_from_dag_infos(dag_infos)

    engine = create_engine(ready_data_db_uri)
    housekeeper = PostgresHousekeeper(config)

    normalized = _normalize_table_names(table_names)
    return housekeeper.cleanup_tables(engine, normalized)
