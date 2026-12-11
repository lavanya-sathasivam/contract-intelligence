from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.clause_segmentation import CLAUSE_SEGMENTATION_RULESET_VERSION
from app.db.base import Base
from app.models import (
    ClauseAnalysisStatus,
    ClauseClassificationStatus,
    Contract,
    ContractClause,
    ContractClauseSourceSpan,
    ContractExtractionBlock,
    ContractRiskFinding,
    ContractRiskFindingEvidence,
    ContractRiskReviewEvent,
    ContractStatus,
    ContractVersion,
    ContractVersionClauseAnalysis,
    ContractVersionExtraction,
    ContractVersionRiskAssessment,
    ExtractionBlockType,
    RiskAssessmentStatus,
    RiskReviewDecision,
)
from app.risk_service import (
    RiskAssessmentExecutionError,
    RiskAssessmentInProgressError,
    RiskAssessmentNotEligibleError,
    create_risk_assessment,
)
from app import risk_service


def create_session() -> Session:
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    return Session(engine)


def _chain(session, *, suffix="x", analysis_status=ClauseAnalysisStatus.COMPLETED,
           clause_text="Supplier shall defend and indemnify Customer from third-party claims alleging infringement.",
           page_number=3):
    now = datetime.now(UTC)
    contract = Contract(title=f"Risk Agreement {suffix}", status=ContractStatus.DRAFT)
    version = ContractVersion(
        version_number=1, original_filename="agreement.pdf",
        storage_key=f"risk/{suffix}/1.pdf", content_type="application/pdf",
        file_size=100, sha256="a" * 64,
    )
    contract.versions.append(version)
    extraction = ContractVersionExtraction(extracted_at=now - timedelta(hours=1))
    version.extractions.append(extraction)
    version.current_extraction = extraction
    block = ContractExtractionBlock(
        block_index=0, block_type=ExtractionBlockType.PAGE,
        page_number=page_number, text=clause_text,
    )
    extraction.blocks.append(block)
    analysis = ContractVersionClauseAnalysis(
        version=version, source_extraction=extraction,
        ruleset_version=CLAUSE_SEGMENTATION_RULESET_VERSION,
        status=analysis_status, started_at=now - timedelta(hours=1),
        completed_at=now if analysis_status is ClauseAnalysisStatus.COMPLETED else None,
    )
    session.add(contract)
    session.flush()
    clause = ContractClause(
        analysis=analysis, source_order=0, hierarchy_level=0, text=clause_text,
        boundary_confidence=0.9, classification_status=ClauseClassificationStatus.UNCLASSIFIED,
    )
    clause.source_spans.append(
        ContractClauseSourceSpan(
            analysis_id=analysis.id, source_extraction_id=extraction.id,
            source_block=block, span_order=0, start_char=0, end_char=len(clause_text),
        )
    )
    session.add(clause)
    session.commit()
    session.refresh(analysis)
    return contract, version, extraction, block, analysis, clause


def _assessment(session, version, extraction, analysis, status=RiskAssessmentStatus.COMPLETED):
    row = ContractVersionRiskAssessment(
        contract_version_id=version.id, clause_analysis_id=analysis.id,
        source_extraction_id=extraction.id, taxonomy_version="risk-taxonomy/1.0",
        ruleset_version="risk-rules/1.0", status=status,
        started_at=datetime.now(UTC),
    )
    session.add(row)
    session.flush()
    return row


def _finding(session, assessment, analysis, clause, **overrides):
    common = dict(
        assessment_id=assessment.id, clause_analysis_id=analysis.id, clause_id=clause.id,
        rule_id="RISK-INDEM-01", rule_version="1.0", category="indemnification",
        explanation="test explanation", matched_conditions=["indemnity_duty"],
        provisional_severity="medium", confidence="strong", uncertainty_codes=[],
        fingerprint="f" * 64,
    )
    common.update(overrides)
    row = ContractRiskFinding(**common)
    session.add(row)
    session.flush()
    return row


def _evidence(session, finding, assessment, analysis, extraction, block, clause, **overrides):
    common = dict(
        finding_id=finding.id, assessment_id=assessment.id,
        clause_analysis_id=analysis.id, source_clause_id=None,
        source_extraction_id=extraction.id, source_block_id=block.id,
        evidence_order=0, start_char=0, end_char=10, excerpt=block.text[:10],
        condition_code="indemnity_duty",
    )
    common.update(overrides)
    row = ContractRiskFindingEvidence(**common)
    session.add(row)
    session.flush()
    return row


def _assert_rejected(session, fn):
    try:
        fn()
        session.commit()
    except IntegrityError:
        session.rollback()
    else:
        raise AssertionError("Expected IntegrityError.")


# ------------------------------------------------------------------ models
def test_valid_persistence_all_four_entities_and_page_derivation():
    with create_session() as session:
        _, version, extraction, block, analysis, clause = _chain(session)
        assessment = _assessment(session, version, extraction, analysis)
        finding = _finding(session, assessment, analysis, clause)
        evidence = _evidence(session, finding, assessment, analysis, extraction, block, clause)
        event_row = ContractRiskReviewEvent(
            finding_id=finding.id, assessment_id=assessment.id,
            decision=RiskReviewDecision.CONFIRMED, annotation="looks right",
        )
        session.add(event_row)
        session.commit()
        session.refresh(assessment)
        assert [f.id for f in assessment.findings] == [finding.id]
        assert finding.evidence[0].id == evidence.id
        assert finding.evidence[0].page_number == 3
        assert finding.review_events[0].decision is RiskReviewDecision.CONFIRMED
        assert evidence.source_clause_id is None


def test_docx_block_page_is_none_derived():
    with create_session() as session:
        _, version, extraction, block, analysis, clause = _chain(session, suffix="docx", page_number=None)
        assessment = _assessment(session, version, extraction, analysis)
        finding = _finding(session, assessment, analysis, clause)
        evidence = _evidence(session, finding, assessment, analysis, extraction, block, clause)
        session.commit()
        assert evidence.page_number is None


def test_no_superseded_by_column():
    assert not hasattr(ContractVersionRiskAssessment, "superseded_by_id")
    assert "superseded_by_id" not in ContractVersionRiskAssessment.__table__.columns


def test_weak_confidence_cannot_be_persisted():
    with create_session() as session:
        _, version, extraction, block, analysis, clause = _chain(session)
        assessment = _assessment(session, version, extraction, analysis)
        _assert_rejected(session, lambda: _finding(
            session, assessment, analysis, clause, confidence="weak"))


def test_duplicate_fingerprint_within_assessment_rejected():
    with create_session() as session:
        _, version, extraction, block, analysis, clause = _chain(session)
        assessment = _assessment(session, version, extraction, analysis)
        _finding(session, assessment, analysis, clause)
        session.commit()
        _assert_rejected(session, lambda: _finding(session, assessment, analysis, clause))


def test_invalid_evidence_offsets_rejected():
    with create_session() as session:
        _, version, extraction, block, analysis, clause = _chain(session)
        assessment = _assessment(session, version, extraction, analysis)
        finding = _finding(session, assessment, analysis, clause)
        session.commit()
        _assert_rejected(session, lambda: _evidence(
            session, finding, assessment, analysis, extraction, block, clause,
            start_char=5, end_char=5))


# ------------------------------------------------------------------ FK ownership
def test_assessment_rejects_cross_version_analysis():
    with create_session() as session:
        _, version_a, extraction_a, _, analysis_a, _ = _chain(session, suffix="a")
        _, version_b, extraction_b, _, analysis_b, _ = _chain(session, suffix="b")
        _assert_rejected(session, lambda: _assessment(session, version_b, extraction_b, analysis_a))


def test_assessment_rejects_extraction_mismatched_to_analysis():
    with create_session() as session:
        _, version, extraction, _, analysis, _ = _chain(session)
        other_extraction = ContractVersionExtraction(
            contract_version_id=version.id, extracted_at=datetime.now(UTC))
        session.add(other_extraction)
        session.commit()
        _assert_rejected(session, lambda: _assessment(session, version, other_extraction, analysis))


def test_finding_rejects_clause_from_other_analysis():
    with create_session() as session:
        _, version, extraction, block, analysis, clause = _chain(session, suffix="a")
        _, _, _, _, analysis_b, clause_b = _chain(session, suffix="b")
        assessment = _assessment(session, version, extraction, analysis)
        session.commit()
        _assert_rejected(session, lambda: _finding(
            session, assessment, analysis, clause_b))


def test_evidence_rejects_block_from_other_extraction():
    with create_session() as session:
        _, version, extraction, block, analysis, clause = _chain(session, suffix="a")
        _, _, extraction_b, block_b, _, _ = _chain(session, suffix="b")
        assessment = _assessment(session, version, extraction, analysis)
        finding = _finding(session, assessment, analysis, clause)
        session.commit()
        _assert_rejected(session, lambda: _evidence(
            session, finding, assessment, analysis, extraction, block_b, clause))


def test_evidence_rejects_assessment_extraction_mismatch():
    with create_session() as session:
        _, version, extraction, block, analysis, clause = _chain(session, suffix="a")
        _, _, extraction_b, block_b, _, _ = _chain(session, suffix="b")
        assessment = _assessment(session, version, extraction, analysis)
        finding = _finding(session, assessment, analysis, clause)
        session.commit()
        # Block belongs to extraction_b but assessment pins extraction_a.
        _assert_rejected(session, lambda: _evidence(
            session, finding, assessment, analysis, extraction_b, block_b, clause))


def test_evidence_cross_clause_same_analysis_ok_other_analysis_rejected():
    with create_session() as session:
        _, version, extraction, block, analysis, clause = _chain(session, suffix="a")
        _, _, _, _, analysis_b, clause_b = _chain(session, suffix="b")
        second = ContractClause(
            analysis=analysis, source_order=1, hierarchy_level=0, text=block.text,
            boundary_confidence=0.9,
            classification_status=ClauseClassificationStatus.UNCLASSIFIED,
        )
        session.add(second)
        session.commit()
        assessment = _assessment(session, version, extraction, analysis)
        finding = _finding(session, assessment, analysis, clause)
        session.commit()
        ok = _evidence(session, finding, assessment, analysis, extraction, block, clause,
                       source_clause_id=second.id)
        session.commit()
        assert ok.source_clause_id == second.id
        _assert_rejected(session, lambda: _evidence(
            session, finding, assessment, analysis, extraction, block, clause,
            source_clause_id=clause_b.id, evidence_order=1))
        _assert_rejected(session, lambda: _evidence(
            session, finding, assessment, analysis, extraction, block, clause,
            source_clause_id=clause_b.id, clause_analysis_id=analysis_b.id, evidence_order=2))


def test_review_event_rejects_finding_of_other_assessment():
    with create_session() as session:
        _, version, extraction, block, analysis, clause = _chain(session)
        assessment = _assessment(session, version, extraction, analysis)
        other = _assessment(session, version, extraction, analysis)
        finding = _finding(session, assessment, analysis, clause)
        session.commit()

        def bad():
            session.add(ContractRiskReviewEvent(
                finding_id=finding.id, assessment_id=other.id,
                decision=RiskReviewDecision.DISMISSED))
            session.flush()
        _assert_rejected(session, bad)


# ------------------------------------------------------------------ service lifecycle
def test_service_refuses_without_completed_analysis_and_creates_no_row():
    with create_session() as session:
        contract, version, *_ = _chain(session, analysis_status=ClauseAnalysisStatus.FAILED)
        with pytest.raises(RiskAssessmentNotEligibleError):
            create_risk_assessment(session, contract.id, version.id)
        assert session.scalar(select(func.count()).select_from(ContractVersionRiskAssessment)) == 0


def test_service_completes_persists_findings_and_evidence():
    with create_session() as session:
        contract, version, extraction, block, analysis, clause = _chain(session)
        result = create_risk_assessment(session, contract.id, version.id)
        assert result.status is RiskAssessmentStatus.COMPLETED
        assert result.completed_at is not None
        assert result.failure_detail is None
        assert len(result.findings) == 1
        finding = result.findings[0]
        assert finding.rule_id == "RISK-INDEM-01"
        assert finding.clause_id == clause.id
        assert finding.evidence
        for ev in finding.evidence:
            assert ev.source_block_id == block.id
            assert ev.excerpt == block.text[ev.start_char:ev.end_char]
            assert ev.page_number == 3
            assert ev.source_clause_id is None


def test_service_idempotent_and_explicit_rerun_supersedes_preserving_history():
    with create_session() as session:
        contract, version, *_ = _chain(session)
        first = create_risk_assessment(session, contract.id, version.id)
        again = create_risk_assessment(session, contract.id, version.id)
        assert again.id == first.id
        event_row = ContractRiskReviewEvent(
            finding_id=first.findings[0].id, assessment_id=first.id,
            decision=RiskReviewDecision.CONFIRMED)
        session.add(event_row)
        session.commit()
        rerun = create_risk_assessment(session, contract.id, version.id, explicit_rerun=True)
        assert rerun.id != first.id
        session.refresh(first)
        assert first.status is RiskAssessmentStatus.SUPERSEDED
        assert len(first.findings) == 1  # history preserved
        assert len(first.findings[0].review_events) == 1
        assert len(rerun.findings) == 1


def test_service_processing_guard():
    with create_session() as session:
        contract, version, extraction, block, analysis, clause = _chain(session)
        _assessment(session, version, extraction, analysis, status=RiskAssessmentStatus.PROCESSING)
        session.commit()
        with pytest.raises(RiskAssessmentInProgressError):
            create_risk_assessment(session, contract.id, version.id)


def test_service_failure_rolls_back_and_retains_failed_record(monkeypatch):
    with create_session() as session:
        contract, version, *_ = _chain(session)
        first = create_risk_assessment(session, contract.id, version.id)

        def boom(*args, **kwargs):
            raise RuntimeError("synthetic engine failure with secret detail")
        monkeypatch.setattr(risk_service, "evaluate_clause_analysis", boom)
        with pytest.raises(RiskAssessmentExecutionError):
            create_risk_assessment(session, contract.id, version.id, explicit_rerun=True)
        rows = session.scalars(select(ContractVersionRiskAssessment).order_by(
            ContractVersionRiskAssessment.id)).all()
        assert [r.status for r in rows] == [RiskAssessmentStatus.COMPLETED, RiskAssessmentStatus.FAILED]
        failed = rows[1]
        assert failed.failure_detail == "Risk assessment could not be completed safely."
        assert "secret" not in failed.failure_detail
        assert session.scalars(select(ContractRiskFinding)).all() and len(rows[0].findings) == 1
        # Previous completed assessment NOT superseded by a failed rerun.
        session.refresh(rows[0])
        assert rows[0].status is RiskAssessmentStatus.COMPLETED
