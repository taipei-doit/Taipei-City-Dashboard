from airflow import DAG
from operators.common_pipeline import CommonDag

PAGE_ID = "c1b4b0a5-bb5f-42c9-9f61-f4cc1ec22403"

# Source column (as returned by the data.taipei API) -> ready column.
RENAME = {
    "統計年度（年）": "year",
    "累計設置案場數（處）": "site_count",
    "年底累計裝置容量（kwp）": "capacity_kwp",
    "年度推估發電量（kwh）": "power_kwh",
    "年度推估減碳量（公噸co₂e）": "carbon_reduction_ton",
}

COL_MAP = {
    "data_time": "timestamp with time zone",
    "year": "integer",
    "site_count": "integer",
    "capacity_kwp": "double precision",
    "power_kwh": "double precision",
    "carbon_reduction_ton": "double precision",
}


def _transform(raw_data):
    """data.taipei dataframe -> ready dataframe. `year` is converted from ROC to AD."""
    import pandas as pd

    missing = set(RENAME) - set(raw_data.columns)
    if missing:
        raise ValueError(f"Source columns changed, missing: {sorted(missing)}")
    data = raw_data.rename(columns=RENAME)
    for col in RENAME.values():
        data[col] = pd.to_numeric(data[col])
    data["year"] = data["year"] + 1911
    data["data_time"] = pd.to_datetime(data["data_time"]).dt.tz_localize("Asia/Taipei")
    return data[list(COL_MAP)]


def _solar_power_yearly_stat_tpe(**kwargs):
    from sqlalchemy import create_engine
    from sqlalchemy.sql import text as sa_text
    from utils.extract_stage import get_current_rid_from_page_id, get_data_taipei_api
    from utils.generate_sql_to_create_DB_table import generate_sql_to_create_db_table
    from utils.load_stage import (
        save_dataframe_to_postgresql,
        update_lasttime_in_data_to_dataset_info,
    )

    dag_infos = kwargs.get("dag_infos")
    table = dag_infos.get("ready_data_default_table")

    rid = get_current_rid_from_page_id(PAGE_ID)
    ready_data = _transform(get_data_taipei_api(rid, output_format="dataframe"))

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
    update_lasttime_in_data_to_dataset_info(
        engine, dag_infos.get("dag_id"), ready_data["data_time"].max()
    )


dag = CommonDag(
    proj_folder="proj_city_dashboard", dag_folder="solar_power_yearly_stat_tpe"
)
dag.create_dag(etl_func=_solar_power_yearly_stat_tpe)
