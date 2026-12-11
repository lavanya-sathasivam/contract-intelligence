"""M4 API tests: execution, history, findings, evidence, and append-only reviews."""
from datetime import UTC, datetime, timedelta
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app import risk_service
from app.clause_segmentation import CLAUSE_SEGMENTATION_RULESET_VERSION
from app.db.base import Base
from app.db.session import get_db
from app.dependencies import get_storage
from app.main import app
from app.models import (
    ClauseAnalysisStatus,
    ClauseClassificationStatus,
    Contract,
    ContractClause,
    ContractClauseSourceSpan,
    ContractExtractionBlock,
    ContractRiskFinding,
    ContractRiskFindingEvidence,
    ContractStatus,
    ContractVersion,
    ContractVersionClauseAnalysis,
    ContractVersionExtraction,
    ContractVersionRiskAssessment,
    ExtractionBlockType,
    RiskAssessmentStatus,
)
from app.risk_engine import RISK_RULESET_VERSION, RISK_TAXONOMY_VERSION
from app.risk_service import GENERIC_FAILURE_DETAIL
from app.storage import LocalDocumentStorage

INDEMNITY_TEXT = (
    "Supplier shall defend and indemnify Customer from third-party claims."
)
COMBINED_TEXT = (
    "Neither party's aggregate liability under this Agreement will not exceed "
    "fees paid in the preceding twelve months. Customer shall pay each "
    "undisputed invoice within 30 days of receipt."
)


@pytest.fixture
def api(tmp_path):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_db():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_storage] = lambda: LocalDocumentStorage(
        tmp_path / "documents"
    )
    with TestClient(app) as client:
        yield client, factory
    app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)
    engine.dispose()


def seed_chain(
    factory,
    *,
    suffix: str | None = None,
    block_text: str = INDEMNITY_TEXT,
    clause_text: str | None = None,
    span_start: int = 0,
    page_number: int = 1,
) -> dict[str, object]:
    suffix = suffix or uuid.uuid4().hex
    clause_text = block_text if clause_text is None else clause_text
    now = datetime.now(UTC)
    with factory() as session:
        contract = Contract(
            title=f"Risk API {suffix}", status=ContractStatus.DRAFT
        )
        version = ContractVersion(
            contract=contract,
            version_number=1,
            original_filename="risk-api.pdf",
            storage_key=f"risk-api/{suffix}.pdf",
            content_type="application/pdf",
            file_size=100,
            sha256="b" * 64,
        )
        extraction = ContractVersionExtraction(
            extracted_at=now - timedelta(hours=1)
        )
        block = ContractExtractionBlock(
            block_index=0,
            block_type=ExtractionBlockType.PAGE,
            page_number=page_number,
            text=block_text,
        )
        extraction.blocks.append(block)
        version.extractions.append(extraction)
        version.current_extraction = extraction
        analysis = ContractVersionClauseAnalysis(
            version=version,
            source_extraction=extraction,
            ruleset_version=CLAUSE_SEGMENTATION_RULESET_VERSION,
            status=ClauseAnalysisStatus.COMPLETED,
            started_at=now - timedelta(hours=1),
            completed_at=now,
        )
        session.add(contract)
        session.flush()
        clause = ContractClause(
            analysis=analysis,
            source_order=0,
            hierarchy_level=0,
            clause_number="1",
            heading="Indemnity",
            text=clause_text,
            boundary_confidence=0.9,
            classification_status=ClauseClassificationStatus.UNCLASSIFIED,
        )
        clause.source_spans.append(
            ContractClauseSourceSpan(
                analysis_id=analysis.id,
                source_extraction_id=extraction.id,
                source_block=block,
                span_order=0,
                start_char=span_start,
                end_char=span_start + len(clause_text),
            )
        )
        session.add(clause)
        session.commit()
        return {
            "contract_id": contract.id,
            "version_id": version.id,
            "extraction_id": extraction.id,
            "block_id": block.id,
            "analysis_id": analysis.id,
            "clause_id": clause.id,
            "block_text": block_text,
        }


def add_completed_analysis(factory, ids: dict[str, object]) -> int:
    now = datetime.now(UTC) + timedelta(minutes=1)
    with factory() as session:
        version = session.get(ContractVersion, ids["version_id"])
        extraction = session.get(
            ContractVersionExtraction, ids["extraction_id"]
        )
        block = session.get(ContractExtractionBlock, ids["block_id"])
        analysis = ContractVersionClauseAnalysis(
            version=version,
            source_extraction=extraction,
            ruleset_version=CLAUSE_SEGMENTATION_RULESET_VERSION,
            status=ClauseAnalysisStatus.COMPLETED,
            started_at=now - timedelta(hours=1),
            completed_at=now,
        )
        session.add(analysis)
        session.flush()
        clause = ContractClause(
            analysis=analysis,
            source_order=0,
            hierarchy_level=0,
            clause_number="1",
            heading="Indemnity",
            text=INDEMNITY_TEXT,
            boundary_confidence=0.9,
            classification_status=ClauseClassificationStatus.UNCLASSIFIED,
        )
        clause.source_spans.append(
            ContractClauseSourceSpan(
                analysis_id=analysis.id,
                source_extraction_id=extraction.id,
                source_block=block,
                span_order=0,
                start_char=0,
                end_char=len(INDEMNITY_TEXT),
            )
        )
        session.add(clause)
        session.commit()
        return analysis.id


def assessment_url(contract_id: int, version_id: int) -> str:
    return (
        f"/api/contracts/{contract_id}/versions/{version_id}/risk-assessments"
    )


def run_assessment(client, ids, *, rerun: bool = False):
    response = client.post(
        assessment_url(ids["contract_id"], ids["version_id"]),
        params={"rerun": "true"} if rerun else None,
    )
    assert response.status_code == 200, response.text
    return response.json()


def finding_url(ids, assessment_id: int, finding_id: int, suffix: str = "") -> str:
    base = (
        f"{assessment_url(ids['contract_id'], ids['version_id'])}/"
        f"{assessment_id}/findings/{finding_id}"
    )
    return f"{base}/{suffix}" if suffix else base


def test_execution_is_idempotent_and_status_exposes_current_history(api):
    client, factory = api
    ids = seed_chain(factory)
    url = assessment_url(ids["contract_id"], ids["version_id"])

    created = run_assessment(client, ids)
    assessment_id = created["current_assessment_id"]
    assert assessment_id is not None
    assert created["latest_attempt_id"] == assessment_id
    assert created["latest_attempt_status"] == "completed"
    assert created["is_current"] is True
    assert created["current_analysis_id"] == ids["analysis_id"]
    assert len(created["assessment_history"]) == 1
    item = created["assessment_history"][0]
    assert item["status"] == "completed"
    assert item["finding_count"] == 1
    assert item["is_current"] is True
    assert item["taxonomy_version"] == RISK_TAXONOMY_VERSION
    assert item["ruleset_version"] == RISK_RULESET_VERSION

    detail = client.get(f"{url}/{assessment_id}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["id"] == assessment_id
    assert detail.json()["is_current"] is True
    assert detail.json()["finding_count"] == 1

    repeated = run_assessment(client, ids)
    assert repeated["current_assessment_id"] == assessment_id
    assert len(repeated["assessment_history"]) == 1

    status = client.get(url)
    assert status.status_code == 200
    assert status.json()["current_assessment_id"] == assessment_id
    with factory() as session:
        assert session.scalar(
            select(func.count()).select_from(ContractVersionRiskAssessment)
        ) == 1


def test_execution_requires_a_current_completed_clause_analysis(api):
    client, factory = api
    ids = seed_chain(factory)
    with factory() as session:
        analysis = session.get(
            ContractVersionClauseAnalysis, ids["analysis_id"]
        )
        analysis.status = ClauseAnalysisStatus.FAILED
        session.commit()

    response = client.post(
        assessment_url(ids["contract_id"], ids["version_id"])
    )
    assert response.status_code == 409
    assert "clause analysis" in response.json()["detail"]

    status = client.get(
        assessment_url(ids["contract_id"], ids["version_id"])
    ).json()
    assert status["current_analysis_id"] is None
    assert status["current_assessment_id"] is None
    assert status["assessment_history"] == []
    with factory() as session:
        assert session.scalar(
            select(func.count()).select_from(ContractVersionRiskAssessment)
        ) == 0


def test_contract_version_ownership_is_enforced_for_execution_and_reads(api):
    client, factory = api
    first = seed_chain(factory, suffix="first")
    second = seed_chain(factory, suffix="second")

    wrong_contract = client.post(
        assessment_url(second["contract_id"], first["version_id"])
    )
    assert wrong_contract.status_code == 404
    assert client.get(
        assessment_url(second["contract_id"], first["version_id"])
    ).status_code == 404

    first_status = run_assessment(client, first)
    second_status = run_assessment(client, second)
    first_assessment = first_status["current_assessment_id"]
    second_assessment = second_status["current_assessment_id"]

    hidden = client.get(
        f"{assessment_url(first['contract_id'], first['version_id'])}/"
        f"{second_assessment}"
    )
    assert hidden.status_code == 404

    first_finding = client.get(
        f"{assessment_url(first['contract_id'], first['version_id'])}/"
        f"{first_assessment}/findings"
    ).json()[0]
    second_finding = client.get(
        f"{assessment_url(second['contract_id'], second['version_id'])}/"
        f"{second_assessment}/findings"
    ).json()[0]

    cross_finding = client.get(
        finding_url(first, first_assessment, second_finding["id"])
    )
    assert cross_finding.status_code == 404

    cross_evidence = client.get(
        finding_url(
            first,
            first_assessment,
            first_finding["id"],
            f"evidence/{second_finding['evidence'][0]['id']}",
        )
    )
    assert cross_evidence.status_code == 404

    cross_review = client.post(
        finding_url(
            first,
            first_assessment,
            first_finding["id"],
            "reviews",
        ),
        json={"decision": "confirmed"},
    )
    assert cross_review.status_code == 201
    cross_assessment_review = client.post(
        f"{assessment_url(first['contract_id'], first['version_id'])}/"
        f"{second_assessment}/findings/{second_finding['id']}/reviews",
        json={"decision": "confirmed"},
    )
    assert cross_assessment_review.status_code == 404
    cross_finding_review = client.post(
        f"{assessment_url(first['contract_id'], first['version_id'])}/"
        f"{first_assessment}/findings/{second_finding['id']}/reviews",
        json={"decision": "confirmed"},
    )
    assert cross_finding_review.status_code == 404
    other_review = client.get(
        finding_url(
            second,
            second_assessment,
            first_finding["id"],
            "reviews",
        )
    )
    assert other_review.status_code == 404


def test_rerun_supersedes_previous_and_preserves_historical_reads(api):
    client, factory = api
    ids = seed_chain(factory)
    first = run_assessment(client, ids)
    first_id = first["current_assessment_id"]
    first_findings = client.get(
        f"{assessment_url(ids['contract_id'], ids['version_id'])}/"
        f"{first_id}/findings"
    ).json()
    assert len(first_findings) == 1

    second = run_assessment(client, ids, rerun=True)
    second_id = second["current_assessment_id"]
    assert second_id != first_id
    assert [item["id"] for item in second["assessment_history"]] == [
        second_id,
        first_id,
    ]
    by_id = {item["id"]: item for item in second["assessment_history"]}
    old = by_id[first_id]
    current = by_id[second_id]
    assert old["status"] == "superseded"
    assert old["is_current"] is False
    assert current["status"] == "completed"
    assert current["is_current"] is True

    historical = client.get(
        f"{assessment_url(ids['contract_id'], ids['version_id'])}/{first_id}"
    )
    assert historical.status_code == 200
    assert historical.json()["is_current"] is False
    old_findings = client.get(
        f"{assessment_url(ids['contract_id'], ids['version_id'])}/"
        f"{first_id}/findings"
    )
    assert old_findings.status_code == 200
    assert old_findings.json() == first_findings

    old_review = client.post(
        finding_url(ids, first_id, first_findings[0]["id"], "reviews"),
        json={"decision": "confirmed"},
    )
    assert old_review.status_code == 409
    assert old_review.json()["detail"] == (
        "Historical risk assessments are read-only."
    )
    assert client.get(
        finding_url(ids, first_id, first_findings[0]["id"], "reviews")
    ).status_code == 200

    current_findings = client.get(
        f"{assessment_url(ids['contract_id'], ids['version_id'])}/"
        f"{second_id}/findings"
    ).json()
    assert client.post(
        finding_url(ids, second_id, current_findings[0]["id"], "reviews"),
        json={"decision": "confirmed"},
    ).status_code == 201


def test_derived_currency_treats_older_analysis_assessment_as_historical(api):
    client, factory = api
    ids = seed_chain(factory)
    first = run_assessment(client, ids)
    first_id = first["current_assessment_id"]
    first_finding = client.get(
        f"{assessment_url(ids['contract_id'], ids['version_id'])}/"
        f"{first_id}/findings"
    ).json()[0]

    new_analysis_id = add_completed_analysis(factory, ids)
    status = client.get(
        assessment_url(ids["contract_id"], ids["version_id"])
    ).json()
    assert status["current_analysis_id"] == new_analysis_id
    assert status["current_assessment_id"] is None
    assert status["assessment_history"][0]["id"] == first_id
    assert status["assessment_history"][0]["status"] == "completed"
    assert status["assessment_history"][0]["is_current"] is False

    blocked = client.post(
        finding_url(ids, first_id, first_finding["id"], "reviews"),
        json={"decision": "confirmed"},
    )
    assert blocked.status_code == 409
    assert blocked.json()["detail"] == (
        "Historical risk assessments are read-only."
    )

    second = run_assessment(client, ids)
    assert second["current_analysis_id"] == new_analysis_id
    assert second["current_assessment_id"] != first_id
    assert [item["is_current"] for item in second["assessment_history"]] == [
        True,
        False,
    ]
    assert [item["status"] for item in second["assessment_history"]] == [
        "completed",
        "completed",
    ]


def test_processing_attempt_blocks_duplicate_execution(api):
    client, factory = api
    ids = seed_chain(factory)
    with factory() as session:
        session.add(
            ContractVersionRiskAssessment(
                contract_version_id=ids["version_id"],
                clause_analysis_id=ids["analysis_id"],
                source_extraction_id=ids["extraction_id"],
                taxonomy_version=RISK_TAXONOMY_VERSION,
                ruleset_version=RISK_RULESET_VERSION,
                status=RiskAssessmentStatus.PROCESSING,
                started_at=datetime.now(UTC),
            )
        )
        session.commit()

    response = client.post(
        assessment_url(ids["contract_id"], ids["version_id"])
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "Risk assessment is in progress."

    status = client.get(
        assessment_url(ids["contract_id"], ids["version_id"])
    ).json()
    assert status["current_assessment_id"] is None
    assert status["latest_attempt_status"] == "processing"
    assert len(status["assessment_history"]) == 1
    assert status["assessment_history"][0]["is_current"] is False
    with factory() as session:
        rows = session.scalars(
            select(ContractVersionRiskAssessment)
        ).all()
        assert len(rows) == 1
        assert rows[0].status is RiskAssessmentStatus.PROCESSING


def test_findings_and_evidence_keep_exact_unicode_offsets(api):
    client, factory = api
    prefix = "😀 Préface — "
    block_text = prefix + INDEMNITY_TEXT
    ids = seed_chain(
        factory,
        block_text=block_text,
        clause_text=INDEMNITY_TEXT,
        span_start=len(prefix),
        page_number=4,
    )
    status_body = run_assessment(client, ids)
    assessment_id = status_body["current_assessment_id"]

    findings = client.get(
        f"{assessment_url(ids['contract_id'], ids['version_id'])}/"
        f"{assessment_id}/findings"
    )
    assert findings.status_code == 200
    findings_body = findings.json()
    assert len(findings_body) == 1
    finding = findings_body[0]
    assert finding["rule_id"] == "RISK-INDEM-01"
    assert finding["category"] == "indemnification"
    assert finding["provisional_severity"] == "medium"
    assert finding["confidence"] in {"strong", "moderate"}
    assert finding["clause_id"] == ids["clause_id"]
    assert finding["clause_number"] == "1"
    assert finding["clause_heading"] == "Indemnity"
    assert finding["clause_text"] == INDEMNITY_TEXT
    assert finding["evidence"]

    for evidence in finding["evidence"]:
        start = evidence["start_char"]
        end = evidence["end_char"]
        assert 0 <= start < end <= len(block_text)
        assert evidence["excerpt"] == block_text[start:end]
        assert evidence["end_char"] - evidence["start_char"] == len(
            evidence["excerpt"]
        )
        assert evidence["page_number"] == 4
        assert evidence["source_block_id"] == ids["block_id"]
        assert evidence["source_block_index"] == 0
        assert evidence["effective_clause_id"] == ids["clause_id"]
        assert evidence["source_clause_id"] is None
        assert evidence["effective_clause_number"] == "1"
        assert evidence["effective_clause_heading"] == "Indemnity"
        assert evidence["assessment_id"] == assessment_id
        assert evidence["finding_id"] == finding["id"]
        assert evidence["clause_analysis_id"] == ids["analysis_id"]
        assert evidence["source_extraction_id"] == ids["extraction_id"]

    assert any("indemnify" in item["excerpt"] for item in finding["evidence"])
    assert len(block_text.encode("utf-8")) != len(block_text)

    single_finding = client.get(
        finding_url(ids, assessment_id, finding["id"])
    )
    assert single_finding.status_code == 200
    assert single_finding.json() == finding

    evidence_id = finding["evidence"][0]["id"]
    single_evidence = client.get(
        finding_url(ids, assessment_id, finding["id"], f"evidence/{evidence_id}")
    )
    assert single_evidence.status_code == 200
    assert single_evidence.json() == finding["evidence"][0]
    evidence_list = client.get(
        finding_url(ids, assessment_id, finding["id"], "evidence")
    )
    assert evidence_list.status_code == 200
    assert evidence_list.json() == finding["evidence"]


def test_evidence_must_belong_to_the_addressed_finding(api):
    client, factory = api
    ids = seed_chain(factory, block_text=COMBINED_TEXT)
    status_body = run_assessment(client, ids)
    assessment_id = status_body["current_assessment_id"]
    findings = client.get(
        f"{assessment_url(ids['contract_id'], ids['version_id'])}/"
        f"{assessment_id}/findings"
    ).json()
    assert {item["rule_id"] for item in findings} == {
        "RISK-LIAB-01",
        "RISK-PAY-01",
    }
    first, second = findings
    cross = client.get(
        finding_url(
            ids,
            assessment_id,
            second["id"],
            f"evidence/{first['evidence'][0]['id']}",
        )
    )
    assert cross.status_code == 404


def test_reviews_are_append_only_without_reviewer_identity(api):
    client, factory = api
    ids = seed_chain(factory)
    status_body = run_assessment(client, ids)
    assessment_id = status_body["current_assessment_id"]
    finding = client.get(
        f"{assessment_url(ids['contract_id'], ids['version_id'])}/"
        f"{assessment_id}/findings"
    ).json()[0]
    reviews_url = finding_url(ids, assessment_id, finding["id"], "reviews")

    empty = client.get(reviews_url)
    assert empty.status_code == 200
    assert empty.json()["latest_decision"] is None
    assert empty.json()["latest_annotation"] is None
    assert empty.json()["history"] == []

    first = client.post(
        reviews_url,
        json={
            "decision": "confirmed",
            "annotation": "Confirmed after reading the source clause.",
        },
    )
    assert first.status_code == 201, first.text
    body = first.json()
    assert body["latest_decision"] == "confirmed"
    assert body["latest_annotation"] == (
        "Confirmed after reading the source clause."
    )
    assert len(body["history"]) == 1
    event = body["history"][0]
    assert set(event) == {
        "id",
        "finding_id",
        "assessment_id",
        "decision",
        "annotation",
        "created_at",
    }
    assert event["finding_id"] == finding["id"]
    assert event["assessment_id"] == assessment_id

    second = client.post(reviews_url, json={"decision": "needs_more_context"})
    assert second.status_code == 201
    assert second.json()["latest_decision"] == "needs_more_context"
    assert second.json()["latest_annotation"] is None
    assert len(second.json()["history"]) == 2

    third = client.post(
        reviews_url,
        json={"decision": "dismissed", "annotation": "Duplicate concern."},
    )
    assert third.status_code == 201
    history = third.json()["history"]
    assert [item["decision"] for item in history] == [
        "confirmed",
        "needs_more_context",
        "dismissed",
    ]
    assert [item["id"] for item in history] == sorted(item["id"] for item in history)

    refreshed_finding = client.get(
        finding_url(ids, assessment_id, finding["id"])
    ).json()
    assert refreshed_finding["review_count"] == 3
    assert refreshed_finding["latest_review"]["decision"] == "dismissed"
    assert len(refreshed_finding["review_history"]) == 3

    invalid = client.post(reviews_url, json={"decision": "approved"})
    assert invalid.status_code == 422
    injected_identity = client.post(
        reviews_url,
        json={"decision": "confirmed", "reviewer": "invented@example.com"},
    )
    assert injected_identity.status_code == 422
    blank = client.post(
        reviews_url, json={"decision": "confirmed", "annotation": "   "}
    )
    assert blank.status_code == 422
    assert len(client.get(reviews_url).json()["history"]) == 3


def test_execution_failure_retains_failed_attempt_and_safe_error(api, monkeypatch):
    client, factory = api
    ids = seed_chain(factory)
    original = risk_service.evaluate_clause_analysis

    def fail(*_args, **_kwargs):
        raise RuntimeError("synthetic engine failure")

    monkeypatch.setattr(risk_service, "evaluate_clause_analysis", fail)
    failed = client.post(
        assessment_url(ids["contract_id"], ids["version_id"])
    )
    assert failed.status_code == 422
    assert failed.json()["detail"] == GENERIC_FAILURE_DETAIL

    status_body = client.get(
        assessment_url(ids["contract_id"], ids["version_id"])
    ).json()
    assert status_body["current_assessment_id"] is None
    assert status_body["latest_attempt_status"] == "failed"
    assert status_body["latest_attempt_failure_detail"] == GENERIC_FAILURE_DETAIL
    failed_id = status_body["latest_attempt_id"]
    assert status_body["assessment_history"][0]["status"] == "failed"
    assert status_body["assessment_history"][0]["finding_count"] == 0
    assert status_body["assessment_history"][0]["is_current"] is False

    failed_findings = client.get(
        f"{assessment_url(ids['contract_id'], ids['version_id'])}/"
        f"{failed_id}/findings"
    )
    assert failed_findings.status_code == 200
    assert failed_findings.json() == []
    with factory() as session:
        assert session.scalar(
            select(func.count())
            .select_from(ContractRiskFinding)
            .where(ContractRiskFinding.assessment_id == failed_id)
        ) == 0
        assert session.scalar(
            select(func.count())
            .select_from(ContractRiskFindingEvidence)
            .where(ContractRiskFindingEvidence.assessment_id == failed_id)
        ) == 0

    monkeypatch.setattr(
        risk_service, "evaluate_clause_analysis", original
    )
    recovered = run_assessment(client, ids)
    assert recovered["current_assessment_id"] is not None
    assert recovered["current_assessment_id"] != failed_id
    assert [item["status"] for item in recovered["assessment_history"]] == [
        "completed",
        "failed",
    ]
    assert recovered["assessment_history"][1]["failure_detail"] == (
        GENERIC_FAILURE_DETAIL
    )


def test_missing_risk_resources_return_not_found(api):
    client, factory = api
    ids = seed_chain(factory)
    base = assessment_url(ids["contract_id"], ids["version_id"])
    assert client.get(f"{base}/9999").status_code == 404
    assert client.get(f"{base}/9999/findings").status_code == 404
    assert client.get(f"{base}/9999/findings/9999").status_code == 404
    assert client.get(f"{base}/9999/findings/9999/reviews").status_code == 404
    assert client.post(
        f"{base}/9999/findings/9999/reviews", json={"decision": "confirmed"}
    ).status_code == 404


def test_responses_never_expose_an_aggregate_numerical_risk_score(api):
    client, factory = api
    ids = seed_chain(factory)
    status_body = run_assessment(client, ids)
    assessment_id = status_body["current_assessment_id"]
    findings = client.get(
        f"{assessment_url(ids['contract_id'], ids['version_id'])}/"
        f"{assessment_id}/findings"
    ).json()
    detail = client.get(
        f"{assessment_url(ids['contract_id'], ids['version_id'])}/"
        f"{assessment_id}"
    ).json()

    def keys(value):
        if isinstance(value, dict):
            for key, child in value.items():
                yield key
                yield from keys(child)
        elif isinstance(value, list):
            for child in value:
                yield from keys(child)

    for payload in (status_body, detail, findings):
        assert not any("score" in key.lower() for key in keys(payload))
