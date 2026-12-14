from airflow import DAG
from operators.common_pipeline import CommonDag

URL = "https://tpcems.tier.org.tw/api/tpcems/open/home/tender-solar-power-ratio-daily"

COL_MAP = {
    "data_time": "timestamp with time zone",
    "total_capacity_kwp": "double precision",
    "ratio": "double precision",
    "valid_interval_count": "integer",
}


def _transform(records, now):
    """API records -> ready dataframe. Hours that have not happened yet are dropped."""
    import pandas as pd

    data = pd.DataFrame(records)
    data["data_time"] = (
        pd.to_datetime(data["date"]) + pd.to_timedelta(data["hour"], unit="h")
    ).dt.tz_localize("Asia/Taipei")
    data = data[data["data_time"] <= now].rename(
        columns={
            "totalCapacityKwp": "total_capacity_kwp",
            "validIntervalCount": "valid_interval_count",
        }
    )
    return data[list(COL_MAP)]


def _solar_power_ratio_tpe(**kwargs):
    from datetime import timedelta

    import requests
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
    now = get_tpe_now_time(is_with_tz=True)

    # Yesterday is re-fetched so late half-hour intervals overwrite earlier partial values.
    records = []
    for day in (now - timedelta(days=1), now):
        res = requests.get(URL, params={"date": day.strftime("%Y-%m-%d")}, timeout=60)
        res.raise_for_status()
        records += res.json()
    if not records:
        raise ValueError("TPCEMS solar power API returned no records")
    ready_data = _transform(records, now)

    engine = create_engine(kwargs.get("ready_data_db_uri"))
    with engine.connect() as conn:
        conn.execute(
            sa_text(generate_sql_to_create_db_table(table, COL_MAP)).execution_options(
                autocommit=True
            )
        )
    save_dataframe_to_postgresql(
        engine,
        data=ready_data,
        load_behavior=dag_infos.get("load_behavior"),
        default_table=table,
    )
    drop_duplicated_after_saving(
        engine, psql_table=table, criterion="AND a.data_time = b.data_time"
    )
    update_lasttime_in_data_to_dataset_info(
        engine, dag_infos.get("dag_id"), ready_data["data_time"].max()
    )


dag = CommonDag(proj_folder="proj_city_dashboard", dag_folder="solar_power_ratio_tpe")
dag.create_dag(etl_func=_solar_power_ratio_tpe)
