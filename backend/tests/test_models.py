from datetime import date

from sqlalchemy import create_engine, event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.base import Base
from datetime import datetime, timezone

from app.models import (
    Category,
    Client,
    ClauseAnalysisStatus,
    ClauseClassificationStatus,
    Contract,
    ContractExtractionBlock,
    ContractClause,
    ContractClauseSourceSpan,
    ContractStatus,
    ContractVersion,
    ContractVersionClauseAnalysis,
    ContractVersionExtraction,
    ContractVersionStructure,
    ExtractionBlockType,
    StructureRecognitionStatus,
    Tag,
)


def create_session() -> Session:
    engine = create_engine("sqlite://")
    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")
    Base.metadata.create_all(engine)
    return Session(engine)


def test_contract_relationships_and_version_history_persist():
    with create_session() as session:
        client = Client(name="Example Client")
        category = Category(name="Services")
        tag = Tag(name="Renewal")
        contract = Contract(
            title="Services Agreement",
            client=client,
            effective_date=date(2026, 1, 1),
            expiration_date=date(2027, 1, 1),
            status=ContractStatus.ACTIVE,
            category=category,
            tags=[tag],
        )
        contract.versions.extend(
            [
                ContractVersion(
                    version_number=1,
                    original_filename="agreement.pdf",
                    storage_key="contracts/1/1.pdf",
                    content_type="application/pdf",
                    file_size=100,
                    sha256="a" * 64,
                ),
                ContractVersion(
                    version_number=2,
                    original_filename="agreement-v2.docx",
                    storage_key="contracts/1/2.docx",
                    content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    file_size=200,
                    sha256="b" * 64,
                ),
            ]
        )
        session.add(contract)
        session.commit()

        loaded = session.scalar(select(Contract).where(Contract.title == "Services Agreement"))
        assert loaded is not None
        assert loaded.client.name == "Example Client"
        assert loaded.category.name == "Services"
        assert [item.name for item in loaded.tags] == ["Renewal"]
        assert [item.version_number for item in loaded.versions] == [1, 2]
        assert loaded.status is ContractStatus.ACTIVE


def test_contract_versions_reject_duplicate_version_numbers():
    with create_session() as session:
        contract = Contract(title="Agreement", status=ContractStatus.DRAFT)
        session.add(contract)
        session.flush()
        common = {
            "contract_id": contract.id,
            "version_number": 1,
            "original_filename": "agreement.pdf",
            "content_type": "application/pdf",
            "file_size": 100,
            "sha256": "a" * 64,
        }
        session.add_all(
            [
                ContractVersion(storage_key="contracts/1/1a.pdf", **common),
                ContractVersion(storage_key="contracts/1/1b.pdf", **common),
            ]
        )
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
        else:
            raise AssertionError("Duplicate contract version numbers must be rejected.")


def _clause_analysis_fixture(session: Session):
    contract = Contract(title="Clause Agreement", status=ContractStatus.DRAFT)
    version = ContractVersion(
        version_number=1,
        original_filename="agreement.pdf",
        storage_key="contracts/clause/1.pdf",
        content_type="application/pdf",
        file_size=100,
        sha256="c" * 64,
    )
    contract.versions.append(version)
    extraction = ContractVersionExtraction()
    version.extractions.append(extraction)
    version.current_extraction = extraction
    block = ContractExtractionBlock(
        block_index=0, block_type=ExtractionBlockType.PAGE, page_number=1, text="A😀B clause text"
    )
    extraction.blocks.append(block)
    analysis = ContractVersionClauseAnalysis(
        version=version,
        source_extraction=extraction,
        ruleset_version="m1-test",
        status=ClauseAnalysisStatus.COMPLETED,
        started_at=datetime.now(timezone.utc),
    )
    session.add(contract)
    session.flush()
    return contract, version, extraction, block, analysis


def test_clause_analysis_supports_hierarchy_and_many_to_many_block_spans():
    with create_session() as session:
        _, version, extraction, block, analysis = _clause_analysis_fixture(session)
        parent = ContractClause(
            analysis=analysis, source_order=0, hierarchy_level=0, text="A😀B",
            boundary_confidence=0.8, uncertain=True,
            classification_status=ClauseClassificationStatus.UNCLASSIFIED,
        )
        child = ContractClause(
            analysis=analysis, parent=parent, source_order=1, hierarchy_level=1,
            text="clause", boundary_confidence=0.9, classification_confidence=0.6,
            category="payment", classification_status=ClauseClassificationStatus.CLASSIFIED,
        )
        parent.source_spans.extend([
            ContractClauseSourceSpan(analysis_id=analysis.id, source_extraction_id=extraction.id,
                                    source_block=block, span_order=0, start_char=0, end_char=3),
            ContractClauseSourceSpan(analysis_id=analysis.id, source_extraction_id=extraction.id,
                                    source_block=block, span_order=1, start_char=4, end_char=9),
        ])
        second_block = ContractExtractionBlock(
            block_index=1, block_type=ExtractionBlockType.PAGE, page_number=2, text="continued clause"
        )
        extraction.blocks.append(second_block)
        parent.source_spans.append(
            ContractClauseSourceSpan(analysis_id=analysis.id, source_extraction_id=extraction.id,
                                     source_block=second_block, span_order=2, start_char=0,
                                     end_char=10)
        )
        child.source_spans.append(
            ContractClauseSourceSpan(analysis_id=analysis.id, source_extraction_id=extraction.id,
                                     source_block=block, span_order=0, start_char=4, end_char=10)
        )
        session.add_all([parent, child])
        session.commit()
        session.refresh(analysis)
        assert analysis.version.id == version.id
        assert len(analysis.clauses) == 2
        assert analysis.clauses[1].parent_clause_id == analysis.clauses[0].id
        assert analysis.clauses[0].source_spans[0].end_char == 3
        assert analysis.clauses[0].source_spans[1].start_char == 4
        assert analysis.clauses[0].source_spans[2].source_block_id == second_block.id
        assert analysis.clauses[0].source_spans[0].page_number == 1


def test_clause_source_span_rejects_invalid_offsets_and_preserves_optional_docx_page():
    with create_session() as session:
        _, _, extraction, block, analysis = _clause_analysis_fixture(session)
        clause = ContractClause(
            analysis=analysis, source_order=0, text="text", boundary_confidence=1,
            classification_status=ClauseClassificationStatus.UNCLASSIFIED,
        )
        session.add(clause)
        session.flush()
        block.page_number = None  # DOCX block has no page number in extraction.
        session.add(ContractClauseSourceSpan(
            clause=clause, analysis_id=analysis.id, source_extraction_id=extraction.id,
            source_block=block, span_order=0, start_char=0, end_char=2,
        ))
        session.commit()
        assert clause.source_spans[0].page_number is None

        session.add(ContractClauseSourceSpan(
            clause=clause, analysis_id=analysis.id, source_extraction_id=extraction.id,
            source_block=block, span_order=1, start_char=-1, end_char=2,
        ))
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
        else:
            raise AssertionError("Negative source offsets must be rejected.")


def test_clause_analysis_rejects_cross_version_extraction():
    with create_session() as session:
        contract = Contract(title="Other Agreement", status=ContractStatus.DRAFT)
        other_contract = Contract(title="Source Agreement", status=ContractStatus.DRAFT)
        version = ContractVersion(version_number=1, original_filename="other.pdf", storage_key="other/1.pdf", content_type="application/pdf", file_size=100, sha256="d" * 64)
        source_version = ContractVersion(version_number=1, original_filename="source.pdf", storage_key="source/1.pdf", content_type="application/pdf", file_size=100, sha256="e" * 64)
        contract.versions.append(version)
        other_contract.versions.append(source_version)
        extraction = ContractVersionExtraction()
        source_version.extractions.append(extraction)
        source_version.current_extraction = extraction
        session.add_all([contract, other_contract])
        session.flush()
        analysis = ContractVersionClauseAnalysis(
            contract_version_id=version.id, source_extraction_id=extraction.id,
            ruleset_version="m1-test", status=ClauseAnalysisStatus.PENDING,
            started_at=datetime.now(timezone.utc),
        )
        session.add(analysis)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
        else:
            raise AssertionError("An analysis must not reference another version's extraction.")


def test_current_extraction_rejects_another_versions_extraction():
    with create_session() as session:
        first_contract = Contract(title="Pointer Owner", status=ContractStatus.DRAFT)
        second_contract = Contract(title="Foreign Extraction Owner", status=ContractStatus.DRAFT)
        first_version = ContractVersion(
            version_number=1, original_filename="first.pdf", storage_key="pointer/1.pdf",
            content_type="application/pdf", file_size=100, sha256="1" * 64,
        )
        second_version = ContractVersion(
            version_number=1, original_filename="second.pdf", storage_key="pointer/2.pdf",
            content_type="application/pdf", file_size=100, sha256="2" * 64,
        )
        first_contract.versions.append(first_version)
        second_contract.versions.append(second_version)
        first_extraction = ContractVersionExtraction(extracted_at=datetime.now(timezone.utc))
        second_extraction = ContractVersionExtraction(extracted_at=datetime.now(timezone.utc))
        first_version.extractions.append(first_extraction)
        second_version.extractions.append(second_extraction)
        first_version.current_extraction = first_extraction
        second_version.current_extraction = second_extraction
        session.add_all([first_contract, second_contract])
        session.commit()

        first_version.current_extraction_id = second_extraction.id
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
        else:
            raise AssertionError("A version must not point to another version's extraction.")


def test_clause_analysis_rejects_structure_from_another_extraction_of_same_version():
    with create_session() as session:
        _, version, first_extraction, _, _ = _clause_analysis_fixture(session)
        second_extraction = ContractVersionExtraction(
            contract_version_id=version.id,
            extracted_at=datetime.now(timezone.utc),
        )
        session.add(second_extraction)
        session.flush()
        structure = ContractVersionStructure(
            contract_version_id=version.id,
            source_extraction_id=first_extraction.id,
            status=StructureRecognitionStatus.COMPLETED,
            started_at=datetime.now(timezone.utc),
        )
        session.add(structure)
        session.flush()
        analysis = ContractVersionClauseAnalysis(
            contract_version_id=version.id,
            source_extraction_id=second_extraction.id,
            source_structure_id=structure.id,
            ruleset_version="m1-test",
            status=ClauseAnalysisStatus.PENDING,
            started_at=datetime.now(timezone.utc),
        )
        session.add(analysis)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
        else:
            raise AssertionError("Structure provenance must match analysis extraction.")


def test_clause_span_schema_uses_unicode_code_points_and_rejects_out_of_bounds():
    from pydantic import ValidationError
    from app.schemas import ContractClauseSourceSpanInput

    span = ContractClauseSourceSpanInput(
        source_block_id=1, span_order=0, start_char=0, end_char=3
    )
    assert span.validate_original_text("A😀B") is span
    try:
        span.validate_original_text("A😀")
    except ValueError:
        pass
    else:
        raise AssertionError("Offsets beyond the original text must be rejected.")
    try:
        ContractClauseSourceSpanInput(source_block_id=1, span_order=0, start_char=2, end_char=2)
    except ValidationError:
        pass
    else:
        raise AssertionError("Empty half-open source ranges must be rejected.")
