"""Read and lawyer-review services for the Phase 4 M4 risk API.

The M3 lifecycle (execution, supersession, failure retention) stays in
risk_service.py. This module only derives currency for reads, validates the
contract/version/assessment/finding/evidence ownership chain, and appends review
events to findings of the current completed assessment.
"""
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models.contract import (
    ContractClause,
    ContractVersion,
    ContractVersionClauseAnalysis,
)
from app.models.risk import (
    ContractRiskFinding,
    ContractRiskFindingEvidence,
    ContractRiskReviewEvent,
    ContractVersionRiskAssessment,
    RiskAssessmentStatus,
    RiskReviewDecision,
)
from app.risk_engine import RISK_RULESET_VERSION, RISK_TAXONOMY_VERSION
from app.risk_service import (
    current_completed_assessment,
    current_eligible_analysis,
)


class RiskIntelligenceError(Exception):
    """Base class for M4 query/review service errors."""


class RiskResourceNotFoundError(RiskIntelligenceError):
    """The requested record does not belong to the addressed ownership chain."""


class RiskAssessmentLockedError(RiskIntelligenceError):
    """The assessment is not the current completed assessment and is read-only."""


class RiskReviewPersistenceError(RiskIntelligenceError):
    """A review event could not be appended safely."""


def require_version(
    session: Session, contract_id: int, version_id: int
) -> ContractVersion:
    version = session.scalar(
        select(ContractVersion).where(
            ContractVersion.id == version_id,
            ContractVersion.contract_id == contract_id,
        )
    )
    if version is None:
        raise RiskResourceNotFoundError(
            "Contract version not found for this contract."
        )
    return version


def require_assessment(
    session: Session, version: ContractVersion, assessment_id: int
) -> ContractVersionRiskAssessment:
    assessment = session.scalar(
        select(ContractVersionRiskAssessment).where(
            ContractVersionRiskAssessment.id == assessment_id,
            ContractVersionRiskAssessment.contract_version_id == version.id,
        )
    )
    if assessment is None:
        raise RiskResourceNotFoundError(
            "Risk assessment not found for this version."
        )
    return assessment


def _finding_query():
    return select(ContractRiskFinding).options(
        selectinload(ContractRiskFinding.evidence).selectinload(
            ContractRiskFindingEvidence.source_block
        ),
        selectinload(ContractRiskFinding.review_events),
    )


def require_finding(
    session: Session,
    version: ContractVersion,
    assessment_id: int,
    finding_id: int,
) -> tuple[ContractVersionRiskAssessment, ContractRiskFinding]:
    assessment = require_assessment(session, version, assessment_id)
    finding = session.scalar(
        _finding_query().where(
            ContractRiskFinding.id == finding_id,
            ContractRiskFinding.assessment_id == assessment.id,
        )
    )
    if finding is None:
        raise RiskResourceNotFoundError(
            "Risk finding not found for this assessment."
        )
    return assessment, finding


def list_findings(
    session: Session, version: ContractVersion, assessment_id: int
) -> tuple[ContractVersionRiskAssessment, list[ContractRiskFinding]]:
    assessment = require_assessment(session, version, assessment_id)
    findings = session.scalars(
        _finding_query()
        .where(ContractRiskFinding.assessment_id == assessment.id)
        .order_by(ContractRiskFinding.id)
    ).all()
    return assessment, list(findings)


def require_evidence(
    session: Session,
    version: ContractVersion,
    assessment_id: int,
    finding_id: int,
    evidence_id: int,
) -> tuple[
    ContractVersionRiskAssessment,
    ContractRiskFinding,
    ContractRiskFindingEvidence,
]:
    assessment, finding = require_finding(
        session, version, assessment_id, finding_id
    )
    evidence = session.scalar(
        select(ContractRiskFindingEvidence)
        .options(selectinload(ContractRiskFindingEvidence.source_block))
        .where(
            ContractRiskFindingEvidence.id == evidence_id,
            ContractRiskFindingEvidence.finding_id == finding.id,
            ContractRiskFindingEvidence.assessment_id == assessment.id,
        )
    )
    if evidence is None:
        raise RiskResourceNotFoundError(
            "Risk evidence not found for this finding."
        )
    return assessment, finding, evidence


def list_assessments(
    session: Session, version: ContractVersion
) -> list[ContractVersionRiskAssessment]:
    return list(
        session.scalars(
            select(ContractVersionRiskAssessment)
            .where(
                ContractVersionRiskAssessment.contract_version_id == version.id
            )
            .order_by(ContractVersionRiskAssessment.id.desc())
        ).all()
    )


def finding_counts(
    session: Session, assessment_ids: list[int]
) -> dict[int, int]:
    if not assessment_ids:
        return {}
    rows = session.execute(
        select(ContractRiskFinding.assessment_id, func.count())
        .where(ContractRiskFinding.assessment_id.in_(assessment_ids))
        .group_by(ContractRiskFinding.assessment_id)
    ).all()
    return {assessment_id: count for assessment_id, count in rows}


def assessment_currency(
    session: Session, version: ContractVersion
) -> tuple[ContractVersionClauseAnalysis | None, ContractVersionRiskAssessment | None]:
    """Return the current eligible clause analysis and current assessment."""
    analysis = current_eligible_analysis(session, version)
    if analysis is None:
        return None, None
    return analysis, current_completed_assessment(session, version, analysis)


def is_assessment_current(
    assessment: ContractVersionRiskAssessment,
    analysis: ContractVersionClauseAnalysis | None,
    current: ContractVersionRiskAssessment | None,
) -> bool:
    return (
        assessment.status is RiskAssessmentStatus.COMPLETED
        and current is not None
        and current.id == assessment.id
        and analysis is not None
        and assessment.clause_analysis_id == analysis.id
        and assessment.taxonomy_version == RISK_TAXONOMY_VERSION
        and assessment.ruleset_version == RISK_RULESET_VERSION
    )


def clause_map(
    session: Session,
    assessment: ContractVersionRiskAssessment,
    findings: list[ContractRiskFinding],
) -> dict[int, ContractClause]:
    clause_ids = {finding.clause_id for finding in findings}
    for finding in findings:
        clause_ids.update(
            evidence.source_clause_id
            for evidence in finding.evidence
            if evidence.source_clause_id is not None
        )
    if not clause_ids:
        return {}
    return {
        clause.id: clause
        for clause in session.scalars(
            select(ContractClause).where(
                ContractClause.analysis_id == assessment.clause_analysis_id,
                ContractClause.id.in_(clause_ids),
            )
        ).all()
    }


def list_review_events(
    session: Session, finding: ContractRiskFinding
) -> list[ContractRiskReviewEvent]:
    return list(
        session.scalars(
            select(ContractRiskReviewEvent)
            .where(ContractRiskReviewEvent.finding_id == finding.id)
            .order_by(ContractRiskReviewEvent.id)
        ).all()
    )


def create_review(
    session: Session,
    version: ContractVersion,
    assessment_id: int,
    finding_id: int,
    *,
    decision: RiskReviewDecision,
    annotation: str | None,
) -> tuple[
    ContractVersionRiskAssessment,
    ContractRiskFinding,
    list[ContractRiskReviewEvent],
]:
    # Serialize review appends against reruns that lock the same version row.
    locked_version = session.scalar(
        select(ContractVersion)
        .where(ContractVersion.id == version.id)
        .with_for_update()
    )
    if locked_version is None:
        raise RiskResourceNotFoundError(
            "Contract version not found for this contract."
        )
    assessment, finding = require_finding(
        session, locked_version, assessment_id, finding_id
    )
    analysis, current = assessment_currency(session, locked_version)
    if assessment.status is RiskAssessmentStatus.SUPERSEDED:
        raise RiskAssessmentLockedError(
            "Historical risk assessments are read-only."
        )
    if assessment.status is not RiskAssessmentStatus.COMPLETED:
        raise RiskAssessmentLockedError(
            "Only a completed risk assessment can be reviewed."
        )
    if not is_assessment_current(assessment, analysis, current):
        raise RiskAssessmentLockedError(
            "Historical risk assessments are read-only."
        )

    event = ContractRiskReviewEvent(
        finding_id=finding.id,
        assessment_id=assessment.id,
        decision=decision,
        annotation=annotation,
    )
    session.add(event)
    try:
        session.commit()
    except Exception as error:
        session.rollback()
        raise RiskReviewPersistenceError(
            "The risk review could not be saved safely."
        ) from error
    session.refresh(event)
    return assessment, finding, list_review_events(session, finding)
