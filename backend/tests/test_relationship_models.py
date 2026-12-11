"""Focused tests for the Phase 5 Relationship Taxonomy and Data Model (M1)."""

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models import (
    Contract,
    ContractVersion,
    ContractClause,
    ContractClauseSourceSpan,
    ContractExtractionBlock,
    ContractVersionClauseAnalysis,
    ContractVersionExtraction,
    ContractRelationship,
    ExtractionBlockType,
    RelationshipType,
    ValidationStatus,
    ClauseAnalysisStatus,
)


def create_session() -> Session:
    engine = create_engine("sqlite://")
    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")
    Base.metadata.create_all(engine)
    return Session(engine)


def _clause_analysis_fixture(session: Session) -> tuple:
    """Create a minimal contract with one version, extraction, block, and analysis."""
    contract = Contract(title="Clause Agreement", status="Draft")
    session.add(contract)
    session.flush()

    version = ContractVersion(
        version_number=1,
        original_filename="agreement.pdf",
        storage_key="contracts/clause/1.pdf",
        content_type="application/pdf",
        file_size=100,
        sha256="c" * 64,
        contract_id=contract.id,
    )
    session.add(version)
    session.flush()

    extraction = ContractVersionExtraction(contract_version_id=version.id)
    version.extractions.append(extraction)
    version.current_extraction_id = extraction.id

    block = ContractExtractionBlock(
        block_index=0,
        block_type=ExtractionBlockType.PAGE,
        page_number=1,
        text="A😀B clause text",
    )
    extraction.blocks.append(block)
    session.flush()

    analysis = ContractVersionClauseAnalysis(
        contract_version_id=version.id,
        source_extraction_id=extraction.id,
        ruleset_version="m1-test",
        status=ClauseAnalysisStatus.COMPLETED,
        started_at=datetime.now(timezone.utc),
    )
    session.add(analysis)
    session.flush()

    # Set contract_version_id on clauses from the analysis, as migration 0013 does
    parent = ContractClause(
        analysis_id=analysis.id,
        contract_version_id=version.id,  # <-- ensures version ownership
        source_order=0,
        hierarchy_level=0,
        text="Parent clause",
        boundary_confidence=0.8,
        uncertain=False,
        classification_status="unclassified",
    )
    session.add(parent)
    session.flush()
    child = ContractClause(
        analysis_id=analysis.id,
        contract_version_id=version.id,  # <-- ensures version ownership
        parent_clause_id=parent.id,
        source_order=1,
        hierarchy_level=1,
        text="Child clause",
        boundary_confidence=0.9,
        classification_confidence=0.6,
        category="payment",
        classification_status="classified",
    )
    session.add(child)
    session.commit()
    session.refresh(analysis)
    return contract, version, extraction, block, analysis, parent, child


def _contract_with_clause(
    session: Session,
    *,
    title: str,
    storage_slug: str,
    version_number: int = 1,
    clause_text: str,
    contract: Contract | None = None,
) -> tuple[Contract, ContractVersion, ContractVersionClauseAnalysis, ContractClause]:
    """Create one version/analysis/clause chain for ownership tests."""
    if contract is None:
        contract = Contract(title=title, status="Draft")
        session.add(contract)
        session.flush()

    version = ContractVersion(
        version_number=version_number,
        original_filename=f"{storage_slug}.pdf",
        storage_key=f"{storage_slug}/{version_number}.pdf",
        content_type="application/pdf",
        file_size=100,
        sha256="d" * 64,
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
        ruleset_version="m1-test",
        status=ClauseAnalysisStatus.COMPLETED,
        started_at=datetime.now(timezone.utc),
    )
    session.add(analysis)
    session.flush()

    clause = ContractClause(
        analysis_id=analysis.id,
        contract_version_id=version.id,
        source_order=0,
        hierarchy_level=0,
        text=clause_text,
        boundary_confidence=1.0,
        classification_status="unclassified",
    )
    session.add(clause)
    session.commit()
    return contract, version, analysis, clause


def test_relationship_model_creation():
    """Test that a ContractRelationship can be created and persisted."""
    with create_session() as session:
        contract, version, extraction, block, analysis, parent, child = _clause_analysis_fixture(session)

        rel = ContractRelationship(
            contract_version_id=version.id,
            source_clause_id=parent.id,
            target_clause_id=child.id,
            relationship_type="clause-to-clause",
            evidence_ref="span-001",
            confidence=0.95,
            validation_status="pending",
        )
        session.add(rel)
        session.commit()

        loaded = session.scalar(
            select(ContractRelationship).where(ContractRelationship.id == rel.id)
        )
        assert loaded is not None
        assert loaded.source_clause_id == parent.id
        assert loaded.target_clause_id == child.id
        assert loaded.relationship_type == "clause-to-clause"
        assert loaded.evidence_ref == "span-001"
        assert loaded.confidence == 0.95
        assert loaded.validation_status == "pending"
        assert loaded.contract_version_id == version.id


def test_relationship_type_enum():
    """Test that all RelationshipType values are valid and recognized."""
    with create_session() as session:
        # Verify the enum values
        expected = [
            "clause-to-clause",
            "clause-to-obligation",
            "clause-to-condition",
            "clause-to-consequence",
            "dependency",
            "reference",
            "exception",
            "amendment",
        ]
        for rt in expected:
            # Just verify the enum can be instantiated
            et = RelationshipType(rt)
            assert et.value == rt

        # Test invalid type raises
        try:
            RelationshipType("invalid-type")
            assert False, "Should have raised ValueError"
        except ValueError:
            pass


def test_relationship_source_not_target():
    """Test that source and target clauses must be different."""
    with create_session() as session:
        contract, version, extraction, block, analysis, parent, child = _clause_analysis_fixture(session)

        rel = ContractRelationship(
            contract_version_id=version.id,
            source_clause_id=parent.id,
            target_clause_id=parent.id,  # Same clause - should be rejected
            relationship_type="clause-to-clause",
            validation_status="pending",
        )
        session.add(rel)
        try:
            session.commit()
            assert False, "Expected IntegrityError for source == target"
        except IntegrityError:
            session.rollback()


def test_relationship_confidence_range():
    """Test that confidence must be between 0 and 1 inclusive, or NULL."""
    with create_session() as session:
        contract, version, extraction, block, analysis, parent, child = _clause_analysis_fixture(session)

        # Use distinct relationship types so the unique constraint does not
        # mask the confidence CHECK constraint under test.
        for confidence, relationship_type in [
            (None, "clause-to-clause"),
            (0.0, "clause-to-obligation"),
            (1.0, "clause-to-condition"),
        ]:
            session.add(
                ContractRelationship(
                    contract_version_id=version.id,
                    source_clause_id=parent.id,
                    target_clause_id=child.id,
                    relationship_type=relationship_type,
                    confidence=confidence,
                    validation_status="pending",
                )
            )
            session.commit()

        for confidence, relationship_type in [
            (-0.1, "clause-to-consequence"),
            (1.5, "dependency"),
        ]:
            session.add(
                ContractRelationship(
                    contract_version_id=version.id,
                    source_clause_id=parent.id,
                    target_clause_id=child.id,
                    relationship_type=relationship_type,
                    confidence=confidence,
                    validation_status="pending",
                )
            )
            with pytest.raises(IntegrityError):
                session.commit()
            session.rollback()


def test_relationship_validation_status():
    """Test that validation_status must be one of the allowed values."""
    with create_session() as session:
        contract, version, extraction, block, analysis, parent, child = _clause_analysis_fixture(session)

        # Test each valid status individually with distinct clause combos
        valid_statuses = [
            ("pending", "clause-to-clause", parent.id, child.id),
            ("validated", "clause-to-obligation", child.id, parent.id),
            ("invalidated", "clause-to-condition", parent.id, child.id),
            ("reviewed", "clause-to-consequence", child.id, parent.id),
        ]
        for vs, rt, src, tgt in valid_statuses:
            rel = ContractRelationship(
                contract_version_id=version.id,
                source_clause_id=src,
                target_clause_id=tgt,
                relationship_type=rt,
                validation_status=vs,
            )
            session.add(rel)
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
                assert False, f"Unexpected IntegrityError for valid status {vs}"
        
        # Invalid status
        rel = ContractRelationship(
            contract_version_id=version.id,
            source_clause_id=parent.id,
            target_clause_id=child.id,
            relationship_type="clause-to-clause",
            validation_status="unknown",
        )
        session.add(rel)
        try:
            session.commit()
            assert False, "Expected IntegrityError for invalid validation_status"
        except IntegrityError:
            session.rollback()


def test_relationship_cross_contract_prevention():
    """A relationship cannot target a clause from another contract."""
    with create_session() as session:
        _, version_a, _, clause_a = _contract_with_clause(
            session,
            title="Contract A",
            storage_slug="contract-a",
            clause_text="Clause A",
        )
        _, _, _, clause_b = _contract_with_clause(
            session,
            title="Contract B",
            storage_slug="contract-b",
            clause_text="Clause B",
        )

        rel = ContractRelationship(
            contract_version_id=version_a.id,
            source_clause_id=clause_a.id,
            target_clause_id=clause_b.id,
            relationship_type="clause-to-clause",
            validation_status="pending",
        )
        session.add(rel)
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()


def test_relationship_cross_version_prevention():
    """A relationship cannot target another version of the same contract."""
    with create_session() as session:
        _, version_v1, _, clause_v1 = _contract_with_clause(
            session,
            title="Versioned Agreement",
            storage_slug="versioned-v1",
            version_number=1,
            clause_text="Version one clause",
        )
        contract = session.get(Contract, version_v1.contract_id)
        _, version_v2, _, clause_v2 = _contract_with_clause(
            session,
            title="Versioned Agreement",
            storage_slug="versioned-v2",
            version_number=2,
            clause_text="Version two clause",
            contract=contract,
        )

        rel = ContractRelationship(
            contract_version_id=version_v1.id,
            source_clause_id=clause_v1.id,
            target_clause_id=clause_v2.id,
            relationship_type="clause-to-clause",
            validation_status="pending",
        )
        session.add(rel)
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

        # The same-version pair remains valid.
        clause_v1_second = ContractClause(
            analysis_id=clause_v1.analysis_id,
            contract_version_id=version_v1.id,
            source_order=1,
            hierarchy_level=0,
            text="Another version one clause",
            boundary_confidence=1.0,
            classification_status="unclassified",
        )
        session.add(clause_v1_second)
        session.flush()

        valid = ContractRelationship(
            contract_version_id=version_v1.id,
            source_clause_id=clause_v1.id,
            target_clause_id=clause_v1_second.id,
            relationship_type="clause-to-clause",
            validation_status="pending",
        )
        session.add(valid)
        session.commit()


def test_relationship_analysis_must_belong_to_contract_version():
    """analysis_id must point at the relationship's contract version."""
    with create_session() as session:
        _, version_a, _, clause_a = _contract_with_clause(
            session,
            title="Analysis Agreement A",
            storage_slug="analysis-a",
            clause_text="Clause A",
        )
        _, _, analysis_b, _ = _contract_with_clause(
            session,
            title="Analysis Agreement B",
            storage_slug="analysis-b",
            clause_text="Clause B",
        )

        # Need a second clause in version A to avoid source == target.
        clause_a2 = ContractClause(
            analysis_id=clause_a.analysis_id,
            contract_version_id=version_a.id,
            source_order=1,
            hierarchy_level=0,
            text="Clause A2",
            boundary_confidence=1.0,
            classification_status="unclassified",
        )
        session.add(clause_a2)
        session.flush()

        rel = ContractRelationship(
            contract_version_id=version_a.id,
            source_clause_id=clause_a.id,
            target_clause_id=clause_a2.id,
            analysis_id=analysis_b.id,
            relationship_type="clause-to-clause",
            validation_status="pending",
        )
        session.add(rel)
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()


def test_relationship_evidence_ref():
    """Test evidence_ref and source_span_id provenance."""
    with create_session() as session:
        contract, version, extraction, block, analysis, parent, child = _clause_analysis_fixture(session)

        # Test with evidence_ref only (first clause pair)
        rel1 = ContractRelationship(
            contract_version_id=version.id,
            source_clause_id=parent.id,
            target_clause_id=child.id,
            relationship_type="clause-to-clause",
            evidence_ref="extraction-block-001",
            validation_status="pending",
        )
        session.add(rel1)

        # Test with source_span_id only (different clause pair)
        span = ContractClauseSourceSpan(
            clause_id=child.id,
            analysis_id=analysis.id,
            source_extraction_id=extraction.id,
            source_block_id=block.id,
            span_order=0,
            start_char=0,
            end_char=5,
        )
        session.add(span)
        session.flush()

        rel2 = ContractRelationship(
            contract_version_id=version.id,
            source_clause_id=child.id,
            target_clause_id=parent.id,
            analysis_id=analysis.id,
            relationship_type="clause-to-clause",
            source_span_id=span.id,
            evidence_ref=None,
            validation_status="pending",
        )
        session.add(rel2)

        session.commit()

        loaded = session.scalar(
            select(ContractRelationship).where(ContractRelationship.id == rel1.id)
        )
        assert loaded.evidence_ref == "extraction-block-001"
        assert loaded.source_span_id is None

        loaded2 = session.scalar(
            select(ContractRelationship).where(ContractRelationship.id == rel2.id)
        )
        assert loaded2.evidence_ref is None
        assert loaded2.source_span_id == span.id


def test_relationship_evidence_must_belong_to_source_clause():
    """A source span from another clause cannot be used as evidence."""
    with create_session() as session:
        contract, version, extraction, block, analysis, parent, child = _clause_analysis_fixture(session)

        # The span belongs to the parent, but the relationship's source is the child.
        span = ContractClauseSourceSpan(
            clause_id=parent.id,
            analysis_id=analysis.id,
            source_extraction_id=extraction.id,
            source_block_id=block.id,
            span_order=0,
            start_char=0,
            end_char=5,
        )
        session.add(span)
        session.flush()

        rel = ContractRelationship(
            contract_version_id=version.id,
            source_clause_id=child.id,
            target_clause_id=parent.id,
            relationship_type="clause-to-clause",
            source_span_id=span.id,
            validation_status="pending",
        )
        session.add(rel)
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()


def test_relationship_ownership_through_contract_version():
    """Test that relationships are owned by contract version."""
    with create_session() as session:
        contract, version, extraction, block, analysis, parent, child = _clause_analysis_fixture(session)

        rel = ContractRelationship(
            contract_version_id=version.id,
            source_clause_id=parent.id,
            target_clause_id=child.id,
            relationship_type="clause-to-clause",
            validation_status="pending",
        )
        session.add(rel)
        session.commit()

        # Verify relationship is linked to correct version
        loaded = session.scalar(
            select(ContractRelationship).where(ContractRelationship.id == rel.id)
        )
        assert loaded.contract_version == version
        assert loaded.contract_version_id == version.id


def test_relationship_type_constraint():
    """Test that only valid RelationshipType values are accepted."""
    with create_session() as session:
        contract, version, extraction, block, analysis, parent, child = _clause_analysis_fixture(session)

        # Valid types
        valid_types = [
            "clause-to-clause",
            "clause-to-obligation",
            "clause-to-condition",
            "clause-to-consequence",
            "dependency",
            "reference",
            "exception",
            "amendment",
        ]

        for rt in valid_types:
            rel = ContractRelationship(
                contract_version_id=version.id,
                source_clause_id=parent.id,
                target_clause_id=child.id,
                relationship_type=rt,
                validation_status="pending",
            )
            session.add(rel)
        session.commit()

        # Invalid type
        rel = ContractRelationship(
            contract_version_id=version.id,
            source_clause_id=parent.id,
            target_clause_id=child.id,
            relationship_type="invalid-type",
            validation_status="pending",
        )
        session.add(rel)
        try:
            session.commit()
            assert False, "Expected IntegrityError for invalid relationship_type"
        except IntegrityError:
            session.rollback()


def test_relationship_directed():
    """Test that relationships are directed (source->target order matters)."""
    with create_session() as session:
        contract, version, extraction, block, analysis, parent, child = _clause_analysis_fixture(session)

        rel_src_to_tgt = ContractRelationship(
            contract_version_id=version.id,
            source_clause_id=parent.id,
            target_clause_id=child.id,
            relationship_type="clause-to-clause",
            validation_status="pending",
        )
        rel_tgt_to_src = ContractRelationship(
            contract_version_id=version.id,
            source_clause_id=child.id,
            target_clause_id=parent.id,
            relationship_type="clause-to-clause",
            validation_status="pending",
        )
        session.add_all([rel_src_to_tgt, rel_tgt_to_src])
        session.commit()

        loaded = session.scalars(
            select(ContractRelationship).where(
                ContractRelationship.contract_version_id == version.id
            )
        ).all()
        assert len(loaded) == 2
        # Verify both directions exist
        dirs = {(r.source_clause_id, r.target_clause_id) for r in loaded}
        assert (parent.id, child.id) in dirs
        assert (child.id, parent.id) in dirs