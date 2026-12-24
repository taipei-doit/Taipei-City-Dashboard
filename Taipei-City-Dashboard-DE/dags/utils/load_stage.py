import time

import geopandas as gpd
from geoalchemy2 import Geometry
from sqlalchemy.sql import text as sa_text
from utils.get_time import get_tpe_now_time_str


def _truncate_if_exists(conn, table: str):
    """表存在才 TRUNCATE。

    表不存在是合法狀態(首次執行),後續 to_sql(if_exists='append') 會自動建表。
    這裡用存在性檢查而非 try/except:在交易內讓 TRUNCATE 拋錯會使整個交易
    進入 aborted 狀態,後續語句全部失敗,無法只吞掉這一個例外。
    """
    exists = conn.execute(
        sa_text("SELECT to_regclass(:t)"), {"t": f"public.{table}"}
    ).scalar()
    if exists:
        conn.execute(sa_text(f"TRUNCATE TABLE {table}"))


def is_data_time_loaded(engine, table: str, data_time) -> bool:
    """`table` 現有資料的最新 data_time 是否等於 `data_time`(表不存在或沒資料回傳 False)。

    給 `current+history` 的 ETL 判斷「這份來源快照是否已載入過」。data_time 取自來源檔
    更新時間的 ETL,來源停更時每次排程都會把同一份快照再 append 進歷史表。現表與歷史表
    在同一個交易寫入,現表已是這個 data_time 就代表歷史表也寫過了,呼叫端可改用 `replace`。
    查的是現表(一份快照的大小),不掃歷史表。
    """
    with engine.connect() as conn:
        exists = conn.execute(
            sa_text("SELECT to_regclass(:t)"), {"t": f"public.{table}"}
        ).scalar()
        if not exists:
            return False
        return bool(
            conn.execute(
                sa_text(
                    f"SELECT max(data_time) = CAST(:t AS timestamptz) FROM {table}"
                ),
                {"t": str(data_time)},
            ).scalar()
        )


def update_lasttime_in_data_to_dataset_info(
    engine, airflow_dag_id, lasttime_in_data=None
):
    '''
    Update lasttime_in_data to dataset_info.

    Args:
    airflow_dag_id : str.
    lasttime_in_data: str format 'yyyy-MM-dd HH:mm:ssTZH', for example '2024-02-15 16:40:54+08'.
        Default is None. If not provided, current time with timezone Asia/Taipei will be used.
        If the input is not a string, it will using str() attempt to convert it to a string.
        If TZH is not included in the string, it will be assumed to be UTC+0.
    engine : sqlalchemy.engine.base.Engine. Psql engine.

    Use case:
    # original
    airflow_dag_id = 'test_123'
    lasttime_in_data = df["Date"].max()
    sql = f"""
        UPDATE dataset_info
        SET lasttime_in_data = TO_TIMESTAMP('{lasttime_in_data}', 'yyyy-MM-ddThh24:mi:ssTZH')
        WHERE airflow_dag_id = '{airflow_dag_id}'
    """
    conn = engine.connect()
    conn.execute_sql(sa_text(sql))
    conn.close()
    # function
    update_lasttime_in_data_to_dataset_info(
        engine, airflow_dag_id='test_123', lasttime_in_data=df["Date"].max()
    )
    '''
    # check lasttime_in_data given
    if lasttime_in_data is None:
        lasttime_in_data = get_tpe_now_time_str(is_with_tz=True)
    else:
        # convert to string if not
        if not isinstance(lasttime_in_data, str):
            lasttime_in_data = str(lasttime_in_data)
            print(
                "lasttime_in_data is not a string, it has been converted to a string."
            )

    # main
    sql = f"""
        UPDATE dataset_info
        SET lasttime_in_data = TO_TIMESTAMP('{lasttime_in_data}', 'yyyy-MM-dd hh24:mi:ssTZH')
        WHERE airflow_dag_id = '{airflow_dag_id}'
    """
    conn = engine.connect()
    conn.execute(sa_text(sql).execution_options(autocommit=True))
    conn.close()

    # print
    print(f"Last time in data been updated to {lasttime_in_data}.")


def drop_duplicated_before_saving():
    pass


def drop_duplicated_after_saving(
    engine, psql_table: str, criterion: str, comparing_col: str = "ogc_fid"
):
    '''
    Drop duplicated after saving data to psql_table.

    Args:
    engine : sqlalchemy.engine.base.Engine.
    psql_table : str. Psql table name.
    criterion : str. The criterion for dropping duplicated.
        For example, 'AND a."FNumber" = b."FNumber"'. Can't contain ';'.
        Since the criterion will be used in a sql command, it should be a valid sql command and
        always start with 'AND'.
    comparing_col : str.  Default is 'ogc_fid'.
        The comparing_col is used for deciding which row to keep.
        If two rows have the same comparing_col, the row with the bigger comparing_col will be kept.

    Use case:
    # original
    psql_table_name = 'test_123'
    sql = f"""
        DELETE FROM {psql_table_name} a USING {psql_table_name} b
        WHERE a.ogc_fid < b.ogc_fid
            AND a."FNumber" = b."FNumber"
        """
    conn = engine.connect()
    conn.execute(sql)
    conn.close()
    # funciton
    criterion = 'AND a."FNumber" = b."FNumber"'
    drop_duplicated_after_saving(
        engine,
        psql_table='test_123',
        criterion='AND a."FNumber" = b."FNumber"',
        comparing_col='ogc_fid'
    )
    '''
    # criterion cant contain ';'
    if ";" in criterion:
        raise ValueError('`criterion` can not contain ";".')

    start_time = time.time()

    # main
    sql = f"""
        DELETE FROM {psql_table} a
        USING {psql_table} b
        WHERE a.{comparing_col} < b.{comparing_col}
            {criterion}
    """
    conn = engine.connect()
    conn.execute(sa_text(sql).execution_options(autocommit=True))
    conn.close()

    # print
    cost_time = time.time() - start_time
    print(f"Duplicated been dropped in {psql_table}, cost time: {cost_time:.2f}s.")


def save_dataframe_to_postgresql(
    engine, data, load_behavior: str, default_table: str, history_table: str = None
):
    """
    Save pd.DataFrame to psql.
    A high-level API for pd.DataFrame.to_psql with `index=False` and `schema='public'`.
    If the data is gpd.GeoDataFrame, use function `save_geodataframe_to_postgresql` instead.

    Args:
    engine : sqlalchemy.engine.base.Engine.
    data : pd.DataFrame. Data to be saved.
    load_behavior : str. Save mode, should be one of `append`, `replace`, `current+history`.
        `append`: Just append new data to the `default_table`.
        `replace`: Truncate the `default_table` and append new data.
        `current+history`: The current+history design is intended to preserve historical records
            while simultaneously maintaining the most recent data. This proces will truncate
            the `default_table` and append the new data into it, then append the new data
            to `history_table`.
    default_table : str. Default table name.
    history_table : str. History table name, only used when load_behavior is `current+history`.

    Use case:
    # original
    table_name = 'test_123'
    with engine.connect() as conn:
        sql = f'TRUNCATE TABLE {table_name}'
        conn.execute(sa_text(sql).execution_options(autocommit=True))
        mapping_table.to_sql(table_name, conn, if_exists='append', index=False, schema='public')
        conn.commit()
    # function
    save_dataframe_to_postgresql(
        engine, data=mapping_table, load_behavior='replace', current_table='test_123',
    )
    """
    # check data type
    if isinstance(data, gpd.GeoDataFrame):
        raise ValueError(
            "Data type is gpd.GeoDataFrame, use function `save_geodataframe_to_postgresql` instead."
        )

    is_column_include_geometry = data.columns.isin(["wkb_geometry", "geometry"])
    if any(is_column_include_geometry):
        raise ValueError(
            """
            Column name contains `wkb_geometry` or `geometry`, it should be a GeoDataFrame.
            Please use function `save_geodataframe_to_postgresql` instead.
        """
        )

    start_time = time.time()

    # 先確認有資料，才允許走會截斷目標表的寫入模式。
    # 空資料 + TRUNCATE = 直接清空目標表，且清空後沒有任何資料補回來。
    # (`append` 不截斷，寫 0 筆是無害的 no-op，不在此限。)
    if data.empty and load_behavior in ("replace", "current+history"):
        raise ValueError(
            f"Refuse to write empty data with load_behavior=`{load_behavior}`: "
            f"it would truncate `{default_table}` and leave it empty."
        )

    # main
    # TRUNCATE 與 INSERT 必須在同一個 transaction 內：engine.begin() 讓寫入失敗時
    # 連同 TRUNCATE 一起 rollback。否則 TRUNCATE 會立即 commit
    # (SQLAlchemy 1.4 legacy autocommit)，寫入一失敗就留下被清空的表。
    with engine.begin() as conn:
        if load_behavior == "append":
            data.to_sql(
                default_table, conn, if_exists="append", index=False, schema="public"
            )
        elif load_behavior == "replace":
            _truncate_if_exists(conn, default_table)
            data.to_sql(
                default_table, conn, if_exists="append", index=False, schema="public"
            )
        elif load_behavior == "current+history":
            if history_table is None:
                raise ValueError(
                    "history_table should be provided when load_behavior is `current+history`."
                )
            _truncate_if_exists(conn, default_table)
            data.to_sql(
                default_table, conn, if_exists="append", index=False, schema="public"
            )
            data.to_sql(
                history_table, conn, if_exists="append", index=False, schema="public"
            )
        else:
            raise ValueError(
                "load_behavior should be one of `append`, `replace`, `current+history`."
            )

    # print
    cost_time = time.time() - start_time
    print(f"Data been saved, cost time: {cost_time:.2f}s.")


def save_geodataframe_to_postgresql(
    engine,
    gdata,
    load_behavior: str,
    geometry_type: str,
    default_table: str,
    history_table: str = None,
    geometry_col: str = "wkb_geometry",
):
    """
    Save gpd.GeoDataFrame to psql.
    A high-level API for gpd.GeoDataFrame.to_psql with `index=False` and `schema='public'`.
    The geometry column should be in WKB format, and EPSG:4326 is used.
    If the data is pd.DataFrame, use function `save_dataframe_to_postgresql` instead.

    Args:
    engine : sqlalchemy.engine.base.Engine.
    gdata : gpd.GeoDataFrame. Data with geometry to be saved.
    load_behavior : str. Save mode, should be one of `append`, `replace`, `current+history`.
        `append`: Just append new data to the `default_table`.
        `replace`: Truncate the `default_table` and append new data.
        `current+history`: The current+history design is intended to preserve historical records
            while simultaneously maintaining the most recent data. This proces will truncate
            the `default_table` and append the new data into it, then append the new data
            to `history_table`.
    default_table : str. Default table name.
    history_table : str. History table name, only used when load_behavior is `current+history`.
    geometry_type : str. Geometry type, should be one of the following:
        ['Point', 'LineString', 'Polygon', 'MultiPoint', 'MultiLineString', 'MultiPolygon',
        'LineStringZ', 'MultiLineStringZ', 'PolygonZ', 'MultiPolygonZ', 'GeometryCollection'].
    geometry_col : str. The geometry column name. Default is 'wkb_geometry'.
        *The data in the column should be in WKB format.
        “Well-known binary” (WKB) is a scheme for writing a simple features geometry into a
        platform-independent array of bytes, usually for transport between systems or between
        programs. By using WKB, systems can avoid exposing their particular internal implementation
        of geometry storage, for greater overall interoperability.

    Use case:
    # original
    psql_table = 'test_123'
    history_table = 'test_123_history'
    with engine.begin() as conn:
        conn.execute(sa_text(f'TRUNCATE TABLE {psql_table}').execution_options(autocommit=True))
        df.to_sql(
            psql_table, conn, if_exists='append',
            index=False, schema='public',
            dtype={'wkb_geometry': Geometry('Polygon', srid= 4326)}
        )
        df.to_sql(
            history_table, conn, if_exists='append',
            index=False, schema='public',
            dtype={'wkb_geometry': Geometry('Polygon', srid= 4326)}
        )
    # function
    save_geodataframe_to_postgresql(
        engine, gdata=gdf, load_behavior='current+history',
        default_table='test_123', history_table='test_123_history',
        geometry_type='Polygon', geometry_col='wkb_geometry'
    )
    """
    # Data type should not been checked, because the process of geometry to wkb_geometry.
    # The process could generate invalid geometry, so data type cant be converted to GeoDataFrame.

    # check geometry type is valid
    white_list = [
        "Point",
        "LineString",
        "Polygon",
        "MultiPoint",
        "MultiLineString",
        "MultiPolygon",
        "LineStringZ",
        "MultiLineStringZ",
        "PolygonZ",
        "MultiPolygonZ",
        "GeometryCollection",
    ]
    if geometry_type not in white_list:
        raise ValueError(
            f"geometry_type should be one of {white_list}, but got {geometry_type}."
        )

    start_time = time.time()

    # 同 save_dataframe_to_postgresql：空資料不得走會截斷目標表的寫入模式。
    if gdata.empty and load_behavior in ("replace", "current+history"):
        raise ValueError(
            f"Refuse to write empty data with load_behavior=`{load_behavior}`: "
            f"it would truncate `{default_table}` and leave it empty."
        )

    # main
    # TRUNCATE 與 INSERT 必須在同一個 transaction 內，理由同 save_dataframe_to_postgresql。
    with engine.begin() as conn:
        if load_behavior == "append":
            gdata.to_sql(
                default_table,
                conn,
                if_exists="append",
                index=False,
                schema="public",
                dtype={geometry_col: Geometry(geometry_type, srid=4326)},
            )
        elif load_behavior == "replace":
            _truncate_if_exists(conn, default_table)
            gdata.to_sql(
                default_table,
                conn,
                if_exists="append",
                index=False,
                schema="public",
                dtype={geometry_col: Geometry(geometry_type, srid=4326)},
            )
        elif load_behavior == "current+history":
            if (history_table is None) or (history_table == ""):
                raise ValueError(
                    "history_table should be provided when load_behavior is `current+history`."
                )
            _truncate_if_exists(conn, default_table)
            gdata.to_sql(
                default_table,
                conn,
                if_exists="append",
                index=False,
                schema="public",
                dtype={geometry_col: Geometry(geometry_type, srid=4326)},
            )
            gdata.to_sql(
                history_table,
                conn,
                if_exists="append",
                index=False,
                schema="public",
                dtype={geometry_col: Geometry(geometry_type, srid=4326)},
            )
        else:
            raise ValueError(
                "load_behavior should be one of `append`, `replace`, `current+history`."
            )

    # print
    cost_time = time.time() - start_time
    print(f"GeoData been saved, cost time: {cost_time:.2f}s.")
