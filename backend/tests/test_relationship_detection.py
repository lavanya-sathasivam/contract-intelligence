"""Tests for the Phase 5 M2 deterministic relationship detection engine."""

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models import (
    ClauseAnalysisStatus,
    Contract,
    ContractClause,
    ContractClauseSourceSpan,
    ContractExtractionBlock,
    ContractRelationship,
    ContractVersion,
    ContractVersionClauseAnalysis,
    ContractVersionExtraction,
    RelationshipType,
)
from app.relationship_detection import (
    SUPPORTED_TYPES,
    detect_relationships,
    persist_detected_relationships,
    run_detection_for_version,
)


NOW = datetime.now(timezone.utc)


def create_session() -> Session:
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    return Session(engine)


def _seed(
    session: Session,
    clauses: list[tuple[str, str | None]],
    *,
    storage_key: str = "detection/1.pdf",
    with_spans: bool = False,
) -> tuple[ContractVersion, ContractVersionClauseAnalysis, list[ContractClause]]:
    contract = Contract(title="Detection Agreement", status="Draft")
    session.add(contract)
    session.flush()

    version = ContractVersion(
        version_number=1,
        original_filename="agreement.pdf",
        storage_key=storage_key,
        content_type="application/pdf",
        file_size=100,
        sha256="e" * 64,
        contract_id=contract.id,
    )
    session.add(version)
    session.flush()

    extraction = ContractVersionExtraction(contract_version_id=version.id)
    session.add(extraction)
    session.flush()

    analysis = ContractVersionClauseAnalysis(
        contract_version_id=version.id,
        source_extraction_id=extraction.id,
        ruleset_version="m2-test",
        status=ClauseAnalysisStatus.COMPLETED,
        started_at=NOW,
    )
    session.add(analysis)
    session.flush()

    models = []
    for index, (text, clause_number) in enumerate(clauses):
        clause = ContractClause(
            analysis_id=analysis.id,
            contract_version_id=version.id,
            source_order=index,
            clause_number=clause_number,
            text=text,
            boundary_confidence=1.0,
            classification_status="unclassified",
        )
        session.add(clause)
        models.append(clause)
    session.flush()

    if with_spans:
        block = ContractExtractionBlock(
            extraction_id=extraction.id,
            block_index=0,
            block_type="paragraph",
            page_number=1,
            text=" ".join(text for text, _ in clauses),
        )
        session.add(block)
        session.flush()
        for clause in models:
            session.add(
                ContractClauseSourceSpan(
                    clause_id=clause.id,
                    analysis_id=analysis.id,
                    source_extraction_id=extraction.id,
                    source_block_id=block.id,
                    span_order=0,
                    start_char=0,
                    end_char=min(1, len(clause.text)),
                )
            )

    session.commit()
    return version, analysis, models


def test_supported_types_match_the_m1_taxonomy():
    assert SUPPORTED_TYPES == {item.value for item in RelationshipType}


@pytest.mark.parametrize(
    ("clauses", "expected_type"),
    [
        (
            [
                ("This agreement requires that the goods conform to specification.", None),
                ("Goods must meet the specification.", None),
            ],
            "dependency",
        ),
        (
            [
                ("If the payment is late then the supplier may suspend service.", None),
                ("Payment must be made within thirty days.", None),
            ],
            "clause-to-condition",
        ),
        (
            [
                (
                    "The supplier may suspend service except where payment has been made.",
                    None,
                ),
                ("Payment is due within thirty days.", None),
            ],
            "exception",
        ),
        (
            [
                ("This amendment changes the payment schedule.", None),
                ("Payment is due monthly.", None),
            ],
            "amendment",
        ),
        (
            [
                ("Supplier must deliver the goods.", None),
                ("Goods are described in the order.", None),
            ],
            "clause-to-obligation",
        ),
        (
            [
                (
                    "If payment is late, consequently the supplier may suspend service.",
                    None,
                ),
                ("Payment is due within thirty days.", None),
            ],
            "clause-to-consequence",
        ),
        (
            [
                ("This section refers to the payment terms.", None),
                ("Payment terms are set out in the schedule.", None),
            ],
            "reference",
        ),
    ],
)
def test_detects_supported_relationship_patterns(clauses, expected_type):
    with create_session() as session:
        version, analysis, seeded_clauses = _seed(session, clauses)
        detected = detect_relationships(session, version, analysis)

        matches = [
            item for item in detected if item.relationship_type == expected_type
        ]
        assert matches
        assert all(
            (item.source_clause_id, item.target_clause_id)
            == (seeded_clauses[0].id, seeded_clauses[1].id)
            for item in matches
        )
        assert all(item.relationship_type in SUPPORTED_TYPES for item in detected)
        assert all(
            item.direction in {"forward", "backward"} for item in detected
        )
        order = {clause.id: clause.source_order for clause in seeded_clauses}
        assert all(
            item.direction
            == (
                "forward"
                if order[item.target_clause_id] > order[item.source_clause_id]
                else "backward"
            )
            for item in detected
        )
        assert all(
            item.confidence is None or 0.0 <= item.confidence <= 1.0
            for item in detected
        )
        assert all(item.explanation for item in detected)
        assert all(item.detection_provenance for item in detected)


def test_detects_numbered_and_relative_cross_references():
    with create_session() as session:
        version, analysis, _ = _seed(
            session,
            [
                ("See Clause 2 for the interest terms.", "1"),
                ("Late payment incurs interest.", "2"),
            ],
        )
        numbered = detect_relationships(session, version, analysis)
        numbered_links = [
            item
            for item in numbered
            if item.detection_provenance == "explicit_cross_reference"
            and item.relationship_type == "clause-to-clause"
        ]
        assert numbered_links
        assert all(item.direction == "forward" for item in numbered_links)

    with create_session() as session:
        version, analysis, seeded = _seed(
            session,
            [
                ("Payment is described below.", None),
                ("Late payment incurs interest.", None),
                ("The terms described above govern.", None),
            ],
            storage_key="detection/relative.pdf",
        )
        relative = [
            item
            for item in detect_relationships(session, version, analysis)
            if item.detection_provenance == "relative_cross_reference"
        ]
        assert {
            (item.source_clause_id, item.target_clause_id, item.direction)
            for item in relative
        } == {
            (seeded[0].id, seeded[1].id, "forward"),
            (seeded[2].id, seeded[1].id, "backward"),
        }


def test_detection_attaches_owned_source_span_evidence():
    with create_session() as session:
        version, analysis, clauses = _seed(
            session,
            [
                (
                    "The supplier may suspend service except where payment has been made.",
                    None,
                ),
                ("Payment is due within thirty days.", None),
            ],
            storage_key="detection/evidence.pdf",
            with_spans=True,
        )
        detected = detect_relationships(session, version, analysis)
        evidence = [
            item for item in detected if item.relationship_type == "exception"
        ]
        assert evidence

        span = session.get(ContractClauseSourceSpan, evidence[0].source_span_id)
        assert span is not None
        assert span.clause_id == evidence[0].source_clause_id
        assert evidence[0].evidence_ref and "span:" in evidence[0].evidence_ref

        persist_detected_relationships(session, version, evidence, analysis.id)
        stored = session.scalars(
            select(ContractRelationship).where(
                ContractRelationship.contract_version_id == version.id,
                ContractRelationship.relationship_type == "exception",
            )
        ).all()
        assert len(stored) == 1
        assert stored[0].source_span_id == span.id
        assert stored[0].direction == evidence[0].direction
        assert (
            stored[0].detection_provenance
            == evidence[0].detection_provenance
        )


def test_persistence_is_version_scoped_and_idempotent():
    with create_session() as session:
        version, analysis, _ = _seed(
            session,
            [
                ("Supplier must deliver the goods.", None),
                ("Goods are described in the order.", None),
            ],
        )
        detected = detect_relationships(session, version, analysis)
        assert detected

        persisted = persist_detected_relationships(
            session, version, detected, analysis.id
        )
        assert persisted == len(detected)

        stored = session.scalars(
            select(ContractRelationship).where(
                ContractRelationship.contract_version_id == version.id
            )
        ).all()
        assert len(stored) == persisted
        assert all(row.analysis_id == analysis.id for row in stored)
        assert all(row.validation_status == "pending" for row in stored)
        assert all(row.direction in {"forward", "backward"} for row in stored)
        assert all(row.detection_provenance for row in stored)

        # A second run must not create duplicates.
        again = detect_relationships(session, version, analysis)
        assert persist_detected_relationships(
            session, version, again, analysis.id
        ) == 0


def test_run_detection_for_version_uses_latest_completed_analysis():
    with create_session() as session:
        version, analysis, _ = _seed(
            session,
            [
                ("Supplier must deliver the goods.", None),
                ("Goods are described in the order.", None),
            ],
        )

        summary = run_detection_for_version(session, version.id)

        assert summary["analysis_id"] == analysis.id
        assert summary["total_detected"] > 0
        assert summary["new_persisted"] == summary["total_detected"]
        assert (
            session.scalar(
                select(ContractRelationship).where(
                    ContractRelationship.contract_version_id == version.id
                )
            )
            is not None
        )


def test_empty_version_returns_no_results_without_creating_an_analysis():
    with create_session() as session:
        contract = Contract(title="Empty Agreement", status="Draft")
        session.add(contract)
        session.flush()
        version = ContractVersion(
            version_number=1,
            original_filename="empty.pdf",
            storage_key="detection/empty.pdf",
            content_type="application/pdf",
            file_size=100,
            sha256="f" * 64,
            contract_id=contract.id,
        )
        session.add(version)
        session.commit()

        assert detect_relationships(session, version) == []
        assert session.scalar(
            select(ContractVersionClauseAnalysis).where(
                ContractVersionClauseAnalysis.contract_version_id == version.id
            )
        ) is None


def test_analysis_must_belong_to_the_supplied_version():
    with create_session() as session:
        version_a, _, _ = _seed(
            session,
            [("Clause A", None), ("Clause A2", None)],
            storage_key="detection/a.pdf",
        )
        _, analysis_b, _ = _seed(
            session,
            [("Clause B", None), ("Clause B2", None)],
            storage_key="detection/b.pdf",
        )

        with pytest.raises(ValueError, match="does not belong"):
            detect_relationships(session, version_a, analysis_b)
