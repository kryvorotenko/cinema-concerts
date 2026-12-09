"""Coordinate Spark report refresh, status and published results."""

import httpx

from . import config, reports_repository
from .problems import Problem

JOB = {
    "script": "report.py",
    "args": [
        "--facts", (reports_repository.DATA_DIR / "scans").as_posix(),
        "--dim", (reports_repository.DATA_DIR / "performances").as_posix(),
        "--out", (reports_repository.REPORTS_DIR / "{run}").as_posix(),
        "--partitions", "4", "--publish",
    ],
}


def runner_request(method: str, payload: dict | None = None) -> dict | list:
    try:
        response = httpx.request(
            method, f"{config.RUNNER_URL.rstrip('/')}/jobs", json=payload, timeout=5.0, trust_env=False
        )
    except httpx.RequestError as exc:
        raise Problem(503, "spark-runner-unavailable", "Spark runner unavailable") from exc
    if method == "POST" and response.status_code == 409:
        raise Problem(409, "report-running", "A report is already running")
    if response.status_code != (202 if method == "POST" else 200):
        raise Problem(502, "spark-runner-error", "Spark runner returned an unexpected status")
    try:
        return response.json()
    except ValueError as exc:
        raise Problem(502, "spark-runner-error", "Spark runner returned invalid JSON") from exc


def run_status(job: dict) -> dict:
    run = job.get("run")
    state = job.get("state")
    if not isinstance(run, str) or reports_repository.RUN_ID.fullmatch(run) is None or state not in ("running", "done", "failed"):
        raise Problem(502, "spark-runner-error", "Spark runner returned an invalid report status")
    return {"state": state, "run": run, "result": None}


def refresh_report() -> dict:
    job = runner_request("POST", JOB)
    if not isinstance(job, dict):
        raise Problem(502, "spark-runner-error", "Spark runner returned an invalid report status")
    return run_status(job)


def get_report() -> dict:
    payload = runner_request("GET")
    jobs = payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(jobs, list):
        raise Problem(502, "spark-runner-error", "Spark runner returned an invalid job list")
    for job in jobs:
        if isinstance(job, dict) and job.get("script") == JOB["script"] and job.get("args") == JOB["args"]:
            status = run_status(job)
            if status["state"] == "done":
                published = reports_repository.read_published_report()
                if published is None or published["run"] != status["run"]:
                    raise Problem(500, "report-not-published", "Completed report is not published")
                status["result"] = {"rows": published["rows"]}
            return status
    return {"state": "idle", "run": None, "result": None}


def get_published_report() -> dict:
    published = reports_repository.read_published_report()
    if published is None:
        raise Problem(404, "report-not-published", "No completed report has been published yet")
    return {"state": "done", "run": published["run"], "result": {"rows": published["rows"]}}


def get_reference() -> dict:
    return reports_repository.read_reference()
