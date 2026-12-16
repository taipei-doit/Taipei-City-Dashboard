from airflow import DAG
from operators.common_pipeline import CommonDag

URL = "https://tpcems.tier.org.tw/api/tpcems/open/home/tender-solar-power-ratio-daily"

COL_MAP = {
    "data_time": "timestamp with time zone",
    "total_capacity_kwp": "double precision",
    "ratio": "double precision",
    "valid_interval_count": "integer",
}


def _transform(records):
    """API records -> ready dataframe, one row per hour (all 24 hours of each day kept)."""
    import pandas as pd

    data = pd.DataFrame(records)
    data["data_time"] = (
        pd.to_datetime(data["date"]) + pd.to_timedelta(data["hour"], unit="h")
    ).dt.tz_localize("Asia/Taipei")
    data = data.rename(
        columns={
            "totalCapacityKwp": "total_capacity_kwp",
            "validIntervalCount": "valid_interval_count",
        }
    )
    return data[list(COL_MAP)]


def _fetch(day=None):
    import requests

    params = {"date": day.strftime("%Y-%m-%d")} if day else None
    res = requests.get(URL, params=params, timeout=60)
    res.raise_for_status()
    records = res.json()
    if not records:
        raise ValueError(f"TPCEMS solar power API returned no records (date={day})")
    return _transform(records)


def _solar_power_ratio_tpe(**kwargs):
    from datetime import timedelta

    from sqlalchemy import create_engine
    from sqlalchemy.sql import text as sa_text
    from utils.generate_sql_to_create_DB_table import generate_sql_to_create_db_table
    from utils.get_time import get_tpe_now_time
    from utils.load_stage import (
        drop_duplicated_after_saving,
        save_dataframe_to_postgresql,
        update_lasttime_in_data_to_dataset_info,
    )

    dag_infos = kwargs.get("dag_infos")
    table = dag_infos.get("ready_data_default_table")
    history_table = dag_infos.get("ready_data_history_table")

    engine = create_engine(kwargs.get("ready_data_db_uri"))
    with engine.connect() as conn:
        for name in (table, history_table):
            conn.execute(
                sa_text(
                    generate_sql_to_create_db_table(name, COL_MAP)
                ).execution_options(autocommit=True)
            )

    # Default table: full refresh with the API's current day (24 rows).
    # History table: every run is appended, then deduplicated to one row per hour.
    save_dataframe_to_postgresql(
        engine,
        data=_fetch(),
        load_behavior=dag_infos.get("load_behavior"),
        default_table=table,
        history_table=history_table,
    )
    # Yesterday goes to history only, so its last hours end up with their final values.
    save_dataframe_to_postgresql(
        engine,
        data=_fetch(get_tpe_now_time(is_with_tz=True) - timedelta(days=1)),
        load_behavior="append",
        default_table=history_table,
    )
    drop_duplicated_after_saving(
        engine, psql_table=history_table, criterion="AND a.data_time = b.data_time"
    )
    update_lasttime_in_data_to_dataset_info(engine, dag_infos.get("dag_id"))


dag = CommonDag(proj_folder="proj_city_dashboard", dag_folder="solar_power_ratio_tpe")
dag.create_dag(etl_func=_solar_power_ratio_tpe)
