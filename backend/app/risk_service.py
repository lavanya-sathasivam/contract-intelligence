"""Risk assessment persistence lifecycle (M2 S5). No HTTP/API surface (M4 owns that).

Mirrors the clause-identification conventions in routes.py: the version row is
locked, a PROCESSING row is committed before execution, findings commit
atomically with completion (and supersession of the previous completed
assessment for the same input tuple), and failures roll back partial findings
into a retained FAILED record carrying only a generic failure detail.
Currency is derived (status + input tuple + id ordering); no current pointer
and no superseded_by pointer are stored (M2 D2).
"""
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.clause_segmentation import CLAUSE_SEGMENTATION_RULESET_VERSION
from app.models.contract import (
    ClauseAnalysisStatus,
    ContractClause,
    ContractClauseSourceSpan,
    ContractVersion,
    ContractVersionClauseAnalysis,
    ContractVersionExtraction,
)
from app.models.risk import (
    ContractRiskFinding,
    ContractRiskFindingEvidence,
    ContractVersionRiskAssessment,
    RiskAssessmentStatus,
)
from app.risk_engine import (
    RISK_RULESET_VERSION,
    RISK_TAXONOMY_VERSION,
    EngineResult,
    FindingDraft,
    RiskEngineError,
    evaluate_clause_analysis,
)

GENERIC_FAILURE_DETAIL = "Risk assessment could not be completed safely."


class RiskAssessmentError(Exception):
    """Base class for risk assessment service errors."""


class RiskAssessmentNotEligibleError(RiskAssessmentError):
    """No current completed eligible clause analysis exists; refuse pre-creation (D6/D12)."""


class RiskAssessmentInProgressError(RiskAssessmentError):
    """An assessment for the same input tuple is already processing."""


class RiskAssessmentExecutionError(RiskAssessmentError):
    """Execution failed; the FAILED attempt record has been retained."""


def _result_is_stale(result_at, extracted_at) -> bool:
    if result_at is None or extracted_at is None:
        return True
    result = result_at.replace(tzinfo=UTC) if result_at.tzinfo is None else result_at
    extracted = extracted_at.replace(tzinfo=UTC) if extracted_at.tzinfo is None else extracted_at
    return result < extracted


def _eligible_analysis(session: Session, version, extraction):
    """Latest COMPLETED, current-extraction, current-ruleset, non-stale analysis."""
    analysis = session.scalar(
        select(ContractVersionClauseAnalysis)
        .where(
            ContractVersionClauseAnalysis.contract_version_id == version.id,
            ContractVersionClauseAnalysis.source_extraction_id == extraction.id,
            ContractVersionClauseAnalysis.ruleset_version == CLAUSE_SEGMENTATION_RULESET_VERSION,
            ContractVersionClauseAnalysis.status == ClauseAnalysisStatus.COMPLETED,
        )
        .order_by(ContractVersionClauseAnalysis.id.desc())
        .limit(1)
    )
    if analysis is None or _result_is_stale(analysis.completed_at, extraction.extracted_at):
        return None
    return analysis


def _tuple_query(version, analysis):
    return select(ContractVersionRiskAssessment).where(
        ContractVersionRiskAssessment.contract_version_id == version.id,
        ContractVersionRiskAssessment.clause_analysis_id == analysis.id,
        ContractVersionRiskAssessment.taxonomy_version == RISK_TAXONOMY_VERSION,
        ContractVersionRiskAssessment.ruleset_version == RISK_RULESET_VERSION,
    )


def _validate_drafts(analysis, extraction, drafts) -> None:
    blocks = {block.id: block for block in extraction.blocks}
    clauses = {clause.id: clause for clause in analysis.clauses}
    for draft in drafts:
        if draft.clause_analysis_id != analysis.id:
            raise RiskEngineError("Finding belongs to a different clause analysis.")
        finding_clause = clauses.get(draft.clause_id)
        if finding_clause is None:
            raise RiskEngineError("Finding clause does not belong to the assessed analysis.")
        if not draft.evidence:
            raise RiskEngineError("Finding has no evidence fragments.")
        for ev in draft.evidence:
            if ev.source_extraction_id != extraction.id:
                raise RiskEngineError("Evidence declares a different extraction.")
            block = blocks.get(ev.source_block_id)
            if block is None:
                raise RiskEngineError("Evidence block is outside the assessed extraction.")
            if ev.start_char < 0 or ev.end_char <= ev.start_char or ev.end_char > len(block.text):
                raise RiskEngineError("Evidence offsets are outside the original block text.")
            if ev.excerpt != block.text[ev.start_char : ev.end_char]:
                raise RiskEngineError("Evidence excerpt does not match the original block text.")
            if ev.source_clause_id is not None:
                if ev.source_clause_id == draft.clause_id:
                    raise RiskEngineError(
                        "Own-clause evidence must use a null source_clause_id."
                    )
                effective_id = ev.source_clause_id
            else:
                effective_id = draft.clause_id
            effective = clauses.get(effective_id)
            if effective is None:
                raise RiskEngineError("Evidence clause does not belong to the assessed analysis.")
            # M2 §4.5.1: application-level containment. The cited range must lie
            # inside a span genuinely owned by the effective clause, and that
            # span must belong to this analysis/extraction/block.
            owned = False
            for span in effective.source_spans:
                if span.clause_id != effective.id:
                    raise RiskEngineError("Source span is not owned by its clause.")
                if span.analysis_id != analysis.id:
                    raise RiskEngineError("Source span belongs to a different analysis.")
                if span.source_extraction_id != extraction.id:
                    raise RiskEngineError("Source span belongs to a different extraction.")
                if span.source_block_id != ev.source_block_id:
                    continue
                if (
                    span.start_char < 0
                    or span.end_char <= span.start_char
                    or span.end_char > len(block.text)
                ):
                    raise RiskEngineError("Source span offsets are invalid.")
                if span.start_char <= ev.start_char and ev.end_char <= span.end_char:
                    owned = True
                    break
            if not owned:
                raise RiskEngineError("Evidence is not contained in the effective clause's spans.")


def create_risk_assessment(
    session: Session,
    contract_id: int,
    version_id: int,
    *,
    explicit_rerun: bool = False,
) -> ContractVersionRiskAssessment:
    """Run (or return) the risk assessment for a version's current clause analysis.

    Raises RiskAssessmentNotEligibleError before creating any row when no
    current completed eligible clause analysis exists, and
    RiskAssessmentInProgressError when a processing assessment already exists
    for the same input tuple. Non-rerun calls return the existing completed
    assessment for the tuple when one is current.
    """
    version = session.scalar(
        select(ContractVersion)
        .where(ContractVersion.id == version_id, ContractVersion.contract_id == contract_id)
        .with_for_update()
    )
    if version is None:
        raise RiskAssessmentNotEligibleError("Contract version not found for this contract.")
    extraction = session.scalar(
        select(ContractVersionExtraction)
        .options(selectinload(ContractVersionExtraction.blocks))
        .where(ContractVersionExtraction.id == version.current_extraction_id)
    )
    if (
        extraction is None
        or extraction.contract_version_id != version.id
        or extraction.extracted_at is None
        or not extraction.blocks
    ):
        raise RiskAssessmentNotEligibleError("Completed extraction result is unavailable.")

    analysis = _eligible_analysis(session, version, extraction)
    if analysis is None:
        raise RiskAssessmentNotEligibleError(
            "A current completed clause analysis is required before risk assessment."
        )

    existing = session.scalars(
        _tuple_query(version, analysis).order_by(ContractVersionRiskAssessment.id.desc())
    ).all()
    if any(item.status is RiskAssessmentStatus.PROCESSING for item in existing):
        raise RiskAssessmentInProgressError("Risk assessment is in progress.")
    current = next(
        (i for i in existing if i.status is RiskAssessmentStatus.COMPLETED), None
    )
    if current is not None and not explicit_rerun:
        return current
    previous_completed = current

    assessment = ContractVersionRiskAssessment(
        contract_version_id=version.id,
        clause_analysis_id=analysis.id,
        source_extraction_id=extraction.id,
        taxonomy_version=RISK_TAXONOMY_VERSION,
        ruleset_version=RISK_RULESET_VERSION,
        status=RiskAssessmentStatus.PROCESSING,
        started_at=datetime.now(UTC),
    )
    session.add(assessment)
    session.commit()

    try:
        loaded = session.scalar(
            select(ContractVersionClauseAnalysis)
            .options(
                selectinload(ContractVersionClauseAnalysis.clauses)
                .selectinload(ContractClause.source_spans)
                .selectinload(ContractClauseSourceSpan.source_block)
            )
            .where(ContractVersionClauseAnalysis.id == analysis.id)
        )
        if loaded is None:
            raise RiskEngineError("Clause analysis could not be loaded.")
        result: EngineResult = evaluate_clause_analysis(
            loaded.clauses,
            clause_analysis_id=loaded.id,
            source_extraction_id=extraction.id,
        )
        _validate_drafts(loaded, extraction, result.findings)
        for draft in result.findings:
            _persist_finding(session, assessment, draft)
        assessment.status = RiskAssessmentStatus.COMPLETED
        assessment.completed_at = datetime.now(UTC)
        assessment.failure_detail = None
        if previous_completed is not None:
            previous = session.get(ContractVersionRiskAssessment, previous_completed.id)
            if previous is not None and previous.status is RiskAssessmentStatus.COMPLETED:
                previous.status = RiskAssessmentStatus.SUPERSEDED
        session.commit()
    except Exception as error:
        session.rollback()
        failed = session.get(ContractVersionRiskAssessment, assessment.id)
        if failed is not None:
            failed.status = RiskAssessmentStatus.FAILED
            failed.completed_at = datetime.now(UTC)
            failed.failure_detail = GENERIC_FAILURE_DETAIL
            session.commit()
        raise RiskAssessmentExecutionError(GENERIC_FAILURE_DETAIL) from error
    session.refresh(assessment)
    return assessment


def _persist_finding(session: Session, assessment, draft: FindingDraft) -> None:
    finding = ContractRiskFinding(
        assessment_id=assessment.id,
        clause_analysis_id=draft.clause_analysis_id,
        clause_id=draft.clause_id,
        rule_id=draft.rule_id,
        rule_version=draft.rule_version,
        category=draft.category,
        explanation=draft.explanation,
        matched_conditions=list(draft.matched_conditions),
        provisional_severity=draft.provisional_severity,
        confidence=draft.confidence,
        uncertainty_codes=list(draft.uncertainty_codes),
        fingerprint=draft.fingerprint,
    )
    session.add(finding)
    session.flush()
    for order, ev in enumerate(draft.evidence):
        session.add(
            ContractRiskFindingEvidence(
                finding_id=finding.id,
                assessment_id=assessment.id,
                clause_analysis_id=draft.clause_analysis_id,
                source_clause_id=ev.source_clause_id,
                source_extraction_id=ev.source_extraction_id,
                source_block_id=ev.source_block_id,
                evidence_order=order,
                start_char=ev.start_char,
                end_char=ev.end_char,
                excerpt=ev.excerpt,
                condition_code=ev.condition_code,
            )
        )


def current_completed_assessment(
    session: Session, version: ContractVersion, analysis: ContractVersionClauseAnalysis
) -> ContractVersionRiskAssessment | None:
    """Derived currency (M2 D2): latest COMPLETED row for the input tuple."""
    return session.scalar(
        _tuple_query(version, analysis)
        .where(ContractVersionRiskAssessment.status == RiskAssessmentStatus.COMPLETED)
        .order_by(ContractVersionRiskAssessment.id.desc())
        .limit(1)
    )


def current_eligible_analysis(
    session: Session, version: ContractVersion
) -> ContractVersionClauseAnalysis | None:
    """Read-only eligibility query used by M4 to derive assessment currency.

    This mirrors the analysis selection in create_risk_assessment without
    creating or mutating any row; the M3 lifecycle remains unchanged.
    """
    if version.current_extraction_id is None:
        return None
    extraction = session.scalar(
        select(ContractVersionExtraction).where(
            ContractVersionExtraction.id == version.current_extraction_id,
            ContractVersionExtraction.contract_version_id == version.id,
        )
    )
    if extraction is None or extraction.extracted_at is None:
        return None
    return _eligible_analysis(session, version, extraction)
