import time
import uuid
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexus3d.diagnosis.report import Cause, Finding, Report, validate_report
from nexus3d.domain import Confidence, FindingKind, Verdict
from nexus3d.domain.clock import FixedClock

# fault -> (symptom the user asks about, expected cause from the scenario's ground truth)
SCENARIOS = {
    "database-outage": ("site-cloud", "postgres"),
    "certificate-expired": ("site-shop", "cert-shop"),
    "proxy-misrouting": ("site-shop", "traefik"),
    "mesh-partition": ("shop-api", "wg-mesh"),
    "disk-full": ("nextcloud", "homeserver"),
    "cache-outage": ("shop-api", "redis"),
    "worker-crashloop": ("shop-worker", "shop-worker"),
}


def _resources(client: TestClient) -> dict[str, dict[str, Any]]:
    items = client.get("/api/v1/resources", params={"limit": 500}).json()["items"]
    return {r["external_id"]: r for r in items}


def _run(client: TestClient, kind: str, target_id: str) -> dict[str, Any]:
    response = client.post("/api/v1/diagnoses", json={"target_kind": kind, "target_id": target_id})
    assert response.status_code == 202, response.text
    run_id = response.json()["id"]
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        run: dict[str, Any] = client.get(f"/api/v1/diagnoses/{run_id}").json()
        if run["state"] not in ("queued", "running"):
            return run
        time.sleep(0.05)
    raise AssertionError("diagnosis did not finish")


def _fault(client: TestClient, clock: FixedClock, name: str) -> None:
    clock.set(clock.now() + timedelta(seconds=5))
    assert client.put(f"/api/v1/simulation/faults/{name}").status_code == 200


@pytest.mark.parametrize("fault", sorted(SCENARIOS))
def test_baseline_finds_the_actual_cause(client: TestClient, clock: FixedClock, fault: str) -> None:
    symptom, expected = SCENARIOS[fault]
    _fault(client, clock, fault)
    resources = _resources(client)

    run = _run(client, "resource", resources[symptom]["id"])

    assert run["state"] == "succeeded", run.get("failure")
    report = run["report"]
    assert report["verdict"] in ("identified", "probable")
    assert report["causes"][0]["resource_id"] == resources[expected]["id"], report["summary"]
    assert run["simulated"] is True
    assert any("simulation" in u for u in report["uncertainties"])


def test_every_fact_cites_evidence_of_the_same_run(client: TestClient, clock: FixedClock) -> None:
    _fault(client, clock, "database-outage")
    resources = _resources(client)

    run = _run(client, "resource", resources["site-cloud"]["id"])

    evidence = {e["id"] for e in run["evidence"]}
    report = run["report"]
    facts = [f for f in report["findings"] if f["kind"] == "fact"]
    assert facts
    assert all(f["evidence_ids"] and set(f["evidence_ids"]) <= evidence for f in facts)
    assert all(set(c["evidence_ids"]) <= evidence for c in report["causes"])
    assert report["validation_notes"] == []
    # The database's own log line is quoted as evidence.
    assert any("PANIC" in f["statement"] for f in facts)


def test_healthy_resource_gives_an_honest_inconclusive(client: TestClient) -> None:
    run = _run(client, "resource", _resources(client)["status-page"]["id"])

    report = run["report"]
    assert report["verdict"] == "inconclusive"
    assert report["confidence"] == "low"
    assert report["summary"].startswith("No failure found")
    assert report["causes"] == []


def test_healthy_resource_with_a_failing_dependency_names_no_cause(
    client: TestClient, clock: FixedClock
) -> None:
    _fault(client, clock, "disk-full")
    shop_api = _resources(client)["shop-api"]
    assert shop_api["status"] == "healthy"

    report = _run(client, "resource", shop_api["id"])["report"]

    assert report["verdict"] == "inconclusive"
    assert report["causes"] == []
    assert "homeserver" in report["summary"]
    assert any("homeserver" in f["statement"] for f in report["findings"])


def test_incident_can_be_investigated(client: TestClient, clock: FixedClock) -> None:
    _fault(client, clock, "database-outage")
    incident = next(
        i
        for i in client.get("/api/v1/incidents", params={"state": "open"}).json()
        if i["title"].startswith("postgres")
    )

    run = _run(client, "incident", incident["id"])

    assert run["report"]["causes"][0]["resource_name"] == "postgres"
    assert run["target_name"] == incident["title"]


def test_every_tool_call_is_audited_with_the_run(client: TestClient, clock: FixedClock) -> None:
    _fault(client, clock, "proxy-misrouting")
    run = _run(client, "resource", _resources(client)["site-shop"]["id"])

    audit = client.get("/api/v1/audit", params={"run_id": run["id"], "limit": 500}).json()["items"]

    tool_entries = [a for a in audit if a["action"] == "tool_call"]
    assert len(tool_entries) == len(run["calls"]) == run["tool_calls"]
    actions = {a["action"] for a in audit}
    assert {"diagnosis_started", "diagnosis_finished"} <= actions


def test_run_respects_the_configured_budget(database_url: str, clock: FixedClock) -> None:
    from nexus3d.main import create_app
    from tests.support import make_settings, sign_in

    settings = make_settings(database_url, diagnosis_max_tool_calls=2)
    with TestClient(create_app(settings, clock)) as client:
        sign_in(client)
        _fault(client, clock, "database-outage")
        run = _run(client, "resource", _resources(client)["site-cloud"]["id"])

    assert run["state"] == "succeeded"  # partial evidence still yields a report
    assert len([c for c in run["calls"] if c["outcome"] != "denied"]) == 2
    assert any("budget" in u for u in run["report"]["uncertainties"])


def test_unknown_target_is_404(client: TestClient) -> None:
    body = {"target_kind": "resource", "target_id": str(uuid.uuid4())}

    assert client.post("/api/v1/diagnoses", json=body).status_code == 404


def test_too_many_active_runs_are_refused(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("nexus3d.diagnosis.service.MAX_ACTIVE_RUNS", 0)
    body = {"target_kind": "resource", "target_id": _resources(client)["postgres"]["id"]}

    response = client.post("/api/v1/diagnoses", json=body)

    assert response.status_code == 429
    assert response.headers["content-type"] == "application/problem+json"
    assert client.get("/api/v1/diagnoses").json() == []


def test_finished_runs_release_their_slot(client: TestClient) -> None:
    postgres = _resources(client)["postgres"]["id"]
    for _ in range(12):
        assert _run(client, "resource", postgres)["state"] == "succeeded"


def test_interrupted_runs_are_marked_failed_on_start(database_url: str, clock: FixedClock) -> None:
    from nexus3d.db import create_db_engine, create_session_factory, run_migrations, transaction
    from nexus3d.diagnosis.models import DiagnosisRunRow
    from nexus3d.domain import RunState, TargetKind
    from nexus3d.main import create_app
    from tests.support import make_settings, sign_in

    engine = create_db_engine(database_url)
    run_migrations(engine)
    with transaction(create_session_factory(engine)) as session:
        session.add(
            DiagnosisRunRow(
                target_kind=TargetKind.RESOURCE,
                target_id=uuid.uuid4(),
                target_name="x",
                state=RunState.RUNNING,
                requested_by="admin",
                created_at=clock.now(),
            )
        )
    engine.dispose()

    with TestClient(create_app(make_settings(database_url), clock)) as client:
        sign_in(client)
        [run] = client.get("/api/v1/diagnoses").json()

    assert run["state"] == "failed"
    assert run["failure"] == "interrupted"


# --- Citation check (applies to any report, e.g. a model-written one in M5) ---


def _report(**overrides: Any) -> Report:
    base: dict[str, Any] = {
        "verdict": Verdict.IDENTIFIED,
        "confidence": Confidence.HIGH,
        "summary": "x",
        "affected_resource_ids": [],
        "causes": [],
        "findings": [],
        "checks": [],
        "uncertainties": [],
        "next_steps": [],
        "missing_data": [],
    }
    return Report.model_validate(base | overrides)


DB = uuid.uuid4()
OTHER = uuid.uuid4()


def _cause(evidence: list[uuid.UUID], rank: int = 1, resource: uuid.UUID = DB) -> Cause:
    return Cause(
        resource_id=resource,
        resource_name=f"cause-{rank}",
        rank=rank,
        explanation="x",
        evidence_ids=evidence,
    )


def test_uncited_facts_become_hypotheses() -> None:
    known = uuid.uuid4()
    report = _report(
        findings=[
            Finding(kind=FindingKind.FACT, statement="cited", evidence_ids=[known]),
            Finding(kind=FindingKind.FACT, statement="invented", evidence_ids=[uuid.uuid4()]),
        ],
        causes=[_cause([known])],
    )

    checked = validate_report(report, {known: DB})

    assert [f.kind for f in checked.findings] == [FindingKind.FACT, FindingKind.HYPOTHESIS]
    assert checked.findings[1].evidence_ids == []
    assert checked.verdict is Verdict.IDENTIFIED
    assert len(checked.validation_notes) == 2


def test_a_cause_without_valid_evidence_is_removed() -> None:
    checked = validate_report(_report(causes=[_cause([uuid.uuid4()])]), {})

    assert checked.causes == []
    assert checked.verdict is Verdict.INCONCLUSIVE


def test_a_cause_must_cite_evidence_about_itself() -> None:
    # Evidence about another resource cannot make something a cause.
    about_other = uuid.uuid4()

    checked = validate_report(_report(causes=[_cause([about_other])]), {about_other: OTHER})

    assert checked.causes == []
    assert any("no evidence about it" in n for n in checked.validation_notes)


def test_a_verdict_without_causes_is_inconclusive() -> None:
    checked = validate_report(_report(verdict=Verdict.PROBABLE), {})

    assert checked.verdict is Verdict.INCONCLUSIVE


def test_causes_are_ranked_again_after_removals() -> None:
    known = uuid.uuid4()
    report = _report(causes=[_cause([], rank=1, resource=OTHER), _cause([known], rank=2)])

    checked = validate_report(report, {known: DB})

    assert [(c.resource_id, c.rank) for c in checked.causes] == [(DB, 1)]


def test_checks_cannot_reference_unknown_evidence() -> None:
    from nexus3d.diagnosis.report import Check
    from nexus3d.domain import ToolOutcome

    check = Check(
        tool="read_logs",
        resource_id=None,
        resource_name=None,
        outcome=ToolOutcome.SUCCESS,
        error=None,
        evidence_id=uuid.uuid4(),
    )

    checked = validate_report(_report(checks=[check]), {})

    assert checked.checks[0].evidence_id is None
    assert checked.validation_notes
