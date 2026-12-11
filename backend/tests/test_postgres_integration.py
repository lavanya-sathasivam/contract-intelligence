import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Event
import uuid
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from fastapi.testclient import TestClient
from fastapi import HTTPException
from sqlalchemy import create_engine, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.clause_segmentation import CLAUSE_SEGMENTATION_RULESET_VERSION
from app.db.session import get_db
from app.dependencies import get_storage
from app.main import app
from app import routes as api_routes
from app.models import (
    ClauseAnalysisStatus,
    ClauseClassificationStatus,
    Contract,
    ContractClause,
    ContractClauseSourceSpan,
    ContractExtractionBlock,
    ContractStatus,
    ContractVersion,
    ContractVersionClauseAnalysis,
    ContractVersionExtraction,
    ContractVersionStructure,
    DocumentProcessingStatus,
    ExtractionBlockType,
    RiskAssessmentStatus,
)
from app.risk_service import create_risk_assessment
from app.storage import LocalDocumentStorage


def create_docx_bytes() -> bytes:
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
        )
        archive.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/'
            'wordprocessingml/2006/main"><w:body/></w:document>',
        )
    return buffer.getvalue()


def create_pdf_bytes() -> bytes:
    stream = b"BT /F1 12 Tf 72 720 Td (Postgres integration text) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n"
        + stream
        + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    document = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, content in enumerate(objects, start=1):
        offsets.append(len(document))
        document.extend(f"{index} 0 obj\n".encode("ascii") + content + b"\nendobj\n")
    xref_offset = len(document)
    document.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    document.extend(b"0000000000 65535 f \n")
    for offset in offsets:
        document.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    document.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n".encode("ascii")
    )
    return bytes(document)


PDF_BYTES = create_pdf_bytes()


@pytest.fixture
def postgres_api():
    if os.environ.get("RUN_POSTGRES_INTEGRATION") != "1":
        pytest.skip("Set RUN_POSTGRES_INTEGRATION=1 to run against local PostgreSQL.")

    env_file = Path(__file__).resolve().parents[1] / ".env"
    settings = Settings(_env_file=env_file)
    database_url = make_url(settings.database_url)
    allowed_hosts = {None, "localhost", "127.0.0.1", "::1", "postgres"}
    if database_url.get_backend_name() != "postgresql" or database_url.host not in allowed_hosts:
        pytest.fail("Integration tests require the configured local PostgreSQL database.")

    engine = create_engine(
        settings.database_url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 5},
    )
    connection = engine.connect()
    outer_transaction = connection.begin()
    factory = sessionmaker(
        bind=connection,
        class_=Session,
        autoflush=False,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )
    session = factory()
    storage_directory = tempfile.TemporaryDirectory(prefix="contract-intelligence-it-")
    storage = LocalDocumentStorage(Path(storage_directory.name) / "documents")
    client_name = f"Milestone 2 integration {uuid.uuid4()}"

    def override_db():
        yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_storage] = lambda: storage
    try:
        with TestClient(app) as test_client:
            yield test_client, storage.root, client_name
    finally:
        app.dependency_overrides.clear()
        session.close()
        if outer_transaction.is_active:
            outer_transaction.rollback()
        connection.close()
        try:
            with engine.connect() as verification_connection:
                remaining = verification_connection.scalar(
                    text("SELECT count(*) FROM clients WHERE name = :client_name"),
                    {"client_name": client_name},
                )
                if remaining != 0:
                    raise AssertionError("The isolated integration client was not rolled back.")
        finally:
            engine.dispose()
            storage_directory.cleanup()


@pytest.mark.postgres_integration
def test_postgres_client_contract_version_and_download_workflow(postgres_api):
    client, storage_root, client_name = postgres_api

    created_client = client.post("/api/clients", json={"name": client_name})
    assert created_client.status_code == 201
    client_id = created_client.json()["id"]
    assert client.get(f"/api/clients/{client_id}").json()["name"] == client_name

    contract = client.post(
        "/api/contracts",
        data={"title": "Integration Agreement", "status": "Draft", "client_id": client_id},
        files={"file": ("integration.pdf", PDF_BYTES, "application/pdf")},
    )
    assert contract.status_code == 201
    contract_id = contract.json()["id"]
    details = client.get(f"/api/contracts/{contract_id}")
    assert details.status_code == 200
    assert details.json()["client"]["id"] == client_id

    first_version = client.get(f"/api/contracts/{contract_id}/versions").json()[0]
    original_download = client.get(f"/api/contracts/{contract_id}/download")
    assert original_download.status_code == 200
    assert original_download.content == PDF_BYTES

    second_contents = create_docx_bytes()
    second_version = client.post(
        f"/api/contracts/{contract_id}/versions",
        files={"file": ("integration-v2.docx", second_contents, "application/octet-stream")},
    )
    assert second_version.status_code == 201
    versions = client.get(f"/api/contracts/{contract_id}/versions").json()
    assert [version["version_number"] for version in versions] == [1, 2]
    assert versions[0]["id"] == first_version["id"]
    processed_first = client.post(
        f"/api/contracts/{contract_id}/versions/{first_version['id']}/process"
    )
    assert processed_first.status_code == 200
    assert processed_first.json()["processing_status"] == "completed"
    extracted = client.get(
        f"/api/contracts/{contract_id}/versions/{first_version['id']}/extraction"
    )
    assert extracted.status_code == 200
    assert extracted.json()["blocks"][0]["text"].strip() == (
        "Postgres integration text"
    )
    structure = client.post(
        f"/api/contracts/{contract_id}/versions/{first_version['id']}/structure"
    )
    assert structure.status_code == 200
    assert structure.json()["status"] == "completed"
    assert structure.json()["source_extraction_id"] > 0
    assert structure.json()["elements"][0]["text"].strip() == (
        "Postgres integration text"
    )
    retrieved_structure = client.get(
        f"/api/contracts/{contract_id}/versions/{first_version['id']}/structure"
    )
    assert retrieved_structure.status_code == 200
    assert retrieved_structure.json() == structure.json()
    normalized = client.post(
        f"/api/contracts/{contract_id}/versions/{first_version['id']}/normalize"
    )
    assert normalized.status_code == 200
    assert normalized.json()["status"] == "completed"
    assert normalized.json()["source_structure_id"] is not None
    assert normalized.json()["blocks"][0]["source_structure_element_ids"]
    retrieved_normalization = client.get(
        f"/api/contracts/{contract_id}/versions/{first_version['id']}/normalization"
    )
    assert retrieved_normalization.status_code == 200
    assert retrieved_normalization.json() == normalized.json()
    quality = client.post(
        f"/api/contracts/{contract_id}/versions/{first_version['id']}/quality"
    )
    assert quality.status_code == 200
    assert quality.json()["status"] == "completed"
    assert quality.json()["quality_level"] == "warnings"
    assert client.get(
        f"/api/contracts/{contract_id}/versions/{first_version['id']}/quality"
    ).json() == quality.json()
    versions = client.get(f"/api/contracts/{contract_id}/versions").json()
    assert [version["processing_status"] for version in versions] == [
        "completed",
        "pending",
    ]

    original_again = client.get(f"/api/contracts/{contract_id}/download")
    previous_version = client.get(
        f"/api/contracts/{contract_id}/versions/{first_version['id']}/download"
    )
    current_version = client.get(
        f"/api/contracts/{contract_id}/versions/{second_version.json()['id']}/download"
    )
    assert original_again.status_code == previous_version.status_code == 200
    assert original_again.content == previous_version.content == PDF_BYTES
    assert current_version.status_code == 200
    assert current_version.content == second_contents
    assert len(list((storage_root / "contracts" / str(contract_id)).iterdir())) == 2


@pytest.mark.postgres_integration
def test_postgres_clause_provenance_ownership_and_history(postgres_api):
    client, _storage_root, client_name = postgres_api

    def upload_and_process(title: str):
        response = client.post(
            "/api/contracts",
            data={"title": title, "status": "Draft"},
            files={"file": ("agreement.pdf", PDF_BYTES, "application/pdf")},
        )
        assert response.status_code == 201, response.text
        contract_id = response.json()["id"]
        version = client.get(f"/api/contracts/{contract_id}/versions").json()[0]
        endpoint = f"/api/contracts/{contract_id}/versions/{version['id']}"
        processed = client.post(f"{endpoint}/process")
        assert processed.status_code == 200, processed.text
        return contract_id, version["id"], endpoint

    _other_contract_id, other_version_id, _other_endpoint = upload_and_process(
        f"{client_name} Foreign"
    )

    contract_id, version_id, endpoint = upload_and_process(f"{client_name} Owner")
    first_structure_response = client.post(f"{endpoint}/structure")
    assert first_structure_response.status_code == 200
    first_analysis_response = client.post(f"{endpoint}/clauses")
    assert first_analysis_response.status_code == 200
    first_analysis_id = first_analysis_response.json()["current_analysis"]["id"]
    assert first_analysis_response.json()["current_analysis"]["classification_ruleset_version"]
    assert first_analysis_response.json()["current_analysis"]["classified_at"]
    assert len(first_analysis_response.json()["analysis_history"]) == 1
    first_extraction_id = first_analysis_response.json()["source_extraction_id"]
    first_clause_id = first_analysis_response.json()["current_analysis"]["clauses"][0]["id"]
    first_review_url = f"{endpoint}/clauses/{first_clause_id}/reviews"
    first_review = client.post(
        first_review_url,
        json={"review_status": "reviewed", "corrected_text": "Reviewed in PostgreSQL."},
    )
    assert first_review.status_code == 200, first_review.text
    assert first_review.json()["history"][0]["corrections"]["corrected_text"] == "Reviewed in PostgreSQL."
    review_summary = client.get(
        f"{endpoint}/clauses/reviews", params={"analysis_id": first_analysis_id}
    )
    assert review_summary.status_code == 200
    assert review_summary.json()["is_current"] is True
    assert next(
        item for item in review_summary.json()["clauses"] if item["clause_id"] == first_clause_id
    )["review_status"] == "reviewed"
    # Create a second extraction and structure for the same version. Historical
    # analysis rows and their old structure provenance must remain intact.
    session = next(app.dependency_overrides[get_db]())
    owner_version = session.get(ContractVersion, version_id)
    owner_version.processing_status = DocumentProcessingStatus.FAILED
    owner_version.processing_error = "integration retry"
    session.commit()
    assert client.post(f"{endpoint}/process").status_code == 200
    assert client.get(f"{endpoint}/extraction").status_code == 200
    second_structure_response = client.post(f"{endpoint}/structure")
    assert second_structure_response.status_code == 200
    second_analysis_response = client.post(f"{endpoint}/clauses")
    assert second_analysis_response.status_code == 200
    second_analysis = second_analysis_response.json()["current_analysis"]
    assert second_analysis["source_extraction_id"] != first_extraction_id
    assert second_analysis_response.json()["analysis_history"][0]["status"] == "completed"
    assert second_analysis_response.json()["analysis_history"][1]["status"] == "superseded"
    first_structure_id = session.scalar(
        select(ContractVersionStructure.id).where(
            ContractVersionStructure.contract_version_id == version_id,
            ContractVersionStructure.source_extraction_id == first_extraction_id,
        )
    )
    second_structure_id = session.scalar(
        select(ContractVersionStructure.id).where(
            ContractVersionStructure.contract_version_id == version_id,
            ContractVersionStructure.source_extraction_id
            == second_analysis["source_extraction_id"],
        )
    )
    assert second_analysis["source_structure_id"] == second_structure_id

    first_analysis = session.get(ContractVersionClauseAnalysis, first_analysis_id)
    assert first_analysis.status is ClauseAnalysisStatus.SUPERSEDED
    assert first_analysis.source_structure_id == first_structure_id
    assert first_analysis.clauses[0].source_spans
    historical_review = client.get(first_review_url)
    assert historical_review.status_code == 200
    assert historical_review.json()["is_current"] is False
    assert historical_review.json()["corrections"]["corrected_text"] == "Reviewed in PostgreSQL."
    old_review_summary = client.get(
        f"{endpoint}/clauses/reviews", params={"analysis_id": first_analysis_id}
    )
    assert old_review_summary.status_code == 200
    assert old_review_summary.json()["is_current"] is False
    assert client.post(
        first_review_url,
        json={"review_status": "reviewed", "corrected_text": "Historical edits are blocked."},
    ).status_code == 409
    other_version = session.get(ContractVersion, other_version_id)
    foreign_extraction_id = other_version.current_extraction_id
    session.execute(
        update(ContractVersion)
        .where(ContractVersion.id == version_id)
        .values(current_extraction_id=foreign_extraction_id)
    )
    with pytest.raises(IntegrityError):
        session.execute(
            text(
                "SET CONSTRAINTS "
                "fk_contract_version_current_extraction_owner IMMEDIATE"
            )
        )
    session.rollback()
    readback = client.get(f"/api/contracts/{contract_id}/versions/{version_id}/extraction")
    assert readback.status_code == 200
    assert readback.json()["blocks"][0]["text"].strip() == "Postgres integration text"

    mismatched_analysis = ContractVersionClauseAnalysis(
        contract_version_id=version_id,
        source_extraction_id=second_analysis["source_extraction_id"],
        source_structure_id=first_structure_id,
        ruleset_version="negative-provenance-test",
        status=ClauseAnalysisStatus.PENDING,
        started_at=first_analysis.started_at,
    )
    session.add(mismatched_analysis)
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
    assert client.get(f"/api/contracts/{contract_id}/versions/{version_id}/clauses").json()[
        "current_analysis"
    ]["id"] == second_analysis["id"]


@pytest.mark.postgres_integration
def test_postgres_concurrent_analysis_requests_do_not_create_duplicate_runs(
    postgres_api, monkeypatch
):
    _client, _storage_root, _client_name = postgres_api
    database_url = Settings(_env_file=Path(__file__).resolve().parents[1] / ".env").database_url
    engine = create_engine(database_url, pool_size=3, max_overflow=0)
    factory = sessionmaker(engine, class_=Session, autoflush=False, expire_on_commit=False)
    now = datetime.now(UTC)
    with factory() as session:
        contract = Contract(title=f"Concurrency {uuid.uuid4()}", status=ContractStatus.DRAFT)
        version = ContractVersion(
            contract=contract,
            version_number=1,
            original_filename="agreement.pdf",
            storage_key=f"integration/{uuid.uuid4()}.pdf",
            content_type="application/pdf",
            file_size=1,
            sha256="0" * 64,
            processing_status=DocumentProcessingStatus.COMPLETED,
            processing_completed_at=now,
        )
        extraction = ContractVersionExtraction(extracted_at=now)
        extraction.blocks.append(
            ContractExtractionBlock(
                block_index=0,
                block_type=ExtractionBlockType.PAGE,
                page_number=1,
                text="1. PAYMENT\nFees are due within thirty days.",
            )
        )
        version.extractions.append(extraction)
        version.current_extraction = extraction
        session.add(contract)
        session.commit()
        contract_id, version_id = contract.id, version.id

    segmentation_entered = Event()
    release_segmentation = Event()
    original_segmenter = api_routes.identify_clause_segments

    def pause_first_request(*args, **kwargs):
        segmentation_entered.set()
        assert release_segmentation.wait(10), "Timed out waiting to release first analysis request."
        return original_segmenter(*args, **kwargs)

    monkeypatch.setattr(api_routes, "identify_clause_segments", pause_first_request)

    def start_analysis():
        with factory() as session:
            try:
                return api_routes.identify_contract_version_clauses(
                    contract_id, version_id, session, False
                )
            except HTTPException as error:
                return error.status_code

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            first_request = executor.submit(start_analysis)
            assert segmentation_entered.wait(10), "First analysis request did not start segmentation."
            second_result = executor.submit(start_analysis).result(timeout=10)
            assert second_result == 409
            release_segmentation.set()
            first_result = first_request.result(timeout=20)
        assert first_result.status.value == "completed"
        with factory() as session:
            analyses = list(
                session.scalars(
                    select(ContractVersionClauseAnalysis).where(
                        ContractVersionClauseAnalysis.contract_version_id == version_id
                    )
                ).all()
            )
            assert len(analyses) == 1
            assert analyses[0].status is ClauseAnalysisStatus.COMPLETED
    finally:
        release_segmentation.set()
        with factory() as session:
            version = session.get(ContractVersion, version_id)
            contract = session.get(Contract, contract_id)
            if version is not None:
                session.delete(version)
            if contract is not None:
                session.delete(contract)
            session.commit()
        engine.dispose()


@pytest.mark.postgres_integration
def test_postgres_risk_assessment_lifecycle_and_evidence(postgres_api):
    _client, _storage_root, _client_name = postgres_api
    session = next(app.dependency_overrides[get_db]())
    now = datetime.now(UTC)
    clause_text = (
        "Supplier shall indemnify and defend Customer against third-party claims."
    )
    contract = Contract(title=f"Risk integration {uuid.uuid4()}", status=ContractStatus.DRAFT)
    version = ContractVersion(
        contract=contract,
        version_number=1,
        original_filename="risk-agreement.pdf",
        storage_key=f"risk-integration/{uuid.uuid4()}.pdf",
        content_type="application/pdf",
        file_size=1,
        sha256="c" * 64,
    )
    extraction = ContractVersionExtraction(extracted_at=now - timedelta(hours=1))
    block = ContractExtractionBlock(
        block_index=0,
        block_type=ExtractionBlockType.PAGE,
        page_number=2,
        text=clause_text,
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
            start_char=0,
            end_char=len(clause_text),
        )
    )
    session.add(clause)
    session.commit()

    first = create_risk_assessment(session, contract.id, version.id)
    assert first.status is RiskAssessmentStatus.COMPLETED
    assert len(first.findings) == 1
    finding = first.findings[0]
    assert finding.rule_id == "RISK-INDEM-01"
    assert finding.rule_version == "1.0"
    assert finding.evidence
    for evidence in finding.evidence:
        assert evidence.excerpt == block.text[evidence.start_char:evidence.end_char]
        assert evidence.source_block_id == block.id
        assert evidence.page_number == 2
        assert evidence.source_clause_id is None

    rerun = create_risk_assessment(session, contract.id, version.id, explicit_rerun=True)
    session.refresh(first)
    assert rerun.id != first.id
    assert first.status is RiskAssessmentStatus.SUPERSEDED
    assert len(first.findings) == 1
    assert rerun.status is RiskAssessmentStatus.COMPLETED
    assert len(rerun.findings) == 1


@pytest.mark.postgres_integration
def test_postgres_risk_api_evidence_and_review_workflow(postgres_api):
    client, _storage_root, _client_name = postgres_api
    session = next(app.dependency_overrides[get_db]())
    now = datetime.now(UTC)
    prefix = "😀 "
    clause_text = (
        "Supplier shall defend and indemnify Customer from third-party claims."
    )
    block_text = prefix + clause_text
    contract = Contract(
        title=f"Risk API integration {uuid.uuid4()}", status=ContractStatus.DRAFT
    )
    version = ContractVersion(
        contract=contract,
        version_number=1,
        original_filename="risk-api-agreement.pdf",
        storage_key=f"risk-api-integration/{uuid.uuid4()}.pdf",
        content_type="application/pdf",
        file_size=1,
        sha256="d" * 64,
    )
    extraction = ContractVersionExtraction(extracted_at=now - timedelta(hours=1))
    block = ContractExtractionBlock(
        block_index=0,
        block_type=ExtractionBlockType.PAGE,
        page_number=3,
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
            start_char=len(prefix),
            end_char=len(block_text),
        )
    )
    session.add(clause)
    session.commit()

    endpoint = (
        f"/api/contracts/{contract.id}/versions/{version.id}/risk-assessments"
    )
    created = client.post(endpoint)
    assert created.status_code == 200, created.text
    assessment_id = created.json()["current_assessment_id"]
    assert created.json()["latest_attempt_status"] == "completed"
    assert created.json()["assessment_history"][0]["finding_count"] == 1

    findings_response = client.get(f"{endpoint}/{assessment_id}/findings")
    assert findings_response.status_code == 200, findings_response.text
    findings = findings_response.json()
    assert len(findings) == 1
    assert findings[0]["clause_number"] == "1"
    assert findings[0]["evidence"]
    for evidence in findings[0]["evidence"]:
        start = evidence["start_char"]
        end = evidence["end_char"]
        assert evidence["excerpt"] == block_text[start:end]
        assert end - start == len(evidence["excerpt"])
        assert evidence["page_number"] == 3
        assert evidence["source_block_id"] == block.id
        assert evidence["effective_clause_id"] == clause.id
        assert evidence["source_clause_id"] is None

    finding_id = findings[0]["id"]
    reviews_url = f"{endpoint}/{assessment_id}/findings/{finding_id}/reviews"
    review = client.post(
        reviews_url,
        json={
            "decision": "confirmed",
            "annotation": "Reviewed against the PostgreSQL source block.",
        },
    )
    assert review.status_code == 201, review.text
    assert review.json()["latest_decision"] == "confirmed"
    assert len(review.json()["history"]) == 1
    assert "reviewer" not in review.json()["history"][0]

    rerun = client.post(endpoint, params={"rerun": "true"})
    assert rerun.status_code == 200, rerun.text
    history = rerun.json()["assessment_history"]
    assert [item["id"] for item in history] == [
        rerun.json()["current_assessment_id"],
        assessment_id,
    ]
    assert history[0]["is_current"] is True
    assert history[1]["status"] == "superseded"
    assert history[1]["is_current"] is False

    historical = client.post(
        reviews_url, json={"decision": "dismissed"}
    )
    assert historical.status_code == 409
    assert historical.json()["detail"] == (
        "Historical risk assessments are read-only."
    )
    assert client.get(reviews_url).json()["latest_decision"] == "confirmed"
