import glob
import json
import logging
import os
import re

from operators.common_pipeline import CommonDag

PAGE_ID_PATTERN = re.compile(
    r"data\.taipei/dataset/detail\?id=([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})"
)
VIEW_URL = "https://data.taipei/api/frontstage/tpeod/dataset.view?id={}"
# Airflow Variable {dag_id: last_modified already handled}. Needed because housekeeping purges old
# DagRuns, so "latest run" alone would forget that an update was already triggered.
SEEN_VARIABLE = "data_taipei_update_trigger_seen"


def _runs_within_an_hour(schedule):
    """True if the DAG's own schedule already fires every hour or more often."""
    from croniter import croniter

    try:
        it = croniter(schedule)
        fires = [it.get_next(float) for _ in range(49)]
    except Exception:  # None, timedelta-like or unparsable: not an hourly cron
        return False
    return min(b - a for a, b in zip(fires, fires[1:])) <= 3600


def _find_targets(dag_path):
    """Map every non-hourly DAG whose config source is a data.taipei page: {dag_id: [page_id]}."""
    targets = {}
    for path in sorted(glob.glob(os.path.join(dag_path, "*", "*", "job_config.json"))):
        try:
            with open(path, encoding="utf-8") as f:
                config = json.load(f)
            dag_infos = config["dag_infos"]
            source = str(config.get("data_infos", {}).get("source", ""))
        except Exception:
            logging.warning("Skip unreadable config: %s", path)
            continue
        page_ids = sorted(set(PAGE_ID_PATTERN.findall(source)))
        if not page_ids or _runs_within_an_hour(dag_infos.get("schedule_interval")):
            continue
        proj_folder = os.path.basename(os.path.dirname(os.path.dirname(path)))
        targets[f"{proj_folder}_{dag_infos['dag_id']}"] = page_ids
    return targets


def _fetch_last_modified(page_id, timeout=60, tries=3):
    """Newest `last_modified` among the files of a data.taipei page, as Asia/Taipei time."""
    import pendulum
    import requests

    for attempt in range(tries):
        try:
            res = requests.get(VIEW_URL.format(page_id), timeout=timeout)
            res.raise_for_status()
            resources = res.json()["payload"]["resources"]
            return max(
                pendulum.parse(r["last_modified"], tz="Asia/Taipei")
                for r in resources
                if r.get("last_modified")
            )
        except Exception:
            if attempt == tries - 1:
                raise


def _scan_and_trigger(**kwargs):
    from airflow.api.common.trigger_dag import trigger_dag
    from airflow.exceptions import DagRunAlreadyExists
    from airflow.models import DagModel, DagRun, Variable
    from airflow.utils.session import create_session
    from airflow.utils.state import DagRunState
    from settings.global_config import DAG_PATH
    from sqlalchemy import func

    targets = _find_targets(DAG_PATH)
    seen = Variable.get(SEEN_VARIABLE, default_var={}, deserialize_json=True)
    cache = {}
    triggered, failed = [], []
    for dag_id, page_ids in targets.items():
        with create_session() as session:
            is_paused = (
                session.query(DagModel.is_paused)
                .filter(DagModel.dag_id == dag_id, DagModel.is_active)
                .scalar()
            )
            last_start = (
                session.query(func.max(DagRun.start_date))
                .filter(DagRun.dag_id == dag_id)
                .scalar()
            )
            is_busy = (
                session.query(DagRun.id)
                .filter(
                    DagRun.dag_id == dag_id,
                    DagRun.state.in_([DagRunState.QUEUED, DagRunState.RUNNING]),
                )
                .first()
            )
        # Not deployed, paused, or a run is already on its way: nothing to do.
        if is_paused is None or is_paused or is_busy:
            continue

        try:
            for page_id in page_ids:
                if page_id not in cache:
                    cache[page_id] = _fetch_last_modified(page_id)
            last_modified = max(cache[p] for p in page_ids)
        except Exception as e:
            # A broken page (e.g. dataset removed) must not block the other DAGs.
            logging.warning("%s: cannot read last_modified of %s: %r", dag_id, page_ids, e)
            failed.append(dag_id)
            continue

        if seen.get(dag_id) == last_modified.isoformat():
            continue
        if last_start is None or last_modified > last_start:
            try:
                # run_id is derived from last_modified: a crash before `seen` is saved cannot
                # trigger the same update twice.
                trigger_dag(dag_id, run_id=f"data_taipei_update__{last_modified.isoformat()}")
                triggered.append(dag_id)
                logging.info(
                    "Triggered %s: source %s > last run %s", dag_id, last_modified, last_start
                )
            except DagRunAlreadyExists:
                pass
        seen[dag_id] = last_modified.isoformat()

    Variable.set(SEEN_VARIABLE, seen, serialize_json=True)
    logging.info(
        "Scanned %d DAGs / %d pages, triggered %d: %s, unreadable %d: %s",
        len(targets), len(cache), len(triggered), triggered, len(failed), failed,
    )


dag = CommonDag(proj_folder="common_dags", dag_folder="data_taipei_update_trigger")
dag.create_dag(etl_func=_scan_and_trigger)
