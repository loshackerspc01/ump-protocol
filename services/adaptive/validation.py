"""Separately credentialed holdout evaluation using artifacts and Runtime timestamps."""

import asyncio
from contextlib import asynccontextmanager
from statistics import median
import logging

import psycopg
from psycopg.types.json import Jsonb

from services.common import api, secret
from services.contracts import ContractError, check
from ump.ai import ClientError, UMPClient
from . import model, store

LOG = logging.getLogger("ump.adaptive.validator")


def summarize(rows):
    durations = [row["duration_ms"] for row in rows if row["duration_ms"] is not None]
    return {"samples": len(rows), "successful": sum(row["status"] == "COMPLETED" for row in rows),
            "median_ms": median(durations) if durations else None, "duration_ms": durations,
            "retry_count": sum((task.get("attempt") or 1) > 1 for row in rows for task in (row["tasks"] or [])),
            "resources": {"cpu": None, "memory": None}, "cost": {"actual": None, "estimated": None}}


def evaluate(connection, experiment, client):
    spec = experiment["specification"]
    proposal = store.scoped(connection, "proposals", experiment["proposal_id"], experiment["owner"])
    rows = connection.execute("""
        SELECT r.*,t.status,t.duration_ms,t.tasks,t.finished_at FROM adaptive.runs r
        LEFT JOIN adaptive.telemetry t ON t.workflow_id=r.id WHERE r.experiment_id=%s ORDER BY r.position
    """, (experiment["id"],)).fetchall()
    groups = {name: [row for row in rows if row["kind"] == name] for name in ("baseline", "candidate")}
    baseline, candidate = map(summarize, groups.values())
    scope = all({row["dataset"] for row in group} == set(model.HOLDOUT[:spec["pairs"]]) for group in groups.values())
    structure = model.equivalent(proposal["baseline"], proposal["candidate"])
    contract_match = True
    for plan in [proposal["baseline"], proposal["candidate"]]:
        try:
            model.definition(client, experiment["id"], "holdout-a", plan)
        except ContractError:
            contract_match = False
    quality = True
    for row in rows:
        report = next((item["artifact"] for item in (row["tasks"] or []) if item["task_id"] == "report" and item["artifact"]), None)
        plan = proposal[row["kind"]]
        pins = {step["id"]: step["service"] for step in plan["tasks"]}
        attempts = row["tasks"] or []
        if ({item["task_id"]: item["service_id"] for item in attempts} != pins
            or any(item["service_version"] != model.CATALOGUE[item["service_id"]]["service_version"]
                   for item in attempts if item["service_id"] in model.CATALOGUE)):
            contract_match = False
        quality &= bool(row["status"] == "COMPLETED" and report and model.verified_report(client, report, row["dataset"]))
    base, cand = baseline["median_ms"], candidate["median_ms"]
    improvement = round(100 * (base - cand) / base, 2) if base and cand is not None else None
    enough = (scope and len(rows) == 2 * spec["pairs"] and experiment["state"] == "COMPLETED"
              and all(row["duration_ms"] is not None for row in rows))
    criteria = {"scope": scope, "structure": structure, "contracts": contract_match, "quality": quality,
                "no_extra_retries": candidate["retry_count"] <= baseline["retry_count"],
                "latency": improvement is not None and improvement >= max(10, spec["min_improvement_percent"]),
                "budget": len(rows) <= spec["max_workflows"] and all(row["finished_at"] and row["finished_at"] <= experiment["deadline"] for row in rows)}
    result = "INCONCLUSIVE" if not enough else "PASS" if all(criteria.values()) else "REJECTED"
    report = {"result": result, "experiment_id": str(experiment["id"]), "proposal_id": str(proposal["id"]),
              "dataset": spec["dataset"], "samples": len(rows), "criteria": criteria, "baseline": baseline,
              "candidate": candidate | {"improvement_percent_measured": improvement},
              "evidence": [str(row["id"]) for row in rows]}
    check("adaptive-report", report)
    return report


def tick(client):
    with store.db(store.VALIDATOR) as connection:
        connection.execute("SELECT pg_advisory_xact_lock(721078052)")
        experiment = connection.execute("""
            SELECT x.* FROM adaptive.experiments x LEFT JOIN adaptive.evaluations e ON x.id=e.experiment_id
            WHERE x.state IN ('COMPLETED','FAILED') AND e.experiment_id IS NULL ORDER BY x.created_at LIMIT 1
        """).fetchone()
        if not experiment:
            return
        report = evaluate(connection, experiment, client)
        connection.execute("INSERT INTO adaptive.evaluations(experiment_id,evidence_digest,report) VALUES (%s,%s,%s)",
                           (experiment["id"], model.fingerprint(report), Jsonb(report)))
        event = {"PASS": "validated", "REJECTED": "rejected", "INCONCLUSIVE": "inconclusive"}[report["result"]]
        store.audit(connection, experiment["owner"], f"optimization.{event}", experiment["id"])


@asynccontextmanager
async def lifetime(app):
    async def work():
        client = UMPClient(secret('adaptive-evidence/token'))
        while True:
            try:
                await asyncio.to_thread(tick, client)
            except (ClientError, psycopg.OperationalError):
                LOG.warning("Independent adaptive validator will retry")
            await asyncio.sleep(0.6)
    task = asyncio.create_task(work())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


app = api("UMP Optimization Validator", lifespan=lifetime)


@app.get("/healthz")
def health():
    with store.db(store.VALIDATOR) as connection:
        connection.execute("SELECT 1 FROM adaptive.evaluations LIMIT 1")
    return {"status": "ok"}
