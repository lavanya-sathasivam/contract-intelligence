"""Relationship detection engine for Phase 5 M2.

Implements deterministic detection of meaningful, evidence-backed relationships
between clauses in a contract version using the approved relationship taxonomy
from Phase 5 M1.
"""

from __future__ import annotations

import re

from sqlalchemy.orm import Session

from app.models import (
    ContractVersion,
    ContractClause,
    ContractRelationship,
    ContractClauseSourceSpan,
    ContractVersionClauseAnalysis,
    ClauseAnalysisStatus,
)


# ---------------------------------------------------------------------------
# Detection result type
# ---------------------------------------------------------------------------

class DetectedRelationship:
    """Result of a single relationship detection pass.

    Contains all information needed to persist a relationship or reject it.
    """

    def __init__(
        self,
        source_clause_id: int,
        target_clause_id: int,
        relationship_type: str,
        direction: str,
        explanation: str,
        evidence_ref: str | None,
        source_span_id: int | None = None,
        confidence: float | None = None,
        detection_provenance: str | None = None,
    ):
        self.source_clause_id = source_clause_id
        self.target_clause_id = target_clause_id
        self.relationship_type = relationship_type
        self.direction = direction  # "forward" or "backward" (directionality)
        self.explanation = explanation
        self.evidence_ref = evidence_ref
        self.source_span_id = source_span_id
        self.confidence = confidence
        self.detection_provenance = detection_provenance

    def to_model(
        self,
        contract_version_id: int,
        analysis_id: int | None = None,
    ) -> ContractRelationship:
        """Convert to a ContractRelationship model instance."""
        return ContractRelationship(
            contract_version_id=contract_version_id,
            source_clause_id=self.source_clause_id,
            target_clause_id=self.target_clause_id,
            relationship_type=self.relationship_type,
            direction=self.direction,
            detection_provenance=self.detection_provenance,
            evidence_ref=self.evidence_ref,
            source_span_id=self.source_span_id,
            analysis_id=analysis_id,
            confidence=self.confidence,
            validation_status="pending",
        )

    def __repr__(self) -> str:
        return (
            f"DetectedRelationship(type={self.relationship_type}, "
            f"source={self.source_clause_id}, target={self.target_clause_id}, "
            f"dir={self.direction})"
        )


# ---------------------------------------------------------------------------
# Supported relationship patterns
# ---------------------------------------------------------------------------

# The approved relationship taxonomy from M1
SUPPORTED_TYPES = {
    "clause-to-clause",
    "clause-to-obligation",
    "clause-to-condition",
    "clause-to-consequence",
    "dependency",
    "reference",
    "exception",
    "amendment",
}


# ---------------------------------------------------------------------------
# Core detection logic
# ---------------------------------------------------------------------------


def detect_relationships(
    session: Session,
    contract_version: ContractVersion,
    analysis: ContractVersionClauseAnalysis | None = None,
) -> list[DetectedRelationship]:
    """Detect all supported relationships for a contract version.

    Args:
        session: SQLAlchemy session
        contract_version: The contract version to detect relationships for
        analysis: Optional clause analysis; if not provided, uses the latest

    Returns:
        List of DetectedRelationship objects (already filtered for validity)
    """
    if analysis is None:
        analysis = _select_analysis(session, contract_version.id)
    if analysis is None:
        return []
    if analysis.contract_version_id != contract_version.id:
        raise ValueError(
            "analysis does not belong to the supplied contract version"
        )

    # Load only clauses owned by this version. The ownership predicate keeps
    # detection consistent even if a legacy clause's version link is stale.
    clauses = (
        session.query(ContractClause)
        .filter_by(
            analysis_id=analysis.id,
            contract_version_id=contract_version.id,
        )
        .all()
    )

    if len(clauses) < 2:
        return []

    # Build clause text lookup
    clause_texts = {c.id: c.text for c in clauses}
    clause_spans: dict[int, list[ContractClauseSourceSpan]] = {}
    for c in clauses:
        spans = (
            session.query(ContractClauseSourceSpan)
            .filter_by(clause_id=c.id)
            .all()
        )
        clause_spans[c.id] = spans

    # Run all detection patterns
    results: list[DetectedRelationship] = []

    # Pattern 1: Explicit cross-references (e.g., "see Clause X")
    results.extend(_detect_explicit_cross_reference(clauses, clause_texts))

    # Pattern 2: Dependency relationships (one clause depends on another)
    results.extend(_detect_dependency(clauses, clause_texts))

    # Pattern 3: Conditional relationships (if/then patterns)
    results.extend(_detect_conditional(clauses, clause_texts))

    # Pattern 4: Exception relationships (except, without)
    results.extend(_detect_exception(clauses, clause_texts))

    # Pattern 5: Amendment-related relationships
    results.extend(_detect_amendment(clauses, clause_texts))

    # Pattern 6: Obligation relationships (shall, must, required to)
    results.extend(_detect_obligation(clauses, clause_texts))

    # Pattern 7: Consequence relationships
    results.extend(_detect_consequence(clauses, clause_texts))

    # Pattern 8: Reference relationships
    results.extend(_detect_reference(clauses, clause_texts))

    # Normalize direction against document order so every detector uses the
    # same definition: forward means the target follows the source.
    _normalize_directions(results, clauses)

    # Attach owned source-span evidence where the source clause has provenance.
    _attach_available_evidence(results, clause_spans)

    # Deduplicate and filter
    results = _deduplicate_and_filter(results)

    return results


def _select_analysis(
    session: Session,
    contract_version_id: int,
) -> ContractVersionClauseAnalysis | None:
    """Select the latest completed analysis, then the latest of any status.

    Never fabricate an analysis: an empty analysis cannot own clauses and
    would silently produce no results.
    """
    analysis = (
        session.query(ContractVersionClauseAnalysis)
        .filter_by(contract_version_id=contract_version_id)
        .filter(
            ContractVersionClauseAnalysis.status
            == ClauseAnalysisStatus.COMPLETED
        )
        .order_by(ContractVersionClauseAnalysis.id.desc())
        .first()
    )
    if analysis is not None:
        return analysis
    return (
        session.query(ContractVersionClauseAnalysis)
        .filter_by(contract_version_id=contract_version_id)
        .order_by(ContractVersionClauseAnalysis.id.desc())
        .first()
    )


def _normalize_directions(
    results: list[DetectedRelationship],
    clauses: list[ContractClause],
) -> None:
    """Set direction from clause order, independent of detector internals."""
    order = {clause.id: clause.source_order for clause in clauses}
    for relationship in results:
        source_order = order[relationship.source_clause_id]
        target_order = order[relationship.target_clause_id]
        relationship.direction = (
            "forward" if target_order > source_order else "backward"
        )


def _attach_available_evidence(
    results: list[DetectedRelationship],
    clause_spans: dict[int, list[ContractClauseSourceSpan]],
) -> None:
    """Attach a real source span from the source clause when one exists.

    The span is guaranteed to belong to the source clause, so persisting the
    relationship satisfies the M1 evidence-ownership foreign key.
    """
    for relationship in results:
        if relationship.source_span_id is not None:
            continue
        spans = clause_spans.get(relationship.source_clause_id) or []
        if not spans:
            continue
        span = spans[0]
        relationship.source_span_id = span.id
        span_ref = f"span:{span.id}[{span.start_char}:{span.end_char}]"
        if relationship.evidence_ref:
            relationship.evidence_ref = (
                f"{relationship.evidence_ref}|{span_ref}"
            )
        else:
            relationship.evidence_ref = span_ref


def _detect_explicit_cross_reference(
    clauses: list[ContractClause],
    clause_texts: dict[int, str],
) -> list[DetectedRelationship]:
    """Detect explicit cross-references like 'see Clause X' or 'refer to Clause Y'."""
    results = []

    numbered_patterns = [
        r"\bsee\s+(?:Clause|clause)\s+(\d+)",
        r"\brefer(?:ring)?\s+(?:to|at)\s+(?:Clause|clause)\s+(\d+)",
    ]

    for clause in clauses:
        text = clause_texts[clause.id]
        lower_text = text.lower()

        for pattern in numbered_patterns:
            match = re.search(pattern, lower_text)
            if not match:
                continue
            ref_num = int(match.group(1))
            for other in clauses:
                if (
                    other.id != clause.id
                    and other.clause_number
                    and str(other.clause_number).strip() == str(ref_num).strip()
                ):
                    direction = (
                        "forward"
                        if clause.source_order < other.source_order
                        else "backward"
                    )
                    results.append(
                        DetectedRelationship(
                            source_clause_id=clause.id,
                            target_clause_id=other.id,
                            relationship_type="clause-to-clause",
                            direction=direction,
                            explanation=(
                                f"Explicit cross-reference from clause "
                                f"{clause.id} to clause {other.id}"
                            ),
                            evidence_ref=f"clause-reference-{clause.id}-{other.id}",
                            source_span_id=None,
                            confidence=0.8,
                            detection_provenance="explicit_cross_reference",
                        )
                    )
                    break

        # "above"/"below" are relative references. Resolve them to the nearest
        # clause in the indicated direction instead of treating them as a
        # numbered capture group.
        for match in re.finditer(r"\b(above|below)\b", lower_text):
            if match.group(1) == "above":
                candidates = [
                    other
                    for other in clauses
                    if other.id != clause.id
                    and other.source_order < clause.source_order
                ]
                if not candidates:
                    continue
                target = max(candidates, key=lambda item: item.source_order)
                direction = "backward"
            else:
                candidates = [
                    other
                    for other in clauses
                    if other.id != clause.id
                    and other.source_order > clause.source_order
                ]
                if not candidates:
                    continue
                target = min(candidates, key=lambda item: item.source_order)
                direction = "forward"

            results.append(
                DetectedRelationship(
                    source_clause_id=clause.id,
                    target_clause_id=target.id,
                    relationship_type="clause-to-clause",
                    direction=direction,
                    explanation=(
                        f"Relative reference from clause {clause.id} to "
                        f"clause {target.id} ({match.group(1)})"
                    ),
                    evidence_ref=f"clause-reference-{clause.id}-{target.id}",
                    source_span_id=None,
                    confidence=0.6,
                    detection_provenance="relative_cross_reference",
                )
            )

    return results


def _detect_dependency(
    clauses: list[ContractClause],
    clause_texts: dict[int, str],
) -> list[DetectedRelationship]:
    """Detect dependency relationships where one clause depends on another."""
    results = []

    for clause in clauses:
        text = clause_texts[clause.id]
        lower = text.lower()

        # Dependency keywords
        dep_patterns = [
            r"\brequires?\s+(?:that)?\s+",
            r"\bdependent(?:on)?\s+",
            r"\bprerequisite(?:ite)?\s+",
            r"\bnecessary\s+for\b",
        ]

        for pattern in dep_patterns:
            matches = re.finditer(pattern, lower)
            for _match in matches:
                for other in clauses:
                    if other.id == clause.id:
                        continue
                    other_keywords = set(text.lower().split()) & set(
                        other.text.lower().split()
                    )
                    if other_keywords and len(other_keywords) > 2:
                        results.append(
                            DetectedRelationship(
                                source_clause_id=clause.id,
                                target_clause_id=other.id,
                                relationship_type="dependency",
                                direction="forward",
                                explanation=(
                                    f"Dependency: clause {clause.id} depends "
                                    f"on clause {other.id}"
                                ),
                                evidence_ref=(
                                    f"dependency-{clause.id}-{other.id}"
                                ),
                                source_span_id=None,
                                confidence=0.7,
                                detection_provenance="keyword_match",
                            )
                        )

    return results


def _detect_conditional(
    clauses: list[ContractClause],
    clause_texts: dict[int, str],
) -> list[DetectedRelationship]:
    """Detect conditional relationships (if/then, unless patterns)."""
    results = []

    for clause in clauses:
        text = clause_texts[clause.id]
        lower = text.lower()

        cond_patterns = [
            r"\bif\b.*\bthen\b",
            r"\bunless\b",
            r"\bprovided\s+that\b",
            r"\bon\s+the\s+condition\b",
        ]

        for pattern in cond_patterns:
            match = re.search(pattern, lower)
            if match:
                vicinity = lower[max(0, match.start() - 50):match.end() + 50]
                for other in clauses:
                    if other.id == clause.id:
                        continue
                    other_text = other.text.lower()
                    other_keywords = set(other_text.split())
                    # Check if any of the other clause's significant words appear in vicinity
                    vicinity_words = set(vicinity.split())
                    if other_keywords & vicinity_words:
                        results.append(DetectedRelationship(
                            source_clause_id=clause.id,
                            target_clause_id=other.id,
                            relationship_type="clause-to-condition",
                            direction="forward",
                            explanation=f"Conditional relationship: clause {clause.id} depends on clause {other.id}",
                            evidence_ref=f"condition-{clause.id}-{other.id}",
                            source_span_id=None,
                            confidence=0.6,
                            detection_provenance="conditional_pattern",
                        ))

    return results


def _detect_exception(
    clauses: list[ContractClause],
    clause_texts: dict[int, str],
) -> list[DetectedRelationship]:
    """Detect exception relationships (unless, except, without patterns)."""
    results = []

    for clause in clauses:
        text = clause_texts[clause.id]
        lower = text.lower()

        exc_keywords = [
            r"\bexcept\b",
            r"\bwithout\b",
        ]

        for pattern in exc_keywords:
            matches = re.finditer(pattern, lower)
            for match in matches:
                vicinity = lower[max(0, match.start() - 50):match.end() + 50]
                for other in clauses:
                    if other.id == clause.id:
                        continue
                    other_keywords = set(other.text.lower().split())
                    vicinity_words = set(vicinity.split())
                    if other_keywords & vicinity_words:
                        results.append(DetectedRelationship(
                            source_clause_id=clause.id,
                            target_clause_id=other.id,
                            relationship_type="exception",
                            direction="forward",
                            explanation=f"Exception: clause {clause.id} has an exception related to clause {other.id}",
                            evidence_ref=f"exception-{clause.id}-{other.id}",
                            source_span_id=None,
                            confidence=0.6,
                            detection_provenance="exception_pattern",
                        ))

    return results


def _detect_amendment(
    clauses: list[ContractClause],
    clause_texts: dict[int, str],
) -> list[DetectedRelationship]:
    """Detect amendment-related relationships."""
    results = []

    for clause in clauses:
        text = clause_texts[clause.id]
        lower = text.lower()

        am_keywords = [
            r"\bamend(?:ed|ment)\b",
            r"\bvariation\b",
            r"\bmodification\b",
        ]

        for pattern in am_keywords:
            match = re.search(pattern, lower)
            if match:
                vicinity = lower[max(0, match.start() - 50):match.end() + 50]
                for other in clauses:
                    if other.id == clause.id:
                        continue
                    other_keywords = set(other.text.lower().split())
                    vicinity_words = set(vicinity.split())
                    if other_keywords & vicinity_words:
                        results.append(DetectedRelationship(
                            source_clause_id=clause.id,
                            target_clause_id=other.id,
                            relationship_type="amendment",
                            direction="forward",
                            explanation=f"Amendment relationship: clause {clause.id} relates to clause {other.id}",
                            evidence_ref=f"amendment-{clause.id}-{other.id}",
                            source_span_id=None,
                            confidence=0.5,
                            detection_provenance="amendment_keyword",
                        ))

    return results


def _detect_obligation(
    clauses: list[ContractClause],
    clause_texts: dict[int, str],
) -> list[DetectedRelationship]:
    """Detect obligation relationships (shall, must, required to)."""
    results = []

    for clause in clauses:
        text = clause_texts[clause.id]
        lower = text.lower()

        oblig_keywords = [
            r"\bshall\b",
            r"\bmust\b",
            r"\brequired\s+to\b",
        ]

        for pattern in oblig_keywords:
            matches = re.finditer(pattern, lower)
            for match in matches:
                vicinity = lower[max(0, match.start() - 50):match.end() + 50]
                for other in clauses:
                    if other.id == clause.id:
                        continue
                    other_keywords = set(other.text.lower().split())
                    vicinity_words = set(vicinity.split())
                    if other_keywords & vicinity_words:
                        results.append(DetectedRelationship(
                            source_clause_id=clause.id,
                            target_clause_id=other.id,
                            relationship_type="clause-to-obligation",
                            direction="forward",
                            explanation=f"Obligation: clause {clause.id} requires action related to clause {other.id}",
                            evidence_ref=f"obligation-{clause.id}-{other.id}",
                            source_span_id=None,
                            confidence=0.8,
                            detection_provenance="obligation_keyword",
                        ))

    return results


def _detect_consequence(
    clauses: list[ContractClause],
    clause_texts: dict[int, str],
) -> list[DetectedRelationship]:
    """Detect consequence relationships."""
    results = []

    for clause in clauses:
        text = clause_texts[clause.id]
        lower = text.lower()

        conse_keywords = [
            r"\bconsequently?\b",
            r"\btherefore\b",
            r"\bas\s+a\s+result\b",
        ]

        for pattern in conse_keywords:
            match = re.search(pattern, lower)
            if match:
                vicinity = lower[max(0, match.start() - 50):match.end() + 50]
                for other in clauses:
                    if other.id == clause.id:
                        continue
                    other_keywords = set(other.text.lower().split())
                    vicinity_words = set(vicinity.split())
                    if other_keywords & vicinity_words:
                        results.append(DetectedRelationship(
                            source_clause_id=clause.id,
                            target_clause_id=other.id,
                            relationship_type="clause-to-consequence",
                            direction="forward",
                            explanation=f"Consequence: clause {clause.id} has consequence related to clause {other.id}",
                            evidence_ref=f"consequence-{clause.id}-{other.id}",
                            source_span_id=None,
                            confidence=0.6,
                            detection_provenance="consequence_pattern",
                        ))

    return results


def _detect_reference(
    clauses: list[ContractClause],
    clause_texts: dict[int, str],
) -> list[DetectedRelationship]:
    """Detect reference relationships."""
    results = []

    for clause in clauses:
        text = clause_texts[clause.id]
        lower = text.lower()

        ref_patterns = [
            r"\brefers?\s+to\b",
            r"\bper\b",
        ]

        for pattern in ref_patterns:
            match = re.search(pattern, lower)
            if match:
                vicinity = lower[max(0, match.start() - 50):match.end() + 50]
                for other in clauses:
                    if other.id == clause.id:
                        continue
                    other_keywords = set(other.text.lower().split())
                    vicinity_words = set(vicinity.split())
                    if other_keywords & vicinity_words:
                        results.append(DetectedRelationship(
                            source_clause_id=clause.id,
                            target_clause_id=other.id,
                            relationship_type="reference",
                            direction="forward",
                            explanation=f"Reference: clause {clause.id} references clause {other.id}",
                            evidence_ref=f"reference-{clause.id}-{other.id}",
                            source_span_id=None,
                            confidence=0.7,
                            detection_provenance="reference_pattern",
                        ))

    return results


def _deduplicate_and_filter(
    results: list[DetectedRelationship],
) -> list[DetectedRelationship]:
    """Deduplicate relationships and filter invalid ones."""
    seen: set[tuple[int, int, str]] = set()
    filtered: list[DetectedRelationship] = []

    for rel in results:
        # Skip self-references and invalid directions.
        if rel.source_clause_id == rel.target_clause_id:
            continue
        if rel.direction not in {"forward", "backward"}:
            continue

        # Match the database uniqueness rule: version, source, target, type.
        key = (
            rel.source_clause_id,
            rel.target_clause_id,
            rel.relationship_type,
        )
        if key in seen:
            continue
        seen.add(key)

        # Confidence is already clamped by the creator functions.
        filtered.append(rel)

    return filtered


# ---------------------------------------------------------------------------
# Detection lifecycle
# ---------------------------------------------------------------------------

def persist_detected_relationships(
    session: Session,
    contract_version: ContractVersion,
    relationships: list[DetectedRelationship],
    analysis_id: int | None = None,
) -> int:
    """Persist detected relationships, preventing duplicates.

    Returns the number of new relationships persisted.
    """
    # Check for existing relationships to avoid duplicates
    existing = (
        session.query(ContractRelationship)
        .filter_by(contract_version_id=contract_version.id)
        .all()
    )
    existing_keys: set[tuple[int, int, str]] = set()
    for rel in existing:
        key = (rel.source_clause_id, rel.target_clause_id, rel.relationship_type)
        existing_keys.add(key)

    persisted = 0
    for rel in relationships:
        key = (rel.source_clause_id, rel.target_clause_id, rel.relationship_type)
        if key not in existing_keys:
            model_rel = rel.to_model(contract_version.id, analysis_id)
            session.add(model_rel)
            persisted += 1
            existing_keys.add(key)

    session.commit()
    return persisted


def run_detection_for_version(
    session: Session,
    contract_version_id: int,
) -> dict:
    """Run the full detection pipeline for a contract version.

    Returns a summary of the detection run.
    """
    contract_version = session.get(ContractVersion, contract_version_id)
    if contract_version is None:
        return {"error": f"Contract version {contract_version_id} not found"}

    analysis = _select_analysis(session, contract_version_id)

    # Run detection
    results = detect_relationships(session, contract_version, analysis)

    # Persist
    new_count = persist_detected_relationships(
        session,
        contract_version,
        results,
        analysis.id if analysis else None,
    )

    return {
        "contract_version_id": contract_version_id,
        "analysis_id": analysis.id if analysis else None,
        "total_detected": len(results),
        "new_persisted": new_count,
    }