from airflow import DAG
from operators.common_pipeline import CommonDag


def D030104_1(**kwargs):
    import xml.etree.ElementTree as ET

    import pandas as pd
    from numpy import nan
    from sqlalchemy import create_engine
    from utils.extract_stage import download_file
    from utils.load_stage import (
        is_data_time_loaded,
        save_dataframe_to_postgresql,
        update_lasttime_in_data_to_dataset_info,
    )
    from utils.transform_time import convert_str_to_time_format

    # Config
    ready_data_db_uri = kwargs.get("ready_data_db_uri")
    dag_infos = kwargs.get("dag_infos")
    dag_id = dag_infos.get("dag_id")
    load_behavior = dag_infos.get("load_behavior")
    default_table = dag_infos.get("ready_data_default_table")
    history_table = dag_infos.get("ready_data_history_table")
    # 2026-12-24: 來源的 .json 自 2026-10-19 起不再更新,改讀同一來源持續更新的 .xml(欄位相同)
    URL = "https://tcgbusfs.blob.core.windows.net/blobtcmsv/TCMSV_allavailable.xml"
    file_name = f"{dag_id}.xml"

    # Extract
    local_file = download_file(file_name, URL, is_proxy=False)
    root = ET.parse(local_file).getroot()
    raw_data = pd.DataFrame(
        [{col.tag: col.text for col in park} for park in root.iter("PARK")]
    )
    update_time = root.findtext("UPDATETIME")

    # Transfrom
    """
    ALT_PAK1：依由近而遠之距離提供滿場替代停車場ID編號、
    ALT_PAK2：依由近而遠之距離提供滿場替代停車場ID編號、
    ALT_PAK3：依由近而遠之距離提供滿場替代停車場ID編號 
    scoketStatusList：充電座狀態集、
    spot_abrv：充電座編號、
    spot_status：充電座狀態'
    availablecar: 停車場（汽車）之剩餘車位數，數值等於-9，表示本停車場目前無法提供即時車位數資訊。
    availablemotor: 停車場（機車）之剩餘格位數，數值等於-9，表示本停車場目前無法提供即時格位數資訊。
    availablebus: 停車場（大客車）之剩餘車位數，數值等於-9，表示本停車場目前無法提供即時車位數資訊。
    """
    # colname
    data = raw_data.copy()
    data.columns = data.columns.str.lower()
    col_map = {
        "id": "station_id",
        "availablecar": "available_car",
        "availablemotor": "available_motor",
        "availablebus": "available_bus",
    }
    data = data.rename(columns=col_map)
    # cleansing
    # 2026-07-15: 來源資料不提供該欄位資訊，預設為 0
    data["charge_spot_count"] = 0
    data["standby_spot_count"] = 0
    # column type
    data["id"] = data["station_id"].astype(str)
    # XML 的值都是字串,先轉數值
    for col in ["available_car", "available_motor", "available_bus"]:
        data[col] = pd.to_numeric(data[col], errors="coerce")
    # missing value
    data.loc[data["available_car"] == -9, "available_car"] = nan
    data.loc[data["available_motor"] == -9, "available_motor"] = nan
    data.loc[data["available_bus"] == -9, "available_bus"] = nan
    # time
    data["data_time"] = update_time
    data["data_time"] = convert_str_to_time_format(data["data_time"])
    # select column
    ready_data = data[
        [
            "data_time",
            "station_id",
            "available_car",
            "available_motor",
            "available_bus",
            "charge_spot_count",
            "standby_spot_count",
        ]
    ]

    # Load
    engine = create_engine(ready_data_db_uri)
    lasttime_in_data = data["data_time"].max()
    # 來源 UPDATETIME 沒變代表這份快照已寫過歷史表,只更新現表;
    # 否則來源停更時每次排程都會把同一份資料再 append 進歷史表。
    if is_data_time_loaded(engine, default_table, lasttime_in_data):
        load_behavior = "replace"
    save_dataframe_to_postgresql(
        engine,
        data=ready_data,
        load_behavior=load_behavior,
        default_table=default_table,
        history_table=history_table,
    )
    update_lasttime_in_data_to_dataset_info(engine, dag_id, lasttime_in_data)


dag = CommonDag(proj_folder="proj_city_dashboard", dag_folder="D030104_1")
dag.create_dag(etl_func=D030104_1)
