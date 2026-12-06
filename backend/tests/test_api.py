from datetime import date
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from sqlalchemy import create_engine, delete, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import get_db
from app.dependencies import get_storage
from app.main import app
from app import routes as api_routes
from app.clause_segmentation import ClauseSegment, ClauseSourceSpan
from app.models import (
    Category,
    Client,
    Contract,
    ContractClause,
    ContractClauseReviewEvent,
    ContractStatus,
    ContractExtractionBlock,
    ContractNormalizedBlock,
    ContractQualityWarning,
    ContractStructureElement,
    ContractVersion,
    ContractVersionClauseAnalysis,
    ClauseAnalysisStatus,
    ContractVersionExtraction,
    ContractVersionNormalization,
    ContractVersionQualityAssessment,
    ContractVersionStructure,
    DocumentProcessingStatus,
    StructureRecognitionStatus,
    Tag,
)
from app.storage import LocalDocumentStorage


def docx_bytes() -> bytes:
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
        )
        archive.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/'
            'wordprocessingml/2006/main"><w:body/></w:document>',
        )
    return output.getvalue()


def docx_bytes_with_text(lines: list[str]) -> bytes:
    output = BytesIO()
    paragraphs = "".join(
        f"<w:p><w:r><w:t>{escape(line)}</w:t></w:r></w:p>" for line in lines
    )
    document = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/'
        f'wordprocessingml/2006/main"><w:body>{paragraphs}</w:body></w:document>'
    )
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
        )
        archive.writestr("word/document.xml", document)
    return output.getvalue()


def docx_bytes_with_table() -> bytes:
    document = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/'
        'wordprocessingml/2006/main"><w:body>'
        "<w:p><w:r><w:t>Before table</w:t></w:r></w:p>"
        "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Cell A</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>Cell B</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
        "<w:p><w:r><w:t>After table</w:t></w:r></w:p>"
        "</w:body></w:document>"
    )
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
        )
        archive.writestr("word/document.xml", document)
    return output.getvalue()


def docx_bytes_with_structure() -> bytes:
    document = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/'
        'wordprocessingml/2006/main"><w:body>'
        '<w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr>'
        "<w:r><w:t>Agreement Title</w:t></w:r></w:p>"
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
        "<w:r><w:t>1. Payment Terms</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>Payment must be made within thirty days.</w:t></w:r></w:p>"
        '<w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr>'
        "<w:r><w:t>1.1 Due Date</w:t></w:r></w:p>"
        '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/>'
        '<w:numId w:val="1"/></w:numPr></w:pPr>'
        "<w:r><w:t>First bullet</w:t></w:r></w:p>"
        "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Table cell</w:t></w:r>"
        "</w:p></w:tc></w:tr></w:tbl>"
        '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/>'
        '<w:numId w:val="2"/></w:numPr></w:pPr>'
        "<w:r><w:t>First numbered item</w:t></w:r></w:p>"
        "</w:body></w:document>"
    )
    numbering = (
        '<w:numbering xmlns:w="http://schemas.openxmlformats.org/'
        'wordprocessingml/2006/main">'
        '<w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0">'
        '<w:numFmt w:val="bullet"/></w:lvl></w:abstractNum>'
        '<w:abstractNum w:abstractNumId="1"><w:lvl w:ilvl="0">'
        '<w:numFmt w:val="decimal"/></w:lvl></w:abstractNum>'
        '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>'
        '<w:num w:numId="2"><w:abstractNumId w:val="1"/></w:num>'
        "</w:numbering>"
    )
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
        )
        archive.writestr("word/document.xml", document)
        archive.writestr("word/numbering.xml", numbering)
    return output.getvalue()


def malformed_docx_bytes() -> bytes:
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
        )
        archive.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"',
        )
    return output.getvalue()


def blank_pdf_bytes() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


PDF_BYTES = blank_pdf_bytes()


def pdf_bytes_with_text(lines: list[str]) -> bytes:
    return pdf_bytes_with_pages([lines])


def pdf_bytes_with_pages(pages: list[list[str]]) -> bytes:
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b""]
    page_references = []
    font_id = 3 + 2 * len(pages)
    for page_index, lines in enumerate(pages):
        page_id = 3 + 2 * page_index
        content_id = page_id + 1
        page_references.append(f"{page_id} 0 R")
        stream_lines = ["BT", "/F1 12 Tf", "72 720 Td"]
        for line_index, line in enumerate(lines):
            if line_index:
                stream_lines.append("0 -18 Td")
            escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            stream_lines.append(f"({escaped}) Tj")
        stream_lines.append("ET")
        stream = "\n".join(stream_lines).encode("ascii")
        objects.extend(
            [
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 {font_id} 0 R >> >> "
                f"/Contents {content_id} 0 R >>".encode("ascii"),
                b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n"
                + stream
                + b"\nendstream",
            ]
        )
    objects[1] = (
        f"<< /Type /Pages /Kids [{' '.join(page_references)}] "
        f"/Count {len(pages)} >>".encode("ascii")
    )
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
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


@pytest.fixture
def api(tmp_path: Path):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    storage_root = tmp_path / "documents"

    def override_db():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_storage] = lambda: LocalDocumentStorage(storage_root)
    with TestClient(app) as test_client:
        yield test_client, factory, storage_root
    app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)
    engine.dispose()


def upload_contract(
    client: TestClient,
    filename: str = "agreement.pdf",
    contents: bytes = PDF_BYTES,
    **data: object,
):
    form: dict[str, object] = {"title": "Services Agreement", "status": "Draft"}
    form.update(data)
    return client.post(
        "/api/contracts",
        data=form,
        files={"file": (filename, contents, "application/octet-stream")},
    )


def stored_path_for(factory, storage_root: Path, version_id: int) -> Path:
    with factory() as session:
        version = session.get(ContractVersion, version_id)
        assert version is not None
        storage_key = version.storage_key
    return storage_root.joinpath(*storage_key.split("/"))


def test_create_pdf_and_docx_contracts(api):
    client, _, storage_root = api
    pdf_response = upload_contract(client)
    docx_response = upload_contract(client, "agreement.docx", docx_bytes())

    assert pdf_response.status_code == 201
    assert docx_response.status_code == 201
    pdf_contract = pdf_response.json()
    docx_contract = docx_response.json()
    assert pdf_contract["title"] == "Services Agreement"
    assert pdf_contract["status"] == "Draft"
    assert pdf_contract["version_count"] == 1
    assert docx_contract["version_count"] == 1

    pdf_files = list((storage_root / "contracts" / str(pdf_contract["id"])).glob("*.pdf"))
    docx_files = list((storage_root / "contracts" / str(docx_contract["id"])).glob("*.docx"))
    assert len(pdf_files) == len(docx_files) == 1
    assert client.get(f"/api/contracts/{pdf_contract['id']}/versions").json()[0]["content_type"] == (
        "application/pdf"
    )
    assert client.get(f"/api/contracts/{docx_contract['id']}/versions").json()[0]["content_type"] == (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )


@pytest.mark.parametrize(
    ("filename", "contents"),
    [
        ("agreement.txt", b"not a contract"),
        ("agreement.pdf", b"not a PDF"),
        ("malformed.pdf", b"%PDF-1.4\nnot a valid PDF"),
        ("agreement.docx", b"not a DOCX archive"),
        ("malformed.docx", malformed_docx_bytes()),
        ("", PDF_BYTES),
        ("../agreement.pdf", PDF_BYTES),
        ("agreement.pdf", b""),
    ],
)
def test_rejects_invalid_uploads(api, filename: str, contents: bytes):
    client, factory, storage_root = api
    response = upload_contract(client, filename, contents)

    assert response.status_code == 422
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Contract)) == 0
    assert not list(storage_root.rglob("*.pdf"))
    assert not list(storage_root.rglob("*.docx"))


@pytest.mark.parametrize(
    "form_data",
    [
        {"status": "Draft"},
        {"title": "Services Agreement"},
        {"title": " ", "status": "Draft"},
    ],
)
def test_requires_title_and_status(api, form_data: dict[str, str]):
    client, _, _ = api
    response = client.post(
        "/api/contracts",
        data=form_data,
        files={"file": ("agreement.pdf", PDF_BYTES, "application/pdf")},
    )
    assert response.status_code == 422


def test_suggests_reliable_pdf_metadata_without_saving_and_allows_confirmation(api):
    client, factory, _ = api
    document = pdf_bytes_with_text(
        [
            "MASTER SERVICES AGREEMENT",
            'This Agreement is between Acme, Inc. (the "Client") and Beta Corp. (the "Provider").',
            "Effective Date: January 15, 2026",
            "Expiration Date: January 14, 2027",
        ]
    )
    response = client.post(
        "/api/contracts/suggestions",
        files={"file": ("agreement.pdf", document, "application/pdf")},
    )

    assert response.status_code == 200
    suggestions = response.json()["suggestions"]
    assert suggestions["title"] == {"value": "MASTER SERVICES AGREEMENT", "status": "suggested", "reason": None}
    assert suggestions["client"]["value"] == "Acme, Inc."
    assert suggestions["client"]["status"] == "suggested"
    assert suggestions["effective_date"]["value"] == "2026-01-15"
    assert suggestions["expiration_date"]["value"] == "2027-01-14"
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Contract)) == 0

    created_client = client.post("/api/clients", json={"name": suggestions["client"]["value"]})
    confirmed = client.post(
        "/api/contracts",
        data={
            "title": "User-edited Services Agreement",
            "client_id": created_client.json()["id"],
            "effective_date": suggestions["effective_date"]["value"],
            "expiration_date": suggestions["expiration_date"]["value"],
            "status": "Draft",
        },
        files={"file": ("agreement.pdf", document, "application/pdf")},
    )
    assert confirmed.status_code == 201
    saved = client.get(f"/api/contracts/{confirmed.json()['id']}").json()
    assert saved["title"] == "User-edited Services Agreement"
    assert saved["client"]["name"] == "Acme, Inc."
    assert saved["effective_date"] == "2026-01-15"
    assert saved["expiration_date"] == "2027-01-14"


def test_suggests_identifiable_docx_metadata(api):
    client, _, _ = api
    response = client.post(
        "/api/contracts/suggestions",
        files={
            "file": (
                "agreement.docx",
                docx_bytes_with_text(
                    [
                        "CONSULTING AGREEMENT",
                        "Client: Northwind Holdings LLC",
                        "Effective Date: 2026-03-01",
                        "Expiration Date: March 1, 2028",
                    ]
                ),
                "application/octet-stream",
            )
        },
    )

    assert response.status_code == 200
    suggestions = response.json()["suggestions"]
    assert suggestions["title"]["value"] == "CONSULTING AGREEMENT"
    assert suggestions["client"]["value"] == "Northwind Holdings LLC"
    assert suggestions["effective_date"]["value"] == "2026-03-01"
    assert suggestions["expiration_date"]["value"] == "2028-03-01"


def test_marks_unidentifiable_fields_unavailable(api):
    client, _, _ = api
    response = client.post(
        "/api/contracts/suggestions",
        files={
            "file": (
                "blank.docx",
                docx_bytes_with_text(["This document does not identify contract metadata."]),
                "application/octet-stream",
            )
        },
    )

    assert response.status_code == 200
    suggestions = response.json()["suggestions"]
    assert set(suggestions) == {"title", "client", "effective_date", "expiration_date"}
    assert all(value["value"] is None for value in suggestions.values())
    assert all(value["status"] == "unavailable" for value in suggestions.values())


def test_does_not_guess_client_from_unassigned_parties_or_existing_names(api):
    client, _, _ = api
    assert client.post("/api/clients", json={"name": "Acme Corporation"}).status_code == 201
    response = client.post(
        "/api/contracts/suggestions",
        files={
            "file": (
                "parties.pdf",
                pdf_bytes_with_text(
                    [
                        "CONSULTING AGREEMENT",
                        "This Agreement is between Acme Corporation and Beta Services LLC.",
                    ]
                ),
                "application/pdf",
            )
        },
    )

    assert response.status_code == 200
    client_suggestion = response.json()["suggestions"]["client"]
    assert client_suggestion["value"] is None
    assert client_suggestion["status"] == "unavailable"


def test_marks_conflicting_and_ambiguous_values_for_review(api):
    client, _, _ = api
    response = client.post(
        "/api/contracts/suggestions",
        files={
            "file": (
                "ambiguous.pdf",
                pdf_bytes_with_text(
                    [
                        "MASTER SERVICES AGREEMENT",
                        "AMENDED SERVICES AGREEMENT",
                        "Client: Acme Inc",
                        "Client: Beta LLC",
                        "Effective Date: 01/02/2026",
                        "Effective Date: January 2, 2026",
                        "Expiration Date: January 1, 2027",
                        "Expiration Date: January 1, 2028",
                    ]
                ),
                "application/pdf",
            )
        },
    )

    assert response.status_code == 200
    suggestions = response.json()["suggestions"]
    for field in ("title", "client", "effective_date", "expiration_date"):
        assert suggestions[field]["value"] is None
        assert suggestions[field]["status"] == "ambiguous"
        assert suggestions[field]["reason"]


@pytest.mark.parametrize(
    ("filename", "contents"),
    [
        ("invalid.txt", b"not supported"),
        ("invalid.pdf", b"%PDF-1.4\nnot a valid PDF"),
        ("invalid.docx", b"not a DOCX archive"),
        ("empty.pdf", b""),
    ],
)
def test_rejects_invalid_documents_for_suggestions(api, filename: str, contents: bytes):
    client, factory, _ = api
    response = client.post(
        "/api/contracts/suggestions",
        files={"file": (filename, contents, "application/octet-stream")},
    )

    assert response.status_code == 422
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Contract)) == 0


def test_client_create_list_retrieve_update_and_conflicts(api):
    client, _, _ = api
    created = client.post("/api/clients", json={"name": "Northwind"})
    assert created.status_code == 201
    client_id = created.json()["id"]
    assert created.json()["name"] == "Northwind"
    assert "created_at" in created.json()
    assert "updated_at" in created.json()

    assert client.get("/api/clients").json()[0]["id"] == client_id
    assert client.get(f"/api/clients/{client_id}").json()["name"] == "Northwind"
    updated = client.patch(f"/api/clients/{client_id}", json={"name": "Northwind Ltd"})
    assert updated.status_code == 200
    assert updated.json()["name"] == "Northwind Ltd"
    assert client.get(f"/api/clients/{client_id}").json()["name"] == "Northwind Ltd"

    other = client.post("/api/clients", json={"name": "Contoso"})
    assert other.status_code == 201
    duplicate = client.patch(
        f"/api/clients/{other.json()['id']}", json={"name": "Northwind Ltd"}
    )
    assert duplicate.status_code == 409
    assert client.get("/api/clients/999").status_code == 404


def test_contract_list_detail_and_metadata_update(api):
    client, factory, _ = api
    with factory() as session:
        customer = Client(name="Acme")
        category = Category(name="Services")
        tag = Tag(name="Renewal")
        session.add_all([customer, category, tag])
        session.commit()
        client_id, category_id, tag_id = customer.id, category.id, tag.id

    created = upload_contract(
        client,
        client_id=client_id,
        category_id=category_id,
        effective_date="2026-01-15",
        expiration_date="2027-01-15",
        tag_ids=str(tag_id),
    )
    assert created.status_code == 201
    contract_id = created.json()["id"]

    detail = client.get(f"/api/contracts/{contract_id}")
    assert detail.status_code == 200
    assert detail.json()["client"]["name"] == "Acme"
    assert detail.json()["category"]["name"] == "Services"
    assert [tag["name"] for tag in detail.json()["tags"]] == ["Renewal"]

    updated = client.patch(
        f"/api/contracts/{contract_id}",
        json={"title": "Updated Agreement", "status": "Active"},
    )
    assert updated.status_code == 200
    assert updated.json()["title"] == "Updated Agreement"
    assert updated.json()["status"] == "Active"

    listing = client.get(
        "/api/contracts",
        params={
            "q": "Updated",
            "client_id": client_id,
            "effective_date_from": "2026-01-01",
            "effective_date_to": "2026-01-31",
            "expiration_date_from": "2027-01-01",
            "expiration_date_to": "2027-01-31",
            "status": "Active",
            "category_id": category_id,
            "tag_ids": tag_id,
        },
    )
    assert listing.status_code == 200
    assert [contract["id"] for contract in listing.json()] == [contract_id]
    assert client.get("/api/contracts/999").status_code == 404


def test_category_and_tag_management_and_contract_association(api):
    client, factory, _ = api
    category_response = client.post("/api/categories", json={"name": "Legal"})
    tag_response = client.post("/api/tags", json={"name": "Priority"})
    assert category_response.status_code == 201
    assert tag_response.status_code == 201
    category_id = category_response.json()["id"]
    tag_id = tag_response.json()["id"]

    assert client.patch(
        f"/api/categories/{category_id}", json={"name": "Corporate"}
    ).json()["name"] == "Corporate"
    assert [item["name"] for item in client.get("/api/categories").json()] == ["Corporate"]
    assert [item["name"] for item in client.get("/api/tags").json()] == ["Priority"]

    contract_id = upload_contract(client, category_id=category_id).json()["id"]
    association = client.put(
        f"/api/contracts/{contract_id}/tags", json={"tag_ids": [tag_id]}
    )
    assert association.status_code == 200
    assert [tag["id"] for tag in association.json()["tags"]] == [tag_id]

    assert client.post("/api/categories", json={"name": "Corporate"}).status_code == 409
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Tag)) == 1


def test_new_version_preserves_previous_document_and_history(api):
    client, factory, storage_root = api
    created = upload_contract(client)
    contract_id = created.json()["id"]
    first_version = client.get(f"/api/contracts/{contract_id}/versions").json()[0]
    first_file = storage_root / "contracts" / str(contract_id)
    original_path = next(first_file.glob("*.pdf"))
    original_contents = original_path.read_bytes()

    response = client.post(
        f"/api/contracts/{contract_id}/versions",
        files={"file": ("agreement-v2.docx", docx_bytes(), "application/octet-stream")},
    )
    assert response.status_code == 201
    versions = client.get(f"/api/contracts/{contract_id}/versions").json()
    assert [version["version_number"] for version in versions] == [1, 2]
    assert original_path.read_bytes() == original_contents == PDF_BYTES
    assert len(list(first_file.iterdir())) == 2
    assert client.get(f"/api/contracts/{contract_id}").json()["version_count"] == 2

    with factory() as session:
        assert session.scalar(
            select(func.count()).select_from(ContractVersion).where(
                ContractVersion.contract_id == contract_id
            )
        ) == 2
    assert first_version["version_number"] == 1


def test_download_original_and_specific_versions(api):
    client, factory, storage_root = api
    created_client = client.post("/api/clients", json={"name": "Download Customer"})
    contract_response = upload_contract(
        client, client_id=created_client.json()["id"], filename="original.pdf"
    )
    contract_id = contract_response.json()["id"]
    detail = client.get(f"/api/contracts/{contract_id}")
    assert detail.status_code == 200
    assert detail.json()["client"]["name"] == "Download Customer"

    first_version = client.get(f"/api/contracts/{contract_id}/versions").json()[0]
    original_download = client.get(f"/api/contracts/{contract_id}/download")
    assert original_download.status_code == 200
    assert original_download.content == PDF_BYTES
    assert "original.pdf" in original_download.headers["content-disposition"]
    assert str(storage_root) not in original_download.headers["content-disposition"]

    second_contents = docx_bytes()
    second_response = client.post(
        f"/api/contracts/{contract_id}/versions",
        files={"file": ("amended.docx", second_contents, "application/octet-stream")},
    )
    assert second_response.status_code == 201
    versions = client.get(f"/api/contracts/{contract_id}/versions").json()
    assert [version["version_number"] for version in versions] == [1, 2]

    first_download = client.get(
        f"/api/contracts/{contract_id}/versions/{first_version['id']}/download"
    )
    second_download = client.get(
        f"/api/contracts/{contract_id}/versions/{second_response.json()['id']}/download"
    )
    assert first_download.status_code == 200
    assert first_download.content == PDF_BYTES
    assert second_download.status_code == 200
    assert second_download.content == second_contents
    assert str(storage_root) not in second_download.headers["content-disposition"]

    other_contract = upload_contract(client).json()["id"]
    assert client.get(f"/api/contracts/{other_contract}/versions/{first_version['id']}/download").status_code == 404
    assert client.get(f"/api/contracts/{contract_id}/versions/9999/download").status_code == 404
    assert client.get("/api/contracts/9999/download").status_code == 404
    assert client.get("/api/contracts/9999/versions/1/download").status_code == 404

    with factory() as session:
        original_key = session.scalar(
            select(ContractVersion.storage_key).where(
                ContractVersion.id == first_version["id"]
            )
        )
    (storage_root / original_key).unlink()
    missing_file = client.get(f"/api/contracts/{contract_id}/download")
    assert missing_file.status_code == 404


@pytest.mark.parametrize("reference_field", ["client_id", "category_id"])
def test_invalid_references_do_not_create_contract_or_document(api, reference_field: str):
    client, factory, storage_root = api
    response = upload_contract(client, **{reference_field: 999})

    assert response.status_code == 404
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Contract)) == 0
    assert not list(storage_root.rglob("*.pdf"))


def test_database_failure_rolls_back_contract_and_new_document(api, monkeypatch):
    client, factory, storage_root = api

    def fail_commit(_: Session) -> None:
        raise RuntimeError("simulated commit failure")

    monkeypatch.setattr(Session, "commit", fail_commit)
    with pytest.raises(RuntimeError, match="simulated commit failure"):
        upload_contract(client)

    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Contract)) == 0
        assert session.scalar(select(func.count()).select_from(ContractVersion)) == 0
    assert not list(storage_root.rglob("*.pdf"))
    assert not list(storage_root.rglob("*.docx"))


def test_rejects_inverted_date_ranges(api):
    client, _, _ = api
    response = client.get(
        "/api/contracts",
        params={"effective_date_from": date(2027, 1, 1), "effective_date_to": date(2026, 1, 1)},
    )
    assert response.status_code == 422


def test_processes_requested_historical_version_without_changing_contract_or_file(api):
    client, factory, storage_root = api
    pdf_contents = pdf_bytes_with_pages([["first page text"], ["second page text"]])
    created = upload_contract(client, contents=pdf_contents).json()
    contract_id = created["id"]
    first = client.get(f"/api/contracts/{contract_id}/versions").json()[0]
    original_path = next((storage_root / "contracts" / str(contract_id)).glob("*.pdf"))
    original_contents = original_path.read_bytes()
    assert (
        client.get(
            f"/api/contracts/{contract_id}/versions/{first['id']}/extraction"
        ).status_code
        == 409
    )
    second_response = client.post(
        f"/api/contracts/{contract_id}/versions",
        files={
            "file": (
                "amended.docx",
                docx_bytes_with_text(["Amended agreement"]),
                "application/octet-stream",
            )
        },
    )
    second = second_response.json()

    assert (
        client.get(
            f"/api/contracts/{contract_id + 999}/versions/{first['id']}/extraction"
        ).status_code
        == 404
    )
    response = client.post(
        f"/api/contracts/{contract_id}/versions/{first['id']}/process"
    )

    assert response.status_code == 200
    processed = response.json()
    assert processed["id"] == first["id"]
    assert processed["processing_status"] == "completed"
    assert processed["processing_started_at"] is not None
    assert processed["processing_completed_at"] is not None
    assert processed["processing_error"] is None
    extraction_response = client.get(
        f"/api/contracts/{contract_id}/versions/{first['id']}/extraction"
    )
    assert extraction_response.status_code == 200
    extraction = extraction_response.json()
    assert extraction["contract_id"] == contract_id
    assert extraction["version_id"] == first["id"]
    assert extraction["status"] == "completed"
    assert [block["page_number"] for block in extraction["blocks"]] == [1, 2]
    assert [block["text"].strip() for block in extraction["blocks"]] == [
        "first page text",
        "second page text",
    ]
    versions = client.get(f"/api/contracts/{contract_id}/versions").json()
    assert [item["processing_status"] for item in versions] == ["completed", "pending"]
    docx_processed = client.post(
        f"/api/contracts/{contract_id}/versions/{second['id']}/process"
    )
    assert docx_processed.status_code == 200
    assert docx_processed.json()["processing_status"] == "completed"
    second_extraction = client.get(
        f"/api/contracts/{contract_id}/versions/{second['id']}/extraction"
    )
    assert second_extraction.status_code == 200
    assert second_extraction.json()["blocks"][0]["text"] == "Amended agreement"
    assert original_path.read_bytes() == original_contents == pdf_contents
    assert len(list((storage_root / "contracts" / str(contract_id)).iterdir())) == 2
    after = client.get(f"/api/contracts/{contract_id}").json()
    assert after["title"] == created["title"]
    assert after["status"] == created["status"]
    assert after["version_count"] == 2

    assert (
        client.post(
            f"/api/contracts/{contract_id}/versions/{first['id']}/process"
        ).status_code
        == 200
    )
    with factory() as session:
        extraction_id = session.scalar(
            select(ContractVersionExtraction.id).where(
                ContractVersionExtraction.contract_version_id == first["id"]
            )
        )
        assert extraction_id is not None
        assert session.scalar(
            select(func.count()).select_from(ContractExtractionBlock).where(
                ContractExtractionBlock.extraction_id == extraction_id
            )
        ) == 2
    another_contract_id = upload_contract(client).json()["id"]
    assert (
        client.post(
            f"/api/contracts/{another_contract_id}/versions/{second['id']}/process"
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/contracts/{another_contract_id}/versions/{first['id']}/extraction"
        ).status_code
        == 404
    )
    assert client.post("/api/contracts/9999/versions/1/process").status_code == 404


def test_docx_extraction_preserves_paragraph_table_order_and_has_no_page_numbers(api):
    client, _, _ = api
    created = upload_contract(
        client, filename="structured.docx", contents=docx_bytes_with_table()
    ).json()
    version = client.get(f"/api/contracts/{created['id']}/versions").json()[0]

    processed = client.post(
        f"/api/contracts/{created['id']}/versions/{version['id']}/process"
    )

    assert processed.status_code == 200
    extraction = client.get(
        f"/api/contracts/{created['id']}/versions/{version['id']}/extraction"
    ).json()
    assert [block["block_type"] for block in extraction["blocks"]] == [
        "paragraph",
        "table",
        "paragraph",
    ]
    assert [block["text"] for block in extraction["blocks"]] == [
        "Before table",
        "Cell A\tCell B",
        "After table",
    ]
    assert [block["block_index"] for block in extraction["blocks"]] == [0, 1, 2]
    assert all(block["page_number"] is None for block in extraction["blocks"])


def test_empty_docx_fails_without_creating_content_blocks(api):
    client, factory, _ = api
    created = upload_contract(
        client, filename="empty.docx", contents=docx_bytes()
    ).json()
    version = client.get(f"/api/contracts/{created['id']}/versions").json()[0]

    response = client.post(
        f"/api/contracts/{created['id']}/versions/{version['id']}/process"
    )

    assert response.status_code == 422
    assert "No readable text" in response.json()["detail"]
    with factory() as session:
        extraction = session.scalar(
            select(ContractVersionExtraction).where(
                ContractVersionExtraction.contract_version_id == version["id"]
            )
        )
        assert extraction is not None
        assert session.scalar(
            select(func.count()).select_from(ContractExtractionBlock).where(
                ContractExtractionBlock.extraction_id == extraction.id
            )
        ) == 0


def test_extraction_api_reports_processing_state(api):
    client, factory, _ = api
    created = upload_contract(client).json()
    version = client.get(f"/api/contracts/{created['id']}/versions").json()[0]
    with factory() as session:
        row = session.get(ContractVersion, version["id"])
        assert row is not None
        row.processing_status = DocumentProcessingStatus.PROCESSING
        session.commit()

    response = client.get(
        f"/api/contracts/{created['id']}/versions/{version['id']}/extraction"
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "Document extraction is in progress."


def test_no_selectable_pdf_text_fails_clearly_without_ocr(api):
    client, _, _ = api
    created = upload_contract(client, contents=blank_pdf_bytes()).json()
    version = client.get(f"/api/contracts/{created['id']}/versions").json()[0]
    endpoint = f"/api/contracts/{created['id']}/versions/{version['id']}"

    response = client.post(f"{endpoint}/process")

    assert response.status_code == 422
    assert "OCR" in response.json()["detail"]
    result = client.get(f"{endpoint}/extraction")
    assert result.status_code == 422
    assert "OCR" in result.json()["detail"]
    latest = client.get(f"/api/contracts/{created['id']}/versions").json()[0]
    assert latest["processing_status"] == "failed"


def test_failed_retry_keeps_old_blocks_and_replaces_them_only_on_success(api):
    client, factory, storage_root = api
    initial_contents = pdf_bytes_with_text(["Previously extracted text"])
    created = upload_contract(client, contents=initial_contents).json()
    version = client.get(f"/api/contracts/{created['id']}/versions").json()[0]
    endpoint = f"/api/contracts/{created['id']}/versions/{version['id']}/process"
    assert client.post(endpoint).status_code == 200
    original_clause_state = client.post(
        f"/api/contracts/{created['id']}/versions/{version['id']}/clauses"
    ).json()
    original_analysis_id = original_clause_state["current_analysis"]["id"]
    stored_path = stored_path_for(factory, storage_root, version["id"])

    with factory() as session:
        row = session.get(ContractVersion, version["id"])
        assert row is not None
        row.processing_status = DocumentProcessingStatus.FAILED
        row.processing_error = "Previous attempt failed."
        extraction = session.scalar(
            select(ContractVersionExtraction).where(
                ContractVersionExtraction.contract_version_id == version["id"]
            )
        )
        assert extraction is not None
        extraction.error = "Previous attempt failed."
        session.commit()

    stored_path.write_bytes(b"corrupt")
    failed_retry = client.post(endpoint)
    assert failed_retry.status_code == 422
    preserved_clause_state = client.get(
        f"/api/contracts/{created['id']}/versions/{version['id']}/clauses"
    )
    assert preserved_clause_state.status_code == 200
    assert preserved_clause_state.json()["current_analysis"]["id"] == original_analysis_id
    with factory() as session:
        existing_text = session.scalar(
            select(ContractExtractionBlock.text)
            .join(ContractVersionExtraction)
            .where(
                ContractVersionExtraction.contract_version_id == version["id"],
                ContractVersionExtraction.id == session.get(
                    ContractVersion, version["id"]
                ).current_extraction_id,
            )
        )
        assert existing_text == "Previously extracted text"

    replacement = pdf_bytes_with_text(["Replacement extracted text"])
    stored_path.write_bytes(replacement)
    successful_retry = client.post(endpoint)
    assert successful_retry.status_code == 200
    extraction = client.get(
        f"/api/contracts/{created['id']}/versions/{version['id']}/extraction"
    ).json()
    assert [block["text"].strip() for block in extraction["blocks"]] == [
        "Replacement extracted text"
    ]
    with factory() as session:
        assert session.scalar(
            select(func.count()).select_from(ContractVersionExtraction).where(
                ContractVersionExtraction.contract_version_id == version["id"]
            )
        ) == 3
        assert session.scalar(
            select(func.count()).select_from(ContractExtractionBlock).join(
                ContractVersionExtraction
            ).where(ContractVersionExtraction.contract_version_id == version["id"])
        ) == 2


@pytest.mark.parametrize(
    ("filename", "contents"),
    [
        ("bad.pdf", b"%PDF-1.4\nnot a valid PDF"),
        ("bad.docx", b"not a DOCX archive"),
        ("empty.pdf", b""),
    ],
)
def test_processing_rejects_corrupted_or_empty_stored_documents(
    api, filename: str, contents: bytes
):
    client, factory, storage_root = api
    contract_id = upload_contract(client).json()["id"]
    version = client.get(f"/api/contracts/{contract_id}/versions").json()[0]
    stored_path = stored_path_for(factory, storage_root, version["id"])
    stored_path.write_bytes(contents)
    if filename.endswith(".docx"):
        with factory() as session:
            row = session.get(ContractVersion, version["id"])
            assert row is not None
            row.original_filename = filename
            row.content_type = (
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            )
            session.commit()

    response = client.post(
        f"/api/contracts/{contract_id}/versions/{version['id']}/process"
    )

    assert response.status_code == 422
    assert "storage" not in response.text.lower()
    latest = client.get(f"/api/contracts/{contract_id}/versions").json()[0]
    assert latest["processing_status"] == "failed"
    assert latest["processing_error"]
    assert latest["processing_completed_at"] is not None


def test_failed_processing_can_be_retried_without_creating_a_version(api):
    client, factory, storage_root = api
    contract_id = upload_contract(client).json()["id"]
    version = client.get(f"/api/contracts/{contract_id}/versions").json()[0]
    stored_path = stored_path_for(factory, storage_root, version["id"])
    stored_path.write_bytes(b"corrupt")
    endpoint = f"/api/contracts/{contract_id}/versions/{version['id']}/process"

    failed = client.post(endpoint)
    assert failed.status_code == 422
    with factory() as session:
        row = session.get(ContractVersion, version["id"])
        assert row is not None
        failed_started_at = row.processing_started_at
        row_path = row.storage_key
    assert client.get(f"/api/contracts/{contract_id}/versions").json()[0][
        "processing_status"
    ] == "failed"

    stored_path.write_bytes(pdf_bytes_with_text(["Retry succeeded"]))
    retried = client.post(endpoint)

    assert retried.status_code == 200
    assert retried.json()["processing_status"] == "completed"
    with factory() as session:
        assert session.scalar(
            select(func.count()).select_from(ContractVersion).where(
                ContractVersion.contract_id == contract_id
            )
        ) == 1
        row = session.get(ContractVersion, version["id"])
        assert row is not None
        assert row.processing_started_at > failed_started_at
        assert row.storage_key == row_path
    assert len(list((storage_root / "contracts" / str(contract_id)).iterdir())) == 1


def test_password_protected_pdf_is_a_safe_extraction_failure(api):
    client, factory, storage_root = api
    created = upload_contract(client).json()
    version = client.get(f"/api/contracts/{created['id']}/versions").json()[0]
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    writer.encrypt(user_password="test-password")
    protected = BytesIO()
    writer.write(protected)
    stored_path = stored_path_for(factory, storage_root, version["id"])
    stored_path.write_bytes(protected.getvalue())

    response = client.post(
        f"/api/contracts/{created['id']}/versions/{version['id']}/process"
    )

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "Password-protected PDF documents are not supported."
    )
    assert client.get(
        f"/api/contracts/{created['id']}/versions/{version['id']}/extraction"
    ).status_code == 422


def test_missing_document_and_unsupported_stored_format_are_recorded_safely(api):
    client, factory, storage_root = api
    missing_contract_id = upload_contract(client).json()["id"]
    missing = client.get(f"/api/contracts/{missing_contract_id}/versions").json()[0]
    missing_path = stored_path_for(factory, storage_root, missing["id"])
    missing_path.unlink()
    missing_response = client.post(
        f"/api/contracts/{missing_contract_id}/versions/{missing['id']}/process"
    )
    assert missing_response.status_code == 404
    assert str(storage_root) not in missing_response.text
    assert client.get(f"/api/contracts/{missing_contract_id}/versions").json()[0][
        "processing_status"
    ] == "failed"

    unsupported_contract_id = upload_contract(client).json()["id"]
    unsupported = client.get(
        f"/api/contracts/{unsupported_contract_id}/versions"
    ).json()[0]
    with factory() as session:
        row = session.get(ContractVersion, unsupported["id"])
        assert row is not None
        row.content_type = "text/plain"
        session.commit()
    response = client.post(
        f"/api/contracts/{unsupported_contract_id}/versions/{unsupported['id']}/process"
    )
    assert response.status_code == 422
    assert client.get(f"/api/contracts/{unsupported_contract_id}/versions").json()[0][
        "processing_status"
    ] == "failed"


def test_processing_handles_invalid_storage_reference_without_exposing_paths(api):
    client, factory, storage_root = api
    contract_id = upload_contract(client).json()["id"]
    version = client.get(f"/api/contracts/{contract_id}/versions").json()[0]
    with factory() as session:
        row = session.get(ContractVersion, version["id"])
        assert row is not None
        row.storage_key = "../outside.pdf"
        session.commit()

    response = client.post(
        f"/api/contracts/{contract_id}/versions/{version['id']}/process"
    )

    assert response.status_code == 503
    assert str(storage_root) not in response.text
    assert client.get(f"/api/contracts/{contract_id}/versions").json()[0][
        "processing_error"
    ] == "The stored document could not be accessed."


def test_processing_records_storage_access_failure_without_exposing_location(api):
    client, _, storage_root = api
    contract_id = upload_contract(client).json()["id"]
    version = client.get(f"/api/contracts/{contract_id}/versions").json()[0]
    storage_root.rename(storage_root.with_name("documents-unavailable"))
    storage_root.write_text("storage unavailable", encoding="utf-8")

    response = client.post(
        f"/api/contracts/{contract_id}/versions/{version['id']}/process"
    )

    assert response.status_code == 503
    assert str(storage_root) not in response.text
    assert client.get(f"/api/contracts/{contract_id}/versions").json()[0][
        "processing_status"
    ] == "failed"


def test_pdf_structure_preserves_page_order_and_recognizes_sections(api):
    client, _, storage_root = api
    contents = pdf_bytes_with_pages(
        [
            [
                "MASTER SERVICES AGREEMENT",
                "SECTION 1: GENERAL TERMS",
                "These terms apply to the parties under this agreement.",
            ],
            ["1.1 Scope", "This section applies to all listed services."],
        ]
    )
    contract = upload_contract(client, contents=contents).json()
    version = client.get(f"/api/contracts/{contract['id']}/versions").json()[0]
    endpoint = f"/api/contracts/{contract['id']}/versions/{version['id']}"
    assert client.post(f"{endpoint}/process").status_code == 200
    extraction_before = client.get(f"{endpoint}/extraction").json()

    recognized = client.post(f"{endpoint}/structure")

    assert recognized.status_code == 200
    result = recognized.json()
    elements = result["elements"]
    assert result["contract_id"] == contract["id"]
    assert result["version_id"] == version["id"]
    assert result["source_extraction_id"] > 0
    assert result["status"] == "completed"
    assert [element["page_number"] for element in elements] == [1, 1, 1, 2, 2]
    assert [element["block_order"] for element in elements] == [0, 0, 0, 1, 1]
    assert [element["element_order"] for element in elements] == [0, 1, 2, 0, 1]
    assert [element["element_type"] for element in elements] == [
        "title",
        "section",
        "paragraph",
        "subsection",
        "paragraph",
    ]
    assert [element["section_number"] for element in elements] == [
        None,
        "1",
        None,
        "1.1",
        None,
    ]
    assert elements[1]["parent_id"] == elements[0]["id"]
    assert elements[2]["parent_id"] == elements[1]["id"]
    assert elements[3]["parent_id"] == elements[1]["id"]
    assert all(0 <= element["confidence"] <= 1 for element in elements)
    assert [element["uncertain"] for element in elements] == [
        True,
        True,
        False,
        True,
        False,
    ]
    assert client.get(f"{endpoint}/structure").json() == result
    assert client.get(f"{endpoint}/extraction").json()["blocks"] == extraction_before[
        "blocks"
    ]
    downloaded = client.get(
        f"/api/contracts/{contract['id']}/versions/{version['id']}/download"
    )
    assert downloaded.content == contents
    assert len(list((storage_root / "contracts" / str(contract["id"])).iterdir())) == 1


def test_docx_structure_uses_styles_lists_tables_and_reading_order(api):
    client, factory, _ = api
    contents = docx_bytes_with_structure()
    contract = upload_contract(
        client,
        filename="structured.docx",
        contents=contents,
    ).json()
    version = client.get(f"/api/contracts/{contract['id']}/versions").json()[0]
    endpoint = f"/api/contracts/{contract['id']}/versions/{version['id']}"
    assert client.post(f"{endpoint}/process").status_code == 200
    extraction = client.get(f"{endpoint}/extraction").json()
    assert [block["paragraph_style"] for block in extraction["blocks"]] == [
        "Title",
        "Heading1",
        None,
        "Heading2",
        None,
        None,
        None,
    ]
    assert [block["list_format"] for block in extraction["blocks"]] == [
        None,
        None,
        None,
        None,
        "bullet",
        None,
        "decimal",
    ]
    assert extraction["blocks"][4]["list_level"] == 0

    pending = client.get(f"{endpoint}/structure")
    assert pending.status_code == 200
    assert pending.json()["status"] == "pending"
    assert pending.json()["source_extraction_id"] > 0

    first_result = client.post(f"{endpoint}/structure")

    assert first_result.status_code == 200
    result = first_result.json()
    elements = result["elements"]
    assert [element["element_type"] for element in elements] == [
        "title",
        "section",
        "paragraph",
        "subsection",
        "bulleted_list",
        "table",
        "numbered_list",
    ]
    assert [element["text"] for element in elements] == [
        "Agreement Title",
        "1. Payment Terms",
        "Payment must be made within thirty days.",
        "1.1 Due Date",
        "First bullet",
        "Table cell",
        "First numbered item",
    ]
    assert [element["block_order"] for element in elements] == list(range(7))
    assert elements[1]["parent_id"] == elements[0]["id"]
    assert elements[2]["parent_id"] == elements[1]["id"]
    assert elements[3]["parent_id"] == elements[1]["id"]
    assert elements[4]["parent_id"] == elements[3]["id"]
    assert elements[5]["parent_id"] == elements[3]["id"]
    assert elements[6]["parent_id"] == elements[3]["id"]
    assert all(element["page_number"] is None for element in elements)

    repeated = client.post(f"{endpoint}/structure")

    assert repeated.status_code == 200
    assert [element["id"] for element in repeated.json()["elements"]] == [
        element["id"] for element in elements
    ]
    with factory() as session:
        structure_id = session.scalar(
            select(ContractVersionStructure.id).where(
                ContractVersionStructure.contract_version_id == version["id"]
            )
        )
        assert structure_id is not None
        assert session.scalar(
            select(func.count()).select_from(ContractVersionStructure).where(
                ContractVersionStructure.contract_version_id == version["id"]
            )
        ) == 1
        assert session.scalar(
            select(func.count()).select_from(ContractStructureElement).where(
                ContractStructureElement.structure_id == structure_id
            )
        ) == 7


def test_structure_is_version_specific_for_historical_contract_versions(api):
    client, _, _ = api
    contract = upload_contract(
        client,
        contents=pdf_bytes_with_text(["FIRST VERSION CONTENT"]),
    ).json()
    first_version = client.get(
        f"/api/contracts/{contract['id']}/versions"
    ).json()[0]
    second_upload = client.post(
        f"/api/contracts/{contract['id']}/versions",
        files={
            "file": (
                "second.docx",
                docx_bytes_with_structure(),
                "application/octet-stream",
            )
        },
    )
    assert second_upload.status_code == 201
    second_version = second_upload.json()

    first_endpoint = (
        f"/api/contracts/{contract['id']}/versions/{first_version['id']}"
    )
    second_endpoint = (
        f"/api/contracts/{contract['id']}/versions/{second_version['id']}"
    )
    for endpoint in (first_endpoint, second_endpoint):
        assert client.post(f"{endpoint}/process").status_code == 200
        assert client.post(f"{endpoint}/structure").status_code == 200

    first_structure = client.get(f"{first_endpoint}/structure").json()
    second_structure = client.get(f"{second_endpoint}/structure").json()
    assert first_structure["version_id"] == first_version["id"]
    assert second_structure["version_id"] == second_version["id"]
    assert first_structure["source_extraction_id"] != second_structure[
        "source_extraction_id"
    ]
    assert first_structure["elements"][0]["text"].strip() == "FIRST VERSION CONTENT"
    assert second_structure["elements"][0]["text"] == "Agreement Title"


def test_structure_retry_preserves_previous_result_until_success(api):
    client, factory, _ = api
    contents = pdf_bytes_with_text(
        ["MASTER SERVICES AGREEMENT", "Initial paragraph text."]
    )
    contract = upload_contract(client, contents=contents).json()
    version = client.get(f"/api/contracts/{contract['id']}/versions").json()[0]
    endpoint = f"/api/contracts/{contract['id']}/versions/{version['id']}"
    assert client.post(f"{endpoint}/process").status_code == 200
    initial = client.post(f"{endpoint}/structure").json()
    initial_elements = initial["elements"]

    with factory() as session:
        structure = session.scalar(
            select(ContractVersionStructure).where(
                ContractVersionStructure.contract_version_id == version["id"]
            )
        )
        block = session.scalar(
            select(ContractExtractionBlock)
            .join(ContractVersionExtraction)
            .where(ContractVersionExtraction.contract_version_id == version["id"])
        )
        assert structure is not None and block is not None
        original_block_text = block.text
        structure.status = StructureRecognitionStatus.FAILED
        structure.error = "Previous attempt failed."
        block.text = " \n"
        session.commit()

    failed_retry = client.post(f"{endpoint}/structure")
    assert failed_retry.status_code == 422
    assert failed_retry.json()["detail"] == "No readable extraction blocks are available."
    assert client.get(f"{endpoint}/structure").status_code == 422
    with factory() as session:
        structure = session.scalar(
            select(ContractVersionStructure).where(
                ContractVersionStructure.contract_version_id == version["id"]
            )
        )
        assert structure is not None
        assert structure.status is StructureRecognitionStatus.FAILED
        assert len(structure.elements) == len(initial_elements)
        assert [element.text for element in structure.elements] == [
            element["text"] for element in initial_elements
        ]
        block = session.scalar(
            select(ContractExtractionBlock)
            .join(ContractVersionExtraction)
            .where(ContractVersionExtraction.contract_version_id == version["id"])
        )
        assert block is not None
        block.text = original_block_text
        session.commit()

    successful_retry = client.post(f"{endpoint}/structure")
    assert successful_retry.status_code == 200
    assert successful_retry.json()["status"] == "completed"
    assert [element["text"] for element in successful_retry.json()["elements"]] == [
        element["text"] for element in initial_elements
    ]
    with factory() as session:
        assert session.scalar(
            select(func.count()).select_from(ContractVersionStructure).where(
                ContractVersionStructure.contract_version_id == version["id"]
            )
        ) == 1
        assert session.scalar(
            select(func.count())
            .select_from(ContractStructureElement)
            .join(ContractVersionStructure)
            .where(ContractVersionStructure.contract_version_id == version["id"])
        ) == len(initial_elements)


def test_structure_reports_missing_extraction_invalid_references_and_uncertainty(api):
    client, _, _ = api
    contract = upload_contract(client, contents=pdf_bytes_with_text(["short"])).json()
    version = client.get(f"/api/contracts/{contract['id']}/versions").json()[0]
    endpoint = f"/api/contracts/{contract['id']}/versions/{version['id']}"
    assert client.post(f"{endpoint}/structure").status_code == 409
    assert client.get(f"{endpoint}/structure").status_code == 409
    assert client.post(
        f"/api/contracts/9999/versions/{version['id']}/structure"
    ).status_code == 404
    other_contract = upload_contract(client).json()
    assert client.get(
        f"/api/contracts/{other_contract['id']}/versions/{version['id']}/structure"
    ).status_code == 404

    assert client.post(f"{endpoint}/process").status_code == 200
    recognized = client.post(f"{endpoint}/structure")

    assert recognized.status_code == 200
    [element] = recognized.json()["elements"]
    assert element["element_type"] == "unclassified"
    assert element["uncertain"] is True
    assert client.get(f"{endpoint}/structure").status_code == 200


def test_structure_reports_processing_and_failed_extraction_states(api):
    client, factory, _ = api
    contract = upload_contract(client).json()
    version = client.get(f"/api/contracts/{contract['id']}/versions").json()[0]
    endpoint = f"/api/contracts/{contract['id']}/versions/{version['id']}"
    with factory() as session:
        row = session.get(ContractVersion, version["id"])
        assert row is not None
        row.processing_status = DocumentProcessingStatus.PROCESSING
        session.commit()

    for response in (
        client.post(f"{endpoint}/structure"),
        client.get(f"{endpoint}/structure"),
    ):
        assert response.status_code == 409
        assert response.json()["detail"] == "Document extraction is in progress."

    with factory() as session:
        row = session.get(ContractVersion, version["id"])
        assert row is not None
        row.processing_status = DocumentProcessingStatus.FAILED
        row.processing_error = "The source document could not be read."
        session.commit()

    for response in (
        client.post(f"{endpoint}/structure"),
        client.get(f"{endpoint}/structure"),
    ):
        assert response.status_code == 422
        assert response.json()["detail"] == "The source document could not be read."


def test_normalization_uses_structure_links_and_reprocesses_without_duplicates(api):
    client, factory, _ = api
    contents = docx_bytes_with_structure()
    contract = upload_contract(
        client,
        filename="normalization.docx",
        contents=contents,
    ).json()
    version = client.get(f"/api/contracts/{contract['id']}/versions").json()[0]
    endpoint = f"/api/contracts/{contract['id']}/versions/{version['id']}"
    assert client.post(f"{endpoint}/process").status_code == 200
    original_extraction = client.get(f"{endpoint}/extraction").json()
    structure_response = client.post(f"{endpoint}/structure")
    assert structure_response.status_code == 200

    pending = client.get(f"{endpoint}/normalization")
    assert pending.status_code == 200
    assert pending.json()["status"] == "pending"
    first = client.post(f"{endpoint}/normalize")

    assert first.status_code == 200
    result = first.json()
    assert result["status"] == "completed"
    assert result["ruleset_version"] == "1.0"
    assert result["source_extraction_id"] > 0
    assert result["source_structure_id"] is not None
    assert [block["block_order"] for block in result["blocks"]] == list(range(7))
    assert [block["normalized_text"] for block in result["blocks"]] == [
        "Agreement Title",
        "1. Payment Terms",
        "Payment must be made within thirty days.",
        "1.1 Due Date",
        "First bullet",
        "Table cell",
        "First numbered item",
    ]
    assert all(block["source_structure_element_ids"] for block in result["blocks"])
    assert client.get(f"{endpoint}/normalization").json() == result
    assert client.get(f"{endpoint}/extraction").json()["blocks"] == original_extraction[
        "blocks"
    ]

    repeated = client.post(f"{endpoint}/normalize")
    assert repeated.status_code == 200
    assert [block["normalized_text"] for block in repeated.json()["blocks"]] == [
        block["normalized_text"] for block in result["blocks"]
    ]
    with factory() as session:
        normalization = session.scalar(
            select(ContractVersionNormalization).where(
                ContractVersionNormalization.contract_version_id == version["id"]
            )
        )
        structure = session.scalar(
            select(ContractVersionStructure).where(
                ContractVersionStructure.contract_version_id == version["id"]
            )
        )
        assert normalization is not None and structure is not None
        assert normalization.source_structure_id == structure.id
        assert session.scalar(
            select(func.count()).select_from(ContractVersionNormalization).where(
                ContractVersionNormalization.contract_version_id == version["id"]
            )
        ) == 1
        assert session.scalar(
            select(func.count()).select_from(ContractNormalizedBlock).where(
                ContractNormalizedBlock.normalization_id == normalization.id
            )
        ) == 7


def test_normalization_isolated_by_version_and_does_not_require_structure(api):
    client, factory, _ = api
    contract = upload_contract(
        client,
        contents=pdf_bytes_with_text(["First version text."]),
    ).json()
    first = client.get(f"/api/contracts/{contract['id']}/versions").json()[0]
    second_upload = client.post(
        f"/api/contracts/{contract['id']}/versions",
        files={
            "file": (
                "second.docx",
                docx_bytes_with_table(),
                "application/octet-stream",
            )
        },
    )
    assert second_upload.status_code == 201
    second = second_upload.json()

    results = []
    for version in (first, second):
        endpoint = f"/api/contracts/{contract['id']}/versions/{version['id']}"
        assert client.post(f"{endpoint}/process").status_code == 200
        response = client.post(f"{endpoint}/normalize")
        assert response.status_code == 200
        results.append(response.json())

    assert [result["version_id"] for result in results] == [first["id"], second["id"]]
    assert results[0]["source_extraction_id"] != results[1]["source_extraction_id"]
    assert all(result["source_structure_id"] is None for result in results)
    assert results[0]["blocks"][0]["normalized_text"].strip() == "First version text."
    assert results[1]["blocks"][1]["normalized_text"] == "Cell A\tCell B"
    with factory() as session:
        assert session.scalar(
            select(func.count()).select_from(ContractVersionNormalization)
        ) == 2


def test_failed_normalization_retry_keeps_last_successful_content(api, monkeypatch):
    import app.routes as routes
    from app.document_normalization import TextNormalizationError

    client, factory, _ = api
    contract = upload_contract(
        client,
        contents=pdf_bytes_with_text(["Initial normalized paragraph."]),
    ).json()
    version = client.get(f"/api/contracts/{contract['id']}/versions").json()[0]
    endpoint = f"/api/contracts/{contract['id']}/versions/{version['id']}"
    assert client.post(f"{endpoint}/process").status_code == 200
    first = client.post(f"{endpoint}/normalize")
    assert first.status_code == 200
    original_blocks = first.json()["blocks"]
    original_normalizer = routes.normalize_extraction_blocks

    def fail_normalization(*_args, **_kwargs):
        assert len(_args) == 2 and not _kwargs
        raise TextNormalizationError("Text normalization could not be completed.")

    monkeypatch.setattr(routes, "normalize_extraction_blocks", fail_normalization)
    failed = client.post(f"{endpoint}/normalize")

    assert failed.status_code == 422
    assert failed.json()["detail"] == "Text normalization could not be completed."
    failed_result = client.get(f"{endpoint}/normalization").json()
    assert failed_result["status"] == "failed"
    assert failed_result["completed_at"] is not None
    assert failed_result["blocks"] == original_blocks

    monkeypatch.setattr(routes, "normalize_extraction_blocks", original_normalizer)
    retried = client.post(f"{endpoint}/normalize")
    assert retried.status_code == 200
    assert retried.json()["status"] == "completed"
    with factory() as session:
        assert session.scalar(
            select(func.count()).select_from(ContractVersionNormalization).where(
                ContractVersionNormalization.contract_version_id == version["id"]
            )
        ) == 1
        normalization = session.scalar(
            select(ContractVersionNormalization).where(
                ContractVersionNormalization.contract_version_id == version["id"]
            )
        )
        assert normalization is not None
        assert session.scalar(
            select(func.count()).select_from(ContractNormalizedBlock).where(
                ContractNormalizedBlock.normalization_id == normalization.id
            )
        ) == len(original_blocks)


def test_quality_assessment_reports_extraction_warnings_and_retrieves_them(api):
    client, factory, _ = api
    contents = pdf_bytes_with_pages(
        [["Short text."], [], ["Another short page."]]
    )
    contract = upload_contract(client, contents=contents).json()
    version = client.get(f"/api/contracts/{contract['id']}/versions").json()[0]
    endpoint = f"/api/contracts/{contract['id']}/versions/{version['id']}"
    assert client.post(f"{endpoint}/process").status_code == 200

    pending = client.get(f"{endpoint}/quality")
    assert pending.status_code == 200
    assert pending.json()["status"] == "pending"
    assert pending.json()["quality_level"] is None

    with factory() as session:
        blocks = list(
            session.scalars(
                select(ContractExtractionBlock)
                .join(ContractVersionExtraction)
                .where(ContractVersionExtraction.contract_version_id == version["id"])
                .order_by(ContractExtractionBlock.block_index)
            )
        )
        assert len(blocks) == 3
        blocks[0].text = "A\ufffd\x00" + (" " * 70) + "end"
        blocks[2].block_index = 3
        blocks[2].page_number = 4
        session.commit()

    response = client.post(f"{endpoint}/quality")

    assert response.status_code == 200
    result = response.json()
    warning_codes = {warning["code"] for warning in result["warnings"]}
    assert result["status"] == "completed"
    assert result["quality_level"] == "warnings"
    assert result["block_count"] == 3
    assert result["non_whitespace_char_count"] < 100
    assert {
        "NEAR_EMPTY_CONTENT",
        "MISSING_BLOCKS",
        "MISSING_PAGE",
        "EMPTY_PAGE",
        "REPLACEMENT_CHARACTERS",
        "INVALID_CONTROL_CHARACTERS",
        "EXCESSIVE_WHITESPACE",
    }.issubset(warning_codes)
    assert all(
        warning["page_number"] is not None
        for warning in result["warnings"]
        if warning["source_extraction_block_id"] is not None
        and warning["code"] in {"EMPTY_PAGE", "MISSING_PAGE"}
    )
    assert "legal completeness" in result["scope_note"]
    assert client.get(f"{endpoint}/quality").json() == result
    with factory() as session:
        assert session.scalar(
            select(func.count()).select_from(ContractVersionQualityAssessment).where(
                ContractVersionQualityAssessment.contract_version_id == version["id"]
            )
        ) == 1
        assessment = session.scalar(
            select(ContractVersionQualityAssessment).where(
                ContractVersionQualityAssessment.contract_version_id == version["id"]
            )
        )
        assert assessment is not None
        assert session.scalar(
            select(func.count()).select_from(ContractQualityWarning).where(
                ContractQualityWarning.assessment_id == assessment.id
            )
        ) == len(result["warnings"])


def test_quality_assessment_flags_empty_extraction_without_pretending_accuracy(api):
    client, factory, _ = api
    contract = upload_contract(
        client, contents=pdf_bytes_with_text(["Some extraction text."])
    ).json()
    version = client.get(f"/api/contracts/{contract['id']}/versions").json()[0]
    endpoint = f"/api/contracts/{contract['id']}/versions/{version['id']}"
    assert client.post(f"{endpoint}/process").status_code == 200
    with factory() as session:
        extraction = session.scalar(
            select(ContractVersionExtraction).where(
                ContractVersionExtraction.contract_version_id == version["id"]
            )
        )
        assert extraction is not None
        session.execute(
            delete(ContractExtractionBlock).where(
                ContractExtractionBlock.extraction_id == extraction.id
            )
        )
        session.commit()

    response = client.post(f"{endpoint}/quality")

    assert response.status_code == 200
    result = response.json()
    assert result["quality_level"] == "insufficient"
    assert result["block_count"] == 0
    assert {warning["code"] for warning in result["warnings"]} == {
        "NO_EXTRACTION_BLOCKS",
        "EMPTY_CONTENT",
    }


def test_quality_retry_preserves_previous_assessment_on_failure(api, monkeypatch):
    import app.routes as routes
    from app.document_normalization import ExtractionQualityError

    client, _, _ = api
    contract = upload_contract(
        client, contents=pdf_bytes_with_text(["Short but readable text."])
    ).json()
    version = client.get(f"/api/contracts/{contract['id']}/versions").json()[0]
    endpoint = f"/api/contracts/{contract['id']}/versions/{version['id']}"
    assert client.post(f"{endpoint}/process").status_code == 200
    first = client.post(f"{endpoint}/quality")
    assert first.status_code == 200
    original_warnings = first.json()["warnings"]
    original_assessor = routes.assess_extraction_quality

    def fail_assessment(*_args, **_kwargs):
        assert len(_args) == 2 and not _kwargs
        raise ExtractionQualityError("Extraction quality could not be assessed.")

    monkeypatch.setattr(routes, "assess_extraction_quality", fail_assessment)
    failed = client.post(f"{endpoint}/quality")

    assert failed.status_code == 422
    result = client.get(f"{endpoint}/quality").json()
    assert result["status"] == "failed"
    assert result["error"] == "Extraction quality could not be assessed."
    assert result["warnings"] == original_warnings
    assert result["assessed_at"] == first.json()["assessed_at"]

    monkeypatch.setattr(routes, "assess_extraction_quality", original_assessor)
    retried = client.post(f"{endpoint}/quality")
    assert retried.status_code == 200
    assert retried.json()["status"] == "completed"


def test_normalization_and_quality_report_processing_states_and_reject_duplicate_runs(api):
    client, factory, _ = api
    contract = upload_contract(
        client, contents=pdf_bytes_with_text(["Readable contract text."])
    ).json()
    version = client.get(f"/api/contracts/{contract['id']}/versions").json()[0]
    endpoint = f"/api/contracts/{contract['id']}/versions/{version['id']}"
    assert client.post(f"{endpoint}/process").status_code == 200
    assert client.post(f"{endpoint}/normalize").status_code == 200
    assert client.post(f"{endpoint}/quality").status_code == 200

    with factory() as session:
        normalization = session.scalar(
            select(ContractVersionNormalization).where(
                ContractVersionNormalization.contract_version_id == version["id"]
            )
        )
        assessment = session.scalar(
            select(ContractVersionQualityAssessment).where(
                ContractVersionQualityAssessment.contract_version_id
                == version["id"]
            )
        )
        assert normalization is not None and assessment is not None
        normalization.status = DocumentProcessingStatus.PROCESSING
        assessment.status = DocumentProcessingStatus.PROCESSING
        session.commit()

    assert client.get(f"{endpoint}/normalization").json()["status"] == "processing"
    assert client.get(f"{endpoint}/quality").json()["status"] == "processing"
    assert client.post(f"{endpoint}/normalize").status_code == 409
    assert client.post(f"{endpoint}/quality").status_code == 409


def test_normalization_and_quality_api_reject_invalid_contract_version_pairs(api):
    client, _, _ = api
    contract = upload_contract(client).json()
    version = client.get(f"/api/contracts/{contract['id']}/versions").json()[0]
    other_contract = upload_contract(client).json()

    for action in ("normalize", "normalization", "quality"):
        missing_contract_url = (
            f"/api/contracts/9999/versions/{version['id']}/{action}"
        )
        missing_contract = (
            client.get(missing_contract_url)
            if action == "normalization"
            else client.post(missing_contract_url)
        )
        assert missing_contract.status_code == 404
        response = (
            client.get(
                f"/api/contracts/{other_contract['id']}/versions/{version['id']}/{action}"
            )
            if action == "normalization"
            else client.post(
                f"/api/contracts/{other_contract['id']}/versions/{version['id']}/{action}"
            )
        )
        assert response.status_code == 404


def test_successful_reextraction_invalidates_derived_quality_results_only_on_success(api):
    client, factory, storage_root = api
    original = pdf_bytes_with_text(["Original source content."])
    contract = upload_contract(client, contents=original).json()
    version = client.get(f"/api/contracts/{contract['id']}/versions").json()[0]
    endpoint = f"/api/contracts/{contract['id']}/versions/{version['id']}"
    assert client.post(f"{endpoint}/process").status_code == 200
    assert client.post(f"{endpoint}/normalize").status_code == 200
    assert client.post(f"{endpoint}/quality").status_code == 200
    stored_path = stored_path_for(factory, storage_root, version["id"])

    with factory() as session:
        row = session.get(ContractVersion, version["id"])
        assert row is not None
        row.processing_status = DocumentProcessingStatus.FAILED
        session.commit()
    stored_path.write_bytes(b"corrupt")
    assert client.post(f"{endpoint}/process").status_code == 422
    with factory() as session:
        assert session.scalar(
            select(func.count()).select_from(ContractVersionNormalization).where(
                ContractVersionNormalization.contract_version_id == version["id"]
            )
        ) == 1
        assert session.scalar(
            select(func.count()).select_from(ContractVersionQualityAssessment).where(
                ContractVersionQualityAssessment.contract_version_id == version["id"]
            )
        ) == 1

    stored_path.write_bytes(pdf_bytes_with_text(["Replacement source content."]))
    assert client.post(f"{endpoint}/process").status_code == 200
    assert client.get(f"{endpoint}/normalization").json()["status"] == "pending"
    assert client.get(f"{endpoint}/quality").json()["status"] == "pending"


def test_clause_api_segments_realistic_pdf_with_unassigned_intro_and_traceable_spans(api):
    client, factory, _ = api
    contents = pdf_bytes_with_pages(
        [
            [
                "This Services Agreement is made by the parties on the effective date.",
                "1. PAYMENT TERMS",
                "Customer shall pay each undisputed invoice within thirty days.",
                "Supplier shall deliver the services described in each statement of work.",
            ],
            [
                "The payment and delivery duties continue during each renewal term.",
                "2. CONFIDENTIALITY",
                "Each party shall protect the other party's confidential information.",
                "3. NOTICES",
                "Notices must be sent by tracked delivery to the addresses above.",
            ],
        ]
    )
    contract = upload_contract(client, contents=contents).json()
    version = client.get(f"/api/contracts/{contract['id']}/versions").json()[0]
    endpoint = f"/api/contracts/{contract['id']}/versions/{version['id']}"
    assert client.post(f"{endpoint}/process").status_code == 200

    response = client.post(f"{endpoint}/clauses")
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "completed"
    analysis = result["current_analysis"]
    assert analysis["source_extraction_id"] > 0
    assert analysis["source_structure_id"] is None
    assert analysis["source_coverage_status"] == "has_unassigned"
    assert analysis["source_coverage_errors"] == []
    assert len(analysis["source_coverage"]) == 2
    assert analysis["source_coverage"][0]["unassigned_ranges"]
    assert all(
        item["uncovered_non_whitespace_char_count"] == 0
        for item in analysis["source_coverage"]
    )
    segments = analysis["clauses"]
    assert [item["segment_type"] for item in segments] == [
        "unassigned", "clause", "clause", "clause"
    ]
    assert segments[0]["text"].startswith("This Services Agreement")
    assert [item["clause_number"] for item in segments] == [None, "1", "2", "3"]
    assert "renewal term" in segments[1]["text"]
    assert [span["page_number"] for span in segments[1]["source_spans"]] == [1, 2]
    assert [span["page_number"] for span in segments[2]["source_spans"]] == [2]
    assert segments[0]["classification_status"] == "unclassified"
    assert segments[0]["uncertain"] is True
    assert segments[0]["boundary_rule"] == "unassigned_without_boundary"
    assert segments[0]["boundary_evidence"] == segments[0]["text"]
    assert segments[1]["boundary_rule"] == "plausible_numbered_heading_without_structure"
    assert segments[1]["boundary_evidence"] == "1. PAYMENT TERMS"
    assert segments[1]["boundary_uncertainty_reason"] == "numbered_heading_is_not_conclusive_clause_evidence"
    assert segments[1]["boundary_confidence"] != segments[1]["classification_confidence"]

    with factory() as session:
        extraction = session.scalar(
            select(ContractVersionExtraction).where(
                ContractVersionExtraction.contract_version_id == version["id"]
            )
        )
        assert extraction is not None
        for segment in segments:
            original_slices = []
            for span in segment["source_spans"]:
                source = session.get(ContractExtractionBlock, span["source_block_id"])
                assert source is not None and source.extraction_id == extraction.id
                assert 0 <= span["start_char"] < span["end_char"] <= len(source.text)
                assert source.text[span["start_char"]:span["end_char"]]
                original_slices.append(
                    source.text[span["start_char"]:span["end_char"]]
                )
            assert "\n".join(original_slices) == segment["text"]

    repeated = client.post(f"{endpoint}/clauses").json()
    assert repeated["current_analysis"]["id"] == analysis["id"]
    assert len(repeated["current_analysis"]["clauses"]) == 4


def test_clause_api_uses_docx_heading_style_and_null_pages(api):
    client, _, _ = api
    contract = upload_contract(
        client, "agreement.docx", docx_bytes_with_structure()
    ).json()
    version = client.get(f"/api/contracts/{contract['id']}/versions").json()[0]
    endpoint = f"/api/contracts/{contract['id']}/versions/{version['id']}"
    assert client.post(f"{endpoint}/process").status_code == 200
    result = client.post(f"{endpoint}/clauses")
    assert result.status_code == 200, result.text
    analysis = result.json()["current_analysis"]
    assert analysis["source_structure_id"] is None
    payment = next(item for item in analysis["clauses"] if item["clause_number"] == "1")
    assert payment["heading"] == "Payment Terms"
    assert payment["source_spans"]
    assert all(span["page_number"] is None for clause in analysis["clauses"] for span in clause["source_spans"])
    assert all(item["page_number"] is None for item in analysis["source_coverage"])


def test_clause_failed_retry_keeps_previous_success_and_get_reports_both(api, monkeypatch):
    client, factory, _ = api
    contract = upload_contract(
        client,
        contents=pdf_bytes_with_text(
            ["Preamble for the agreement.", "1. PAYMENT", "Payment is due within thirty days."]
        ),
    ).json()
    version = client.get(f"/api/contracts/{contract['id']}/versions").json()[0]
    endpoint = f"/api/contracts/{contract['id']}/versions/{version['id']}"
    assert client.post(f"{endpoint}/process").status_code == 200
    successful_state = client.post(f"{endpoint}/clauses").json()
    successful = successful_state["current_analysis"]
    assert successful["classification_ruleset_version"] is not None
    assert successful["classified_at"] is not None
    assert successful_state["analysis_history"][0]["id"] == successful["id"]

    def fail_segmentation(*_args, **_kwargs):
        raise RuntimeError("internal storage path must not be disclosed")

    monkeypatch.setattr(api_routes, "identify_clause_segments", fail_segmentation)
    failed = client.post(f"{endpoint}/clauses?retry=true")
    assert failed.status_code == 422
    assert "internal storage path" not in failed.text
    state = client.get(f"{endpoint}/clauses").json()
    assert state["status"] == "failed"
    assert state["current_analysis"]["id"] == successful["id"]
    assert state["current_analysis"]["clauses"] == successful["clauses"]
    assert [item["status"] for item in state["analysis_history"]] == ["failed", "completed"]

    with factory() as session:
        analyses = list(
            session.scalars(
                select(ContractVersionClauseAnalysis).where(
                    ContractVersionClauseAnalysis.contract_version_id == version["id"]
                )
            ).all()
        )
        assert len(analyses) == 2
        assert sum(item.status.value == "completed" for item in analyses) == 1
        assert sum(item.status.value == "failed" for item in analyses) == 1


def test_clause_api_rejects_invalid_span_before_persisting_and_is_version_scoped(api, monkeypatch):
    client, factory, _ = api
    contract = upload_contract(
        client, contents=pdf_bytes_with_text(["1. PAYMENT", "Fees are due."])
    ).json()
    version = client.get(f"/api/contracts/{contract['id']}/versions").json()[0]
    endpoint = f"/api/contracts/{contract['id']}/versions/{version['id']}"
    assert client.post(f"{endpoint}/process").status_code == 200

    def invalid_segments(blocks, _elements=()):
        return [ClauseSegment(
            segment_type="clause", source_order=0, text="invalid", clause_number="1",
            heading="Payment", boundary_confidence=0.9, uncertain=False,
            spans=(ClauseSourceSpan(source_block_id=blocks[0].id, start_char=0,
                                    end_char=len(blocks[0].text) + 1, span_order=0),),
        )]

    monkeypatch.setattr(api_routes, "identify_clause_segments", invalid_segments)
    response = client.post(f"{endpoint}/clauses")
    assert response.status_code == 422
    state = client.get(f"{endpoint}/clauses").json()
    assert state["status"] == "failed"
    assert state["current_analysis"] is None
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(ContractClause)) == 0

    wrong_contract = upload_contract(client, contents=PDF_BYTES).json()
    wrong = client.get(
        f"/api/contracts/{wrong_contract['id']}/versions/{version['id']}/clauses"
    )
    assert wrong.status_code == 404


def test_clause_analysis_is_isolated_between_versions_of_one_contract(api):
    client, factory, _ = api
    contract = upload_contract(
        client, contents=pdf_bytes_with_text(["1. PAYMENT", "Pay within thirty days."])
    ).json()
    first = client.get(f"/api/contracts/{contract['id']}/versions").json()[0]
    second_response = client.post(
        f"/api/contracts/{contract['id']}/versions",
        files={"file": ("agreement-v2.pdf", pdf_bytes_with_text(["1. NOTICES", "Send notice in writing."]), "application/pdf")},
    )
    assert second_response.status_code == 201, second_response.text
    second = second_response.json()

    for item in (first, second):
        endpoint = f"/api/contracts/{contract['id']}/versions/{item['id']}"
        assert client.post(f"{endpoint}/process").status_code == 200
        assert client.post(f"{endpoint}/clauses").json()["status"] == "completed"

    with factory() as session:
        analyses = list(session.scalars(select(ContractVersionClauseAnalysis)).all())
        assert {analysis.contract_version_id for analysis in analyses} == {first["id"], second["id"]}


def test_extraction_read_route_rejects_foreign_current_extraction_pointer():
    from datetime import datetime, timezone
    from types import SimpleNamespace

    from fastapi import HTTPException

    contract = Contract(id=1, title="Owner", status=ContractStatus.DRAFT)
    version = SimpleNamespace(
        id=8,
        contract_id=1,
        processing_status=DocumentProcessingStatus.COMPLETED,
        current_extraction_id=22,
    )
    foreign_extraction = SimpleNamespace(
        id=22,
        contract_version_id=9,
        extracted_at=datetime.now(timezone.utc),
        blocks=[SimpleNamespace()],
    )

    class FakeSession:
        def __init__(self):
            self.scalar_calls = 0

        def get(self, model, object_id):
            assert model is Contract and object_id == 1
            return contract

        def scalar(self, _query):
            self.scalar_calls += 1
            return version if self.scalar_calls == 1 else foreign_extraction

    with pytest.raises(HTTPException) as error:
        api_routes.get_contract_version_extraction(1, 8, FakeSession())
    assert error.value.status_code == 409


def test_successful_reextraction_supersedes_clause_results_and_preserves_history(api):
    client, factory, storage_root = api
    original = pdf_bytes_with_text(["1. PAYMENT", "Payment is due within thirty days."])
    contract = upload_contract(client, contents=original).json()
    version = client.get(f"/api/contracts/{contract['id']}/versions").json()[0]
    endpoint = f"/api/contracts/{contract['id']}/versions/{version['id']}"
    assert client.post(f"{endpoint}/process").status_code == 200
    first = client.post(f"{endpoint}/clauses").json()["current_analysis"]
    assert client.post(f"{endpoint}/clauses/classify").status_code == 200
    path = stored_path_for(factory, storage_root, version["id"])
    with factory() as session:
        row = session.get(ContractVersion, version["id"])
        assert row is not None
        row.processing_status = DocumentProcessingStatus.FAILED
        session.commit()

    replacement = pdf_bytes_with_text(["1. NOTICES", "Notice must be delivered in writing."])
    path.write_bytes(replacement)
    assert client.post(f"{endpoint}/process").status_code == 200
    state = client.get(f"{endpoint}/clauses").json()
    assert state["status"] == "pending"
    assert state["current_analysis"] is None
    assert state["analysis_history"][0]["id"] == first["id"]
    assert state["analysis_history"][0]["status"] == "superseded"
    assert state["analysis_history"][0]["source_coverage_status"] != "invalid"
    with factory() as session:
        historical = session.get(ContractVersionClauseAnalysis, first["id"])
        assert historical is not None
        assert historical.status is ClauseAnalysisStatus.SUPERSEDED
        assert historical.clauses
        assert historical.clauses[0].source_spans
        assert historical.ruleset_version == "1.1"
        assert historical.clauses[0].boundary_rule is not None
        assert historical.clauses[0].boundary_evidence is not None


def test_clause_classification_requires_segmentation_and_retries_deterministically(api):
    client, factory, _ = api
    contents = pdf_bytes_with_text(
        [
            "1. PAYMENT",
            "Customer shall pay each invoice within thirty days after receipt.",
            "2. REPRESENTATIONS",
            "Each party represents that its statements are true and correct.",
            "General introductory language retained for context.",
        ]
    )
    contract = upload_contract(client, contents=contents).json()
    version = client.get(f"/api/contracts/{contract['id']}/versions").json()[0]
    endpoint = f"/api/contracts/{contract['id']}/versions/{version['id']}"
    assert client.post(f"{endpoint}/process").status_code == 200
    blocked = client.post(f"{endpoint}/clauses/classify")
    assert blocked.status_code == 409

    segmented = client.post(f"{endpoint}/clauses")
    assert segmented.status_code == 200
    first = client.post(f"{endpoint}/clauses/classify")
    assert first.status_code == 200, first.text
    analysis = first.json()["current_analysis"]
    assert analysis["classification_ruleset_version"]
    assert analysis["classified_at"] is not None
    first_values = [
        (
            clause["category"],
            clause["classification_confidence"],
            clause["classification_rule"],
            clause["classification_evidence"],
        )
        for clause in analysis["clauses"]
    ]
    second = client.post(f"{endpoint}/clauses/classify")
    assert second.status_code == 200
    second_values = [
        (
            clause["category"],
            clause["classification_confidence"],
            clause["classification_rule"],
            clause["classification_evidence"],
        )
        for clause in second.json()["current_analysis"]["clauses"]
    ]
    assert first_values == second_values
    assert any(item[0] == "Payment" for item in first_values)
    assert any(item[0] == "Representations" for item in first_values)

    import app.routes as routes

    original = routes.enrich_clauses

    def fail(*_args, **_kwargs):
        raise ValueError("injected safe failure")

    routes.enrich_clauses = fail
    try:
        failed = client.post(f"{endpoint}/clauses/classify")
    finally:
        routes.enrich_clauses = original
    assert failed.status_code == 422
    after_failure = client.get(f"{endpoint}/clauses").json()["current_analysis"]
    after_values = [
        (
            clause["category"],
            clause["classification_confidence"],
            clause["classification_rule"],
            clause["classification_evidence"],
        )
        for clause in after_failure["clauses"]
    ]
    assert after_values == first_values
    with factory() as session:
        analysis = session.get(ContractVersionClauseAnalysis, after_failure["id"])
        assert analysis is not None
        assert analysis.classification_ruleset_version is not None
        assert all(clause.source_spans for clause in analysis.clauses)


def test_lawyer_clause_reviews_are_append_only_version_scoped_and_current_only(api):
    client, factory, storage_root = api
    contents = pdf_bytes_with_text(
        [
            "1. PAYMENT",
            "Customer will pay each undisputed invoice within thirty days.",
            "1.1 Late fees",
            "Overdue amounts accrue interest at one percent per month.",
            "2. NOTICES",
            "Notices must be delivered in writing.",
        ]
    )
    contract = upload_contract(client, contents=contents).json()
    first_version = client.get(f"/api/contracts/{contract['id']}/versions").json()[0]
    endpoint = f"/api/contracts/{contract['id']}/versions/{first_version['id']}"
    assert client.post(f"{endpoint}/process").status_code == 200
    analysis_response = client.post(f"{endpoint}/clauses")
    assert analysis_response.status_code == 200, analysis_response.text
    analysis = analysis_response.json()["current_analysis"]
    clauses = [item for item in analysis["clauses"] if item["segment_type"] == "clause"]
    assert len(clauses) >= 2
    target, nested = clauses[0], clauses[1]
    original = {
        "category": target["category"],
        "heading": target["heading"],
        "text": target["text"],
        "source_spans": target["source_spans"],
    }
    reviews_url = f"{endpoint}/clauses/{target['id']}/reviews"
    empty = client.get(reviews_url)
    assert empty.status_code == 200
    assert empty.json()["is_current"] is True
    assert empty.json()["review_status"] is None

    marked_reviewed = client.post(reviews_url, json={"review_status": "reviewed"})
    assert marked_reviewed.status_code == 200
    assert marked_reviewed.json()["corrections"] == {}
    assert marked_reviewed.json()["history"][0]["changed_fields"] == ["review_status"]

    saved = client.post(
        reviews_url,
        json={
            "review_status": "reviewed",
            "category": "Termination",
            "heading": "Corrected payment heading",
            "parent_clause_id": None,
            "corrected_text": "Lawyer-reviewed representation of this provision.",
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["corrections"]["category"] == "Termination"
    assert saved.json()["corrections"]["corrected_text"].startswith("Lawyer-reviewed")
    assert set(saved.json()["history"][1]["changed_fields"]) == {
        "category", "heading", "corrected_text"
    }

    second = client.post(
        reviews_url,
        json={"review_status": "needs_review", "heading": None},
    )
    assert second.status_code == 200
    assert second.json()["review_status"] == "needs_review"
    assert second.json()["corrections"]["category"] == "Termination"
    assert second.json()["corrections"]["heading"] is None
    assert len(second.json()["history"]) == 3

    # Corrected hierarchy is scoped to the analysis and cycle checked.
    invalid_parent = client.post(
        f"{endpoint}/clauses/{nested['id']}/reviews",
        json={"review_status": "reviewed", "parent_clause_id": 999999},
    )
    assert invalid_parent.status_code == 422
    assert client.post(
        f"{endpoint}/clauses/{nested['id']}/reviews",
        json={"review_status": "reviewed", "parent_clause_id": target["id"]},
    ).status_code == 200
    cycle = client.post(
        f"{endpoint}/clauses/{target['id']}/reviews",
        json={"review_status": "reviewed", "parent_clause_id": nested["id"]},
    )
    assert cycle.status_code == 422

    with factory() as session:
        stored = session.get(ContractClause, target["id"])
        assert stored is not None
        assert stored.category == original["category"]
        assert stored.heading == original["heading"]
        assert stored.text == original["text"]
        assert [
            (span.source_block_id, span.start_char, span.end_char)
            for span in stored.source_spans
        ] == [
            (span["source_block_id"], span["start_char"], span["end_char"])
            for span in original["source_spans"]
        ]
        assert session.scalar(select(func.count()).select_from(ContractClauseReviewEvent)) == 4

    # An id from this version cannot be read through another version endpoint.
    other_response = client.post(
        f"/api/contracts/{contract['id']}/versions",
        files={"file": ("agreement-v2.pdf", contents, "application/pdf")},
    )
    assert other_response.status_code == 201
    other_version = other_response.json()
    other_endpoint = f"/api/contracts/{contract['id']}/versions/{other_version['id']}"
    assert client.post(f"{other_endpoint}/process").status_code == 200
    assert client.get(f"{other_endpoint}/clauses/{target['id']}/reviews").status_code == 404

    path = stored_path_for(factory, storage_root, first_version["id"])
    with factory() as session:
        stored_version = session.get(ContractVersion, first_version["id"])
        assert stored_version is not None
        stored_version.processing_status = DocumentProcessingStatus.FAILED
        session.commit()
    path.write_bytes(pdf_bytes_with_text(["1. NOTICES", "Send every notice to the address below."]))
    assert client.post(f"{endpoint}/process").status_code == 200
    historical = client.get(reviews_url)
    assert historical.status_code == 200
    assert historical.json()["is_current"] is False
    rejected = client.post(
        reviews_url,
        json={"review_status": "reviewed", "heading": "Must not be saved"},
    )
    assert rejected.status_code == 409
    after_rejection = client.get(reviews_url).json()
    assert len(after_rejection["history"]) == 3
    assert after_rejection["corrections"]["heading"] is None
