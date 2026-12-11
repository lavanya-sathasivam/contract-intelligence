"""Phase 4 M4 HTTP surface for risk assessment, evidence, and lawyer review.

Execution and persistence stay in risk_service (M3). Read/review ownership and
currency checks live in risk_intelligence_service; these routes only validate
HTTP inputs and map domain failures to safe responses.
"""
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.contract import ContractClause, ContractVersion
from app.models.risk import (
    ContractRiskFinding,
    ContractRiskFindingEvidence,
    ContractRiskReviewEvent,
    ContractVersionRiskAssessment,
)
from app.risk_intelligence_service import (
    RiskAssessmentLockedError,
    RiskResourceNotFoundError,
    RiskReviewPersistenceError,
    assessment_currency,
    clause_map,
    create_review,
    finding_counts,
    is_assessment_current,
    list_assessments,
    list_findings,
    list_review_events,
    require_assessment,
    require_evidence,
    require_finding,
    require_version,
)
from app.risk_service import (
    RiskAssessmentExecutionError,
    RiskAssessmentInProgressError,
    RiskAssessmentNotEligibleError,
    create_risk_assessment,
)
from app.schemas import (
    ContractRiskAssessmentRead,
    ContractRiskAssessmentSummaryRead,
    ContractRiskEvidenceRead,
    ContractRiskFindingRead,
    ContractRiskFindingReviewsRead,
    ContractRiskReviewEventRead,
    ContractRiskReviewInput,
    ContractVersionRiskAssessmentStatusRead,
)

router = APIRouter(prefix="/api")
Database = Annotated[Session, Depends(get_db)]


@contextmanager
def _map_service_errors() -> Iterator[None]:
    try:
        yield
    except RiskResourceNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except RiskAssessmentLockedError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except RiskReviewPersistenceError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


def _run_assessment(
    session: Session, contract_id: int, version_id: int, *, rerun: bool
) -> None:
    try:
        create_risk_assessment(
            session, contract_id, version_id, explicit_rerun=rerun
        )
    except (
        RiskAssessmentNotEligibleError,
        RiskAssessmentInProgressError,
    ) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except RiskAssessmentExecutionError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


def _assessment_summary(
    version: ContractVersion,
    assessment: ContractVersionRiskAssessment,
    *,
    is_current: bool,
    finding_count: int,
) -> ContractRiskAssessmentSummaryRead:
    return ContractRiskAssessmentSummaryRead(
        id=assessment.id,
        contract_id=version.contract_id,
        version_id=assessment.contract_version_id,
        clause_analysis_id=assessment.clause_analysis_id,
        source_extraction_id=assessment.source_extraction_id,
        taxonomy_version=assessment.taxonomy_version,
        ruleset_version=assessment.ruleset_version,
        status=assessment.status,
        started_at=assessment.started_at,
        completed_at=assessment.completed_at,
        failure_detail=assessment.failure_detail,
        finding_count=finding_count,
        is_current=is_current,
    )


def _status_read(
    session: Session, contract_id: int, version: ContractVersion
) -> ContractVersionRiskAssessmentStatusRead:
    analysis, current = assessment_currency(session, version)
    rows = list_assessments(session, version)
    counts = finding_counts(session, [row.id for row in rows])
    history = [
        _assessment_summary(
            version,
            row,
            is_current=is_assessment_current(row, analysis, current),
            finding_count=counts.get(row.id, 0),
        )
        for row in rows
    ]
    latest = rows[0] if rows else None
    return ContractVersionRiskAssessmentStatusRead(
        contract_id=contract_id,
        version_id=version.id,
        source_extraction_id=version.current_extraction_id,
        current_analysis_id=analysis.id if analysis is not None else None,
        current_assessment_id=current.id if current is not None else None,
        is_current=current is not None,
        latest_attempt_id=latest.id if latest is not None else None,
        latest_attempt_status=latest.status if latest is not None else None,
        latest_attempt_failure_detail=(
            latest.failure_detail if latest is not None else None
        ),
        assessment_history=history,
    )


def _evidence_read(
    evidence: ContractRiskFindingEvidence,
    finding: ContractRiskFinding,
    clauses: dict[int, ContractClause],
) -> ContractRiskEvidenceRead:
    effective_id = (
        evidence.source_clause_id
        if evidence.source_clause_id is not None
        else finding.clause_id
    )
    effective = clauses.get(effective_id)
    source = clauses.get(evidence.source_clause_id)
    block = evidence.source_block
    return ContractRiskEvidenceRead(
        id=evidence.id,
        finding_id=evidence.finding_id,
        assessment_id=evidence.assessment_id,
        clause_analysis_id=evidence.clause_analysis_id,
        source_clause_id=evidence.source_clause_id,
        effective_clause_id=effective_id,
        effective_clause_number=(
            effective.clause_number if effective is not None else None
        ),
        effective_clause_heading=(
            effective.heading if effective is not None else None
        ),
        source_clause_number=(
            source.clause_number if source is not None else None
        ),
        source_clause_heading=(
            source.heading if source is not None else None
        ),
        source_extraction_id=evidence.source_extraction_id,
        source_block_id=evidence.source_block_id,
        source_block_index=block.block_index,
        page_number=block.page_number,
        evidence_order=evidence.evidence_order,
        start_char=evidence.start_char,
        end_char=evidence.end_char,
        excerpt=evidence.excerpt,
        condition_code=evidence.condition_code,
    )


def _finding_read(
    finding: ContractRiskFinding, clauses: dict[int, ContractClause]
) -> ContractRiskFindingRead:
    clause = clauses.get(finding.clause_id)
    history = [
        ContractRiskReviewEventRead.model_validate(event)
        for event in finding.review_events
    ]
    return ContractRiskFindingRead(
        id=finding.id,
        assessment_id=finding.assessment_id,
        clause_analysis_id=finding.clause_analysis_id,
        clause_id=finding.clause_id,
        clause_number=clause.clause_number if clause is not None else None,
        clause_heading=clause.heading if clause is not None else None,
        clause_text=clause.text if clause is not None else "",
        rule_id=finding.rule_id,
        rule_version=finding.rule_version,
        category=finding.category,
        explanation=finding.explanation,
        matched_conditions=list(finding.matched_conditions),
        provisional_severity=finding.provisional_severity,
        confidence=finding.confidence,
        uncertainty_codes=list(finding.uncertainty_codes),
        fingerprint=finding.fingerprint,
        evidence=[
            _evidence_read(evidence, finding, clauses)
            for evidence in finding.evidence
        ],
        latest_review=history[-1] if history else None,
        review_count=len(history),
        review_history=history,
    )


def _reviews_read(
    contract_id: int,
    version: ContractVersion,
    assessment: ContractVersionRiskAssessment,
    finding: ContractRiskFinding,
    events: list[ContractRiskReviewEvent],
) -> ContractRiskFindingReviewsRead:
    history = [
        ContractRiskReviewEventRead.model_validate(event) for event in events
    ]
    latest = history[-1] if history else None
    return ContractRiskFindingReviewsRead(
        contract_id=contract_id,
        version_id=version.id,
        assessment_id=assessment.id,
        finding_id=finding.id,
        latest_decision=latest.decision if latest is not None else None,
        latest_annotation=latest.annotation if latest is not None else None,
        history=history,
    )


@router.post(
    "/contracts/{contract_id}/versions/{version_id}/risk-assessments",
    response_model=ContractVersionRiskAssessmentStatusRead,
)
def run_contract_version_risk_assessment(
    contract_id: int,
    version_id: int,
    session: Database,
    rerun: bool = Query(default=False),
) -> ContractVersionRiskAssessmentStatusRead:
    with _map_service_errors():
        version = require_version(session, contract_id, version_id)
    _run_assessment(session, contract_id, version_id, rerun=rerun)
    with _map_service_errors():
        return _status_read(session, contract_id, version)


@router.get(
    "/contracts/{contract_id}/versions/{version_id}/risk-assessments",
    response_model=ContractVersionRiskAssessmentStatusRead,
)
def get_contract_version_risk_assessments(
    contract_id: int, version_id: int, session: Database
) -> ContractVersionRiskAssessmentStatusRead:
    with _map_service_errors():
        version = require_version(session, contract_id, version_id)
        return _status_read(session, contract_id, version)


@router.get(
    "/contracts/{contract_id}/versions/{version_id}/risk-assessments/{assessment_id}",
    response_model=ContractRiskAssessmentRead,
)
def get_contract_version_risk_assessment(
    contract_id: int,
    version_id: int,
    assessment_id: int,
    session: Database,
) -> ContractRiskAssessmentRead:
    with _map_service_errors():
        version = require_version(session, contract_id, version_id)
        assessment = require_assessment(session, version, assessment_id)
        analysis, current = assessment_currency(session, version)
        counts = finding_counts(session, [assessment.id])
        summary = _assessment_summary(
            version,
            assessment,
            is_current=is_assessment_current(assessment, analysis, current),
            finding_count=counts.get(assessment.id, 0),
        )
        return ContractRiskAssessmentRead(**summary.model_dump())


@router.get(
    "/contracts/{contract_id}/versions/{version_id}/risk-assessments/{assessment_id}/findings",
    response_model=list[ContractRiskFindingRead],
)
def get_contract_version_risk_findings(
    contract_id: int,
    version_id: int,
    assessment_id: int,
    session: Database,
) -> list[ContractRiskFindingRead]:
    with _map_service_errors():
        version = require_version(session, contract_id, version_id)
        assessment, findings = list_findings(session, version, assessment_id)
        clauses = clause_map(session, assessment, findings)
        return [_finding_read(finding, clauses) for finding in findings]


@router.get(
    "/contracts/{contract_id}/versions/{version_id}/risk-assessments/"
    "{assessment_id}/findings/{finding_id}",
    response_model=ContractRiskFindingRead,
)
def get_contract_version_risk_finding(
    contract_id: int,
    version_id: int,
    assessment_id: int,
    finding_id: int,
    session: Database,
) -> ContractRiskFindingRead:
    with _map_service_errors():
        version = require_version(session, contract_id, version_id)
        assessment, finding = require_finding(
            session, version, assessment_id, finding_id
        )
        clauses = clause_map(session, assessment, [finding])
        return _finding_read(finding, clauses)


@router.get(
    "/contracts/{contract_id}/versions/{version_id}/risk-assessments/"
    "{assessment_id}/findings/{finding_id}/evidence",
    response_model=list[ContractRiskEvidenceRead],
)
def get_contract_version_risk_finding_evidence(
    contract_id: int,
    version_id: int,
    assessment_id: int,
    finding_id: int,
    session: Database,
) -> list[ContractRiskEvidenceRead]:
    with _map_service_errors():
        version = require_version(session, contract_id, version_id)
        assessment, finding = require_finding(
            session, version, assessment_id, finding_id
        )
        clauses = clause_map(session, assessment, [finding])
        return [
            _evidence_read(evidence, finding, clauses)
            for evidence in finding.evidence
        ]


@router.get(
    "/contracts/{contract_id}/versions/{version_id}/risk-assessments/"
    "{assessment_id}/findings/{finding_id}/evidence/{evidence_id}",
    response_model=ContractRiskEvidenceRead,
)
def get_contract_version_risk_finding_evidence_item(
    contract_id: int,
    version_id: int,
    assessment_id: int,
    finding_id: int,
    evidence_id: int,
    session: Database,
) -> ContractRiskEvidenceRead:
    with _map_service_errors():
        version = require_version(session, contract_id, version_id)
        assessment, finding, evidence = require_evidence(
            session, version, assessment_id, finding_id, evidence_id
        )
        clauses = clause_map(session, assessment, [finding])
        return _evidence_read(evidence, finding, clauses)


@router.get(
    "/contracts/{contract_id}/versions/{version_id}/risk-assessments/"
    "{assessment_id}/findings/{finding_id}/reviews",
    response_model=ContractRiskFindingReviewsRead,
)
def get_contract_version_risk_finding_reviews(
    contract_id: int,
    version_id: int,
    assessment_id: int,
    finding_id: int,
    session: Database,
) -> ContractRiskFindingReviewsRead:
    with _map_service_errors():
        version = require_version(session, contract_id, version_id)
        assessment, finding = require_finding(
            session, version, assessment_id, finding_id
        )
        events = list_review_events(session, finding)
        return _reviews_read(contract_id, version, assessment, finding, events)


@router.post(
    "/contracts/{contract_id}/versions/{version_id}/risk-assessments/"
    "{assessment_id}/findings/{finding_id}/reviews",
    response_model=ContractRiskFindingReviewsRead,
    status_code=status.HTTP_201_CREATED,
)
def add_contract_version_risk_finding_review(
    contract_id: int,
    version_id: int,
    assessment_id: int,
    finding_id: int,
    review: ContractRiskReviewInput,
    session: Database,
) -> ContractRiskFindingReviewsRead:
    with _map_service_errors():
        version = require_version(session, contract_id, version_id)
        assessment, finding, events = create_review(
            session,
            version,
            assessment_id,
            finding_id,
            decision=review.decision,
            annotation=review.annotation,
        )
        return _reviews_read(contract_id, version, assessment, finding, events)
