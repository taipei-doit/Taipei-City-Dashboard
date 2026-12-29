import os
import sys
from typing import List, Optional

import pytest


# Make `utils.*` importable
REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
DAGS_ROOT = os.path.join(REPO_ROOT, "Taipei-City-Dashboard-DE", "dags")
if DAGS_ROOT not in sys.path:
    sys.path.insert(0, DAGS_ROOT)

from utils.housekeeping import (  # noqa: E402
    HousekeepingConfig,
    PostgresHousekeeper,
    _config_from_dag_infos,
    _normalize_table_names,
    _parse_table_name,
)


class _StubResult:
    def __init__(self, scalar=None, rowcount: int = 0):
        self._scalar = scalar
        self.rowcount = rowcount

    def scalar(self):
        return self._scalar


class _StubEngine:
    """Records every statement. `missing` tables do not exist; `broken` tables fail on DELETE."""

    def __init__(self, deleted: int = 0, missing: Optional[List[str]] = None, broken: Optional[List[str]] = None):
        self.deleted = deleted
        self.missing = missing or []
        self.broken = broken or []
        self.statements: List[str] = []

    # engine.begin() and engine.connect().execution_options(...) both hand back this object
    def begin(self):
        return self

    def connect(self):
        return self

    def execution_options(self, **kwargs):
        assert kwargs == {"isolation_level": "AUTOCOMMIT"}
        return self

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def close(self):
        return None

    def execute(self, clause, params=None):
        sql_text = " ".join(clause.text.split())
        if "to_regclass" in sql_text:
            return _StubResult(scalar=None if params["name"] in self.missing else params["name"])
        self.statements.append(sql_text)
        if sql_text.startswith("DELETE") and any(f"FROM {name} " in sql_text for name in self.broken):
            raise RuntimeError("boom")
        return _StubResult(rowcount=self.deleted)


def test_parse_table_name_default_schema():
    assert _parse_table_name("my_table") == ("public", "my_table")


def test_parse_table_name_with_schema():
    assert _parse_table_name("custom.my_table") == ("custom", "my_table")


def test_parse_table_name_rejects_unsafe_identifier():
    with pytest.raises(ValueError):
        _parse_table_name('t"; DROP TABLE x; --')


def test_normalize_table_names():
    assert _normalize_table_names("t") == ["t"]
    assert _normalize_table_names(["t1", "", "t2"]) == ["t1", "t2"]


def test_cleanup_deletes_expired_rows_in_place_then_vacuums():
    engine = _StubEngine(deleted=42)
    hk = PostgresHousekeeper(HousekeepingConfig(retention_months=6, max_delete_rows=1000))

    assert hk.cleanup_table(engine, "public.t") == 42

    delete_sql, vacuum_sql = engine.statements
    assert delete_sql.startswith('DELETE FROM "public"."t" WHERE ctid = ANY')
    assert "\"data_time\"::timestamptz < NOW() - INTERVAL '6 months'" in delete_sql
    assert "LIMIT 1000" in delete_sql
    assert vacuum_sql == 'VACUUM (ANALYZE) "public"."t"'
    # The table is never rebuilt
    assert not any(s.upper().startswith(("CREATE", "DROP", "ALTER", "LOCK")) for s in engine.statements)


def test_cleanup_skips_vacuum_when_nothing_deleted():
    engine = _StubEngine(deleted=0)
    assert PostgresHousekeeper(HousekeepingConfig()).cleanup_table(engine, "t") == 0
    assert len(engine.statements) == 1 and engine.statements[0].startswith("DELETE")


def test_cleanup_skips_missing_table():
    engine = _StubEngine(deleted=5, missing=['"public"."gone"'])
    assert PostgresHousekeeper(HousekeepingConfig()).cleanup_table(engine, "gone") == 0
    assert engine.statements == []


def test_cleanup_missing_table_raises_when_not_ignored():
    engine = _StubEngine(missing=['"public"."gone"'])
    with pytest.raises(ValueError):
        PostgresHousekeeper(HousekeepingConfig(ignore_missing_table=False)).cleanup_table(engine, "gone")


def test_cleanup_tables_continues_after_a_failure_then_raises():
    engine = _StubEngine(deleted=3, broken=['"public"."bad"'])
    hk = PostgresHousekeeper(HousekeepingConfig(vacuum_analyze=False))

    with pytest.raises(RuntimeError, match="bad"):
        hk.cleanup_tables(engine, ["t1", "bad", "t2"])

    deleted_from = [s.split(" WHERE")[0] for s in engine.statements]
    assert deleted_from == ['DELETE FROM "public"."t1"', 'DELETE FROM "public"."bad"', 'DELETE FROM "public"."t2"']


def test_config_from_dag_infos():
    assert _config_from_dag_infos(None) == HousekeepingConfig()
    cfg = _config_from_dag_infos({"housekeeping_retention_months": "3", "housekeeping_max_delete_rows": "10"})
    assert (cfg.retention_months, cfg.max_delete_rows) == (3, 10)


def test_invalid_config_is_rejected():
    with pytest.raises(ValueError):
        PostgresHousekeeper(HousekeepingConfig(max_delete_rows=0))
    with pytest.raises(ValueError):
        PostgresHousekeeper(HousekeepingConfig(retention_months=0))
