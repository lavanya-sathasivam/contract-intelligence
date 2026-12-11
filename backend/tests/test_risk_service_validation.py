"""M3 lifecycle/provenance regressions for risk persistence.

The database FKs pin assessment/analysis/extraction/block/clause ownership, but
M2 §4.5.1 assigns absolute span containment and excerpt/offset validation to the
application. These tests exercise that application-level validation directly and
through the assessment lifecycle.
"""
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session

from app import risk_service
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
    ContractStatus,
    ContractVersion,
    ContractVersionClauseAnalysis,
    ContractVersionExtraction,
    ContractVersionRiskAssessment,
    ExtractionBlockType,
    RiskAssessmentStatus,
)
from app.risk_engine import EngineResult, EvidenceDraft, FindingDraft, RiskEngineError
from app.risk_service import (
    RiskAssessmentExecutionError,
    create_risk_assessment,
)


def create_session() -> Session:
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    return Session(engine)


def _chain(
    session,
    *,
    suffix="x",
    block_text="Supplier shall defend and indemnify Customer from third-party claims.",
    clause_text=None,
    span_start=0,
):
    clause_text = block_text if clause_text is None else clause_text
    now = datetime.now(UTC)
    contract = Contract(title=f"Risk Validation {suffix}", status=ContractStatus.DRAFT)
    version = ContractVersion(
        version_number=1,
        original_filename="agreement.pdf",
        storage_key=f"risk-validation/{suffix}/1.pdf",
        content_type="application/pdf",
        file_size=100,
        sha256="a" * 64,
    )
    contract.versions.append(version)
    extraction = ContractVersionExtraction(extracted_at=now - timedelta(hours=1))
    version.extractions.append(extraction)
    version.current_extraction = extraction
    block = ContractExtractionBlock(
        block_index=0,
        block_type=ExtractionBlockType.PAGE,
        page_number=1,
        text=block_text,
    )
    extraction.blocks.append(block)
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
    session.refresh(analysis)
    return contract, version, extraction, block, analysis, clause


def _add_clause(session, extraction, analysis, text, *, source_order=1, block_index=1):
    block = ContractExtractionBlock(
        block_index=block_index,
        block_type=ExtractionBlockType.PAGE,
        page_number=1,
        text=text,
    )
    extraction.blocks.append(block)
    clause = ContractClause(
        analysis=analysis,
        source_order=source_order,
        hierarchy_level=0,
        text=text,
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
            end_char=len(text),
        )
    )
    session.add(clause)
    session.commit()
    return block, clause


def _draft(
    analysis,
    clause,
    evidence,
    *,
    rule_id="RISK-INDEM-01",
    category="indemnification",
):
    return FindingDraft(
        clause_id=clause.id,
        clause_analysis_id=analysis.id,
        rule_id=rule_id,
        rule_version="1.0",
        category=category,
        explanation="test",
        matched_conditions=("indemnity_duty",),
        provisional_severity="medium",
        confidence="strong",
        uncertainty_codes=(),
        evidence=tuple(evidence),
        fingerprint="f" * 64,
    )


def _evidence(block, start, end, *, source_clause_id=None, condition="indemnity_duty", extraction_id=None):
    return EvidenceDraft(
        source_clause_id=source_clause_id,
        source_extraction_id=block.extraction_id if extraction_id is None else extraction_id,
        source_block_id=block.id,
        start_char=start,
        end_char=end,
        excerpt=block.text[start:end],
        condition_code=condition,
        page_number=block.page_number,
    )


def test_validate_rejects_evidence_outside_finding_clause_spans():
    with create_session() as session:
        prefix = "Intro. "
        clause_text = "Supplier shall indemnify Customer against third-party claims."
        _, _, extraction, block, analysis, clause = _chain(
            session, block_text=prefix + clause_text, clause_text=clause_text,
            span_start=len(prefix),
        )
        draft = _draft(analysis, clause, [_evidence(block, 0, 5)])
        with pytest.raises(RiskEngineError):
            risk_service._validate_drafts(analysis, extraction, [draft])


def test_validate_rejects_evidence_with_wrong_source_extraction_id():
    with create_session() as session:
        _, _, extraction, block, analysis, clause = _chain(session)
        draft = _draft(
            analysis,
            clause,
            [_evidence(block, 0, 10, extraction_id=extraction.id + 100)],
        )
        with pytest.raises(RiskEngineError):
            risk_service._validate_drafts(analysis, extraction, [draft])


def test_validate_rejects_cross_clause_evidence_not_owned_by_target_span():
    with create_session() as session:
        _, _, extraction, block, analysis, clause = _chain(session)
        _, target = _add_clause(
            session, extraction, analysis,
            "Either party may prevent renewal by giving 90 days' written notice.",
        )
        # The cited range belongs to the finding's own clause, but is labelled as
        # target-clause evidence. The target clause does not own those spans.
        draft = _draft(
            analysis, clause, [_evidence(block, 0, 10, source_clause_id=target.id)]
        )
        with pytest.raises(RiskEngineError):
            risk_service._validate_drafts(analysis, extraction, [draft])


def test_validate_accepts_cross_clause_evidence_within_target_spans():
    with create_session() as session:
        _, _, extraction, _, analysis, clause = _chain(session)
        target_block, target = _add_clause(
            session, extraction, analysis,
            "Either party may prevent renewal by giving 90 days' written notice.",
        )
        draft = _draft(
            analysis,
            clause,
            [_evidence(target_block, 0, 12, source_clause_id=target.id)],
        )
        risk_service._validate_drafts(analysis, extraction, [draft])


def test_validate_rejects_non_null_source_clause_for_own_clause_evidence():
    with create_session() as session:
        _, _, extraction, block, analysis, clause = _chain(session)
        draft = _draft(
            analysis, clause, [_evidence(block, 0, 10, source_clause_id=clause.id)]
        )
        with pytest.raises(RiskEngineError):
            risk_service._validate_drafts(analysis, extraction, [draft])


def test_validate_rejects_draft_from_other_analysis():
    with create_session() as session:
        _, _, extraction, block, analysis, clause = _chain(session, suffix="a")
        _, _, _, _, other_analysis, other_clause = _chain(session, suffix="b")
        draft = _draft(
            analysis, clause, [_evidence(block, 0, 10)],
        )
        draft = FindingDraft(
            **{**draft.__dict__, "clause_analysis_id": other_analysis.id}
        )
        with pytest.raises(RiskEngineError):
            risk_service._validate_drafts(analysis, extraction, [draft])
        assert other_clause.id != clause.id


def test_service_invalid_engine_evidence_cannot_be_persisted(monkeypatch):
    with create_session() as session:
        prefix = "Intro. "
        clause_text = "Supplier shall indemnify Customer against third-party claims."
        contract, version, extraction, block, analysis, clause = _chain(
            session, block_text=prefix + clause_text, clause_text=clause_text,
            span_start=len(prefix),
        )
        previous = create_risk_assessment(session, contract.id, version.id)
        assert previous.status is RiskAssessmentStatus.COMPLETED
        previous_finding_ids = [finding.id for finding in previous.findings]

        bad = _draft(analysis, clause, [_evidence(block, 0, 5)])

        monkeypatch.setattr(
            risk_service,
            "evaluate_clause_analysis",
            lambda *args, **kwargs: EngineResult(findings=(bad,)),
        )
        with pytest.raises(RiskAssessmentExecutionError):
            create_risk_assessment(session, contract.id, version.id, explicit_rerun=True)

        session.expire_all()
        rows = session.scalars(
            select(ContractVersionRiskAssessment).order_by(ContractVersionRiskAssessment.id)
        ).all()
        assert [row.status for row in rows] == [
            RiskAssessmentStatus.COMPLETED,
            RiskAssessmentStatus.FAILED,
        ]
        failed = rows[1]
        assert failed.findings == []
        assert session.scalar(
            select(func.count())
            .select_from(ContractRiskFinding)
            .where(ContractRiskFinding.assessment_id == failed.id)
        ) == 0
        assert session.scalar(
            select(func.count())
            .select_from(ContractRiskFindingEvidence)
            .where(ContractRiskFindingEvidence.assessment_id == failed.id)
        ) == 0
        assert [finding.id for finding in rows[0].findings] == previous_finding_ids
        assert rows[0].status is RiskAssessmentStatus.COMPLETED


def test_service_mid_persist_failure_rolls_back_all_findings_and_evidence(monkeypatch):
    combined = (
        "Neither party's aggregate liability under this Agreement will not exceed "
        "fees paid in the preceding twelve months. Customer shall pay each "
        "undisputed invoice within 30 days of receipt."
    )
    with create_session() as session:
        contract, version, extraction, block, analysis, clause = _chain(
            session, block_text=combined
        )
        previous = create_risk_assessment(session, contract.id, version.id)
        assert {finding.rule_id for finding in previous.findings} == {
            "RISK-LIAB-01",
            "RISK-PAY-01",
        }
        assert len(previous.findings) == 2

        original_persist = risk_service._persist_finding
        calls = {"count": 0}

        def fail_on_second(session_, assessment_, draft_):
            calls["count"] += 1
            original_persist(session_, assessment_, draft_)
            if calls["count"] == 2:
                raise RuntimeError("synthetic mid-persist failure")

        monkeypatch.setattr(risk_service, "_persist_finding", fail_on_second)
        with pytest.raises(RiskAssessmentExecutionError):
            create_risk_assessment(session, contract.id, version.id, explicit_rerun=True)

        session.expire_all()
        rows = session.scalars(
            select(ContractVersionRiskAssessment).order_by(ContractVersionRiskAssessment.id)
        ).all()
        assert [row.status for row in rows] == [
            RiskAssessmentStatus.COMPLETED,
            RiskAssessmentStatus.FAILED,
        ]
        failed = rows[1]
        assert failed.findings == []
        assert session.scalar(
            select(func.count())
            .select_from(ContractRiskFinding)
            .where(ContractRiskFinding.assessment_id == failed.id)
        ) == 0
        assert session.scalar(
            select(func.count())
            .select_from(ContractRiskFindingEvidence)
            .where(ContractRiskFindingEvidence.assessment_id == failed.id)
        ) == 0
        # The prior successful assessment is neither superseded nor damaged.
        assert rows[0].status is RiskAssessmentStatus.COMPLETED
        assert len(rows[0].findings) == 2
