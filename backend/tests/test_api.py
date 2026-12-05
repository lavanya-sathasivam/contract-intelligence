from datetime import date
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import get_db
from app.dependencies import get_storage
from app.main import app
from app.models import Category, Client, Contract, ContractVersion, Tag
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
    stream_lines = ["BT", "/F1 12 Tf", "72 720 Td"]
    for index, line in enumerate(lines):
        if index:
            stream_lines.append("0 -18 Td")
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream_lines.append(f"({escaped}) Tj")
    stream_lines.append("ET")
    stream = "\n".join(stream_lines).encode("ascii")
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
