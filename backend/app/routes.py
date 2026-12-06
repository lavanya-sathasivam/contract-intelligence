import logging
from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.db.session import get_db
from app.dependencies import get_storage
from app.document_extraction import DocumentExtractionError, extract_document
from app.metadata_suggestions import extract_document_text, suggest_metadata
from app.models import (
    Category,
    Client,
    Contract,
    ContractExtractionBlock,
    ContractStatus,
    ContractVersion,
    ContractVersionExtraction,
    DocumentProcessingStatus,
    Tag,
)
from app.schemas import (
    ClientCreate,
    ClientRead,
    ClientUpdate,
    CategoryCreate,
    CategoryRead,
    CategoryUpdate,
    ContractRead,
    MetadataSuggestionsRead,
    ContractTagUpdate,
    ContractUpdate,
    ContractVersionExtractionRead,
    ContractVersionRead,
    TagCreate,
    TagRead,
)
from app.storage import (
    DocumentStorageError,
    InvalidUploadError,
    LocalDocumentStorage,
    StoredDocument,
    StoredDocumentNotFoundError,
)


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")
Database = Annotated[Session, Depends(get_db)]
Storage = Annotated[LocalDocumentStorage, Depends(get_storage)]


def _contract_query():
    return select(Contract).options(
        selectinload(Contract.client),
        selectinload(Contract.category),
        selectinload(Contract.tags),
        selectinload(Contract.versions),
    )


def _contract_read(contract: Contract) -> ContractRead:
    return ContractRead(
        id=contract.id,
        title=contract.title,
        client_id=contract.client_id,
        client=contract.client,
        effective_date=contract.effective_date,
        expiration_date=contract.expiration_date,
        status=contract.status,
        category_id=contract.category_id,
        category=contract.category,
        tags=contract.tags,
        version_count=len(contract.versions),
        created_at=contract.created_at,
        updated_at=contract.updated_at,
    )


def _require_client(session: Session, client_id: int | None) -> Client | None:
    if client_id is None:
        return None
    client = session.get(Client, client_id)
    if client is None:
        raise HTTPException(status_code=404, detail="Client not found.")
    return client


def _require_category(session: Session, category_id: int | None) -> Category | None:
    if category_id is None:
        return None
    category = session.get(Category, category_id)
    if category is None:
        raise HTTPException(status_code=404, detail="Category not found.")
    return category


def _require_tags(session: Session, tag_ids: Sequence[int]) -> list[Tag]:
    if not tag_ids:
        return []
    tags = list(session.scalars(select(Tag).where(Tag.id.in_(tag_ids))).all())
    if len(tags) != len(tag_ids):
        found_ids = {tag.id for tag in tags}
        missing_ids = sorted(set(tag_ids) - found_ids)
        raise HTTPException(status_code=404, detail=f"Tags not found: {missing_ids}.")
    return tags


def _commit_or_conflict(session: Session, detail: str) -> None:
    try:
        session.commit()
    except IntegrityError as error:
        session.rollback()
        raise HTTPException(status_code=409, detail=detail) from error


def _store_upload(
    storage: LocalDocumentStorage, upload: UploadFile, contract_id: int
) -> StoredDocument:
    try:
        return storage.store(upload.file, upload.filename, contract_id)
    except InvalidUploadError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except DocumentStorageError as error:
        logger.exception("Document upload failed.")
        raise HTTPException(status_code=500, detail="The document could not be stored.") from error


def _download_version(
    storage: LocalDocumentStorage, version: ContractVersion
) -> FileResponse:
    try:
        path = storage.existing_file(version.storage_key)
    except DocumentStorageError as error:
        logger.exception("Stored document retrieval failed.")
        raise HTTPException(status_code=500, detail="The document could not be retrieved.") from error
    if path is None:
        raise HTTPException(status_code=404, detail="Stored document not found.")
    return FileResponse(
        path=path,
        media_type=version.content_type,
        filename=version.original_filename,
    )


def _add_version(
    session: Session, contract: Contract, stored: StoredDocument, version_number: int
) -> ContractVersion:
    version = ContractVersion(
        contract_id=contract.id,
        version_number=version_number,
        original_filename=stored.original_filename,
        storage_key=stored.storage_key,
        content_type=stored.content_type,
        file_size=stored.file_size,
        sha256=stored.sha256,
    )
    session.add(version)
    return version


@router.post("/clients", response_model=ClientRead, status_code=status.HTTP_201_CREATED)
def create_client(payload: ClientCreate, session: Database) -> Client:
    client = Client(name=payload.name)
    session.add(client)
    _commit_or_conflict(session, "A client with this name already exists.")
    session.refresh(client)
    return client


@router.get("/clients", response_model=list[ClientRead])
def list_clients(session: Database) -> list[Client]:
    return list(session.scalars(select(Client).order_by(Client.name)).all())


@router.get("/clients/{client_id}", response_model=ClientRead)
def get_client(client_id: int, session: Database) -> Client:
    client = session.get(Client, client_id)
    if client is None:
        raise HTTPException(status_code=404, detail="Client not found.")
    return client


@router.patch("/clients/{client_id}", response_model=ClientRead)
def update_client(client_id: int, payload: ClientUpdate, session: Database) -> Client:
    client = session.get(Client, client_id)
    if client is None:
        raise HTTPException(status_code=404, detail="Client not found.")
    client.name = payload.name
    _commit_or_conflict(session, "A client with this name already exists.")
    session.refresh(client)
    return client


@router.post(
    "/contracts/suggestions",
    response_model=MetadataSuggestionsRead,
    summary="Suggest contract metadata from an uploaded document",
    description=(
        "Returns deterministic document-derived suggestions only. This endpoint does not "
        "create or update a contract; users must review and confirm values separately."
    ),
)
def suggest_contract_metadata(
    file: Annotated[UploadFile, File(description="PDF or DOCX contract document")],
) -> MetadataSuggestionsRead:
    try:
        text = extract_document_text(file.file, file.filename)
    except InvalidUploadError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return MetadataSuggestionsRead(suggestions=suggest_metadata(text))


@router.post("/contracts", response_model=ContractRead, status_code=status.HTTP_201_CREATED)
def create_contract(
    session: Database,
    storage: Storage,
    file: Annotated[UploadFile, File(description="PDF or DOCX contract document")],
    title: Annotated[str, Form(min_length=1, max_length=500)],
    status_value: Annotated[ContractStatus, Form(alias="status")],
    client_id: Annotated[int | None, Form(ge=1)] = None,
    effective_date: Annotated[date | None, Form()] = None,
    expiration_date: Annotated[date | None, Form()] = None,
    category_id: Annotated[int | None, Form(ge=1)] = None,
    tag_ids: Annotated[list[int] | None, Form()] = None,
) -> ContractRead:
    clean_title = title.strip()
    if not clean_title:
        raise HTTPException(status_code=422, detail="title must not be blank.")
    selected_tag_ids = tag_ids or []
    if len(selected_tag_ids) != len(set(selected_tag_ids)) or any(
        tag_id < 1 for tag_id in selected_tag_ids
    ):
        raise HTTPException(status_code=422, detail="tag_ids must be unique positive integers.")

    client = _require_client(session, client_id)
    category = _require_category(session, category_id)
    tags = _require_tags(session, selected_tag_ids)
    contract = Contract(
        title=clean_title,
        client=client,
        effective_date=effective_date,
        expiration_date=expiration_date,
        status=status_value,
        category=category,
        tags=tags,
    )
    stored: StoredDocument | None = None
    try:
        session.add(contract)
        session.flush()
        stored = _store_upload(storage, file, contract.id)
        _add_version(session, contract, stored, 1)
        session.commit()
    except Exception:
        session.rollback()
        if stored is not None:
            storage.remove_new_file(stored.storage_key)
        raise

    session.refresh(contract)
    return _contract_read(contract)


@router.get("/contracts", response_model=list[ContractRead])
def list_contracts(
    session: Database,
    q: Annotated[str | None, Query(description="Search contract titles and client names.")] = None,
    client_id: Annotated[int | None, Query(ge=1)] = None,
    effective_date_from: date | None = None,
    effective_date_to: date | None = None,
    expiration_date_from: date | None = None,
    expiration_date_to: date | None = None,
    contract_status: Annotated[ContractStatus | None, Query(alias="status")] = None,
    category_id: Annotated[int | None, Query(ge=1)] = None,
    tag_ids: Annotated[list[int] | None, Query(description="Match any supplied tag ID.")] = None,
) -> list[ContractRead]:
    if effective_date_from and effective_date_to and effective_date_from > effective_date_to:
        raise HTTPException(status_code=422, detail="effective_date_from must not be after effective_date_to.")
    if expiration_date_from and expiration_date_to and expiration_date_from > expiration_date_to:
        raise HTTPException(status_code=422, detail="expiration_date_from must not be after expiration_date_to.")
    if tag_ids and any(tag_id < 1 for tag_id in tag_ids):
        raise HTTPException(status_code=422, detail="tag_ids must be positive integers.")

    statement = _contract_query()
    if q and q.strip():
        term = f"%{q.strip()}%"
        statement = statement.join(Contract.client, isouter=True).where(
            or_(Contract.title.ilike(term), Client.name.ilike(term))
        )
    if client_id is not None:
        statement = statement.where(Contract.client_id == client_id)
    if effective_date_from is not None:
        statement = statement.where(Contract.effective_date >= effective_date_from)
    if effective_date_to is not None:
        statement = statement.where(Contract.effective_date <= effective_date_to)
    if expiration_date_from is not None:
        statement = statement.where(Contract.expiration_date >= expiration_date_from)
    if expiration_date_to is not None:
        statement = statement.where(Contract.expiration_date <= expiration_date_to)
    if contract_status is not None:
        statement = statement.where(Contract.status == contract_status)
    if category_id is not None:
        statement = statement.where(Contract.category_id == category_id)
    if tag_ids:
        statement = statement.where(Contract.tags.any(Tag.id.in_(tag_ids)))

    contracts = session.scalars(statement.order_by(Contract.id)).unique().all()
    return [_contract_read(contract) for contract in contracts]


@router.get("/contracts/{contract_id}", response_model=ContractRead)
def get_contract(contract_id: int, session: Database) -> ContractRead:
    contract = session.scalar(_contract_query().where(Contract.id == contract_id))
    if contract is None:
        raise HTTPException(status_code=404, detail="Contract not found.")
    return _contract_read(contract)


@router.patch("/contracts/{contract_id}", response_model=ContractRead)
def update_contract(
    contract_id: int, payload: ContractUpdate, session: Database
) -> ContractRead:
    contract = session.scalar(_contract_query().where(Contract.id == contract_id))
    if contract is None:
        raise HTTPException(status_code=404, detail="Contract not found.")

    changes = payload.model_dump(exclude_unset=True)
    if "title" in changes:
        title = changes["title"]
        if title is None or not title.strip():
            raise HTTPException(status_code=422, detail="title must not be blank.")
        contract.title = title.strip()
    if "client_id" in changes:
        contract.client = _require_client(session, changes["client_id"])
    if "effective_date" in changes:
        contract.effective_date = changes["effective_date"]
    if "expiration_date" in changes:
        contract.expiration_date = changes["expiration_date"]
    if "status" in changes:
        if changes["status"] is None:
            raise HTTPException(status_code=422, detail="status cannot be null.")
        contract.status = changes["status"]
    if "category_id" in changes:
        contract.category = _require_category(session, changes["category_id"])
    if "tag_ids" in changes:
        contract.tags = _require_tags(session, changes["tag_ids"] or [])

    _commit_or_conflict(session, "The contract update conflicts with existing data.")
    session.refresh(contract)
    return _contract_read(contract)


@router.put("/contracts/{contract_id}/tags", response_model=ContractRead)
def replace_contract_tags(
    contract_id: int, payload: ContractTagUpdate, session: Database
) -> ContractRead:
    contract = session.scalar(_contract_query().where(Contract.id == contract_id))
    if contract is None:
        raise HTTPException(status_code=404, detail="Contract not found.")
    contract.tags = _require_tags(session, payload.tag_ids)
    _commit_or_conflict(session, "The contract tag update conflicts with existing data.")
    session.refresh(contract)
    return _contract_read(contract)


@router.post(
    "/contracts/{contract_id}/versions",
    response_model=ContractVersionRead,
    status_code=status.HTTP_201_CREATED,
)
def upload_contract_version(
    contract_id: int,
    session: Database,
    storage: Storage,
    file: Annotated[UploadFile, File(description="PDF or DOCX contract document")],
) -> ContractVersionRead:
    contract = session.scalar(
        select(Contract).where(Contract.id == contract_id).with_for_update()
    )
    if contract is None:
        raise HTTPException(status_code=404, detail="Contract not found.")

    current_version = session.scalar(
        select(func.max(ContractVersion.version_number)).where(
            ContractVersion.contract_id == contract_id
        )
    )
    stored = _store_upload(storage, file, contract_id)
    version = _add_version(session, contract, stored, (current_version or 0) + 1)
    try:
        session.commit()
    except Exception:
        session.rollback()
        storage.remove_new_file(stored.storage_key)
        raise
    session.refresh(version)
    return ContractVersionRead.model_validate(version)


@router.get("/contracts/{contract_id}/versions", response_model=list[ContractVersionRead])
def list_contract_versions(contract_id: int, session: Database) -> list[ContractVersionRead]:
    if session.get(Contract, contract_id) is None:
        raise HTTPException(status_code=404, detail="Contract not found.")
    versions = session.scalars(
        select(ContractVersion)
        .where(ContractVersion.contract_id == contract_id)
        .order_by(ContractVersion.version_number)
    ).all()
    return [ContractVersionRead.model_validate(version) for version in versions]


@router.get("/contracts/{contract_id}/download", response_class=FileResponse)
def download_original_document(
    contract_id: int, session: Database, storage: Storage
) -> FileResponse:
    contract = session.get(Contract, contract_id)
    if contract is None:
        raise HTTPException(status_code=404, detail="Contract not found.")
    original_version = session.scalar(
        select(ContractVersion).where(
            ContractVersion.contract_id == contract_id,
            ContractVersion.version_number == 1,
        )
    )
    if original_version is None:
        raise HTTPException(status_code=404, detail="Original contract document not found.")
    return _download_version(storage, original_version)


@router.get(
    "/contracts/{contract_id}/versions/{version_id}/download",
    response_class=FileResponse,
)
def download_contract_version(
    contract_id: int, version_id: int, session: Database, storage: Storage
) -> FileResponse:
    if session.get(Contract, contract_id) is None:
        raise HTTPException(status_code=404, detail="Contract not found.")
    version = session.scalar(
        select(ContractVersion).where(
            ContractVersion.id == version_id,
            ContractVersion.contract_id == contract_id,
        )
    )
    if version is None:
        raise HTTPException(status_code=404, detail="Contract version not found.")
    return _download_version(storage, version)


@router.post(
    "/contracts/{contract_id}/versions/{version_id}/process",
    response_model=ContractVersionRead,
)
def process_contract_version(
    contract_id: int, version_id: int, session: Database, storage: Storage
) -> ContractVersionRead:
    if session.get(Contract, contract_id) is None:
        raise HTTPException(status_code=404, detail="Contract not found.")
    version = session.scalar(
        select(ContractVersion)
        .where(
            ContractVersion.id == version_id,
            ContractVersion.contract_id == contract_id,
        )
        .with_for_update()
    )
    if version is None:
        raise HTTPException(status_code=404, detail="Contract version not found.")
    extraction = session.scalar(
        select(ContractVersionExtraction).where(
            ContractVersionExtraction.contract_version_id == version.id
        )
    )
    if version.processing_status is DocumentProcessingStatus.COMPLETED:
        if extraction is None or extraction.extracted_at is None:
            raise HTTPException(
                status_code=409,
                detail="The completed extraction result is unavailable.",
            )
        has_blocks = session.scalar(
            select(ContractExtractionBlock.id)
            .where(ContractExtractionBlock.extraction_id == extraction.id)
            .limit(1)
        )
        if has_blocks is None:
            raise HTTPException(
                status_code=409,
                detail="The completed extraction result is unavailable.",
            )
        return ContractVersionRead.model_validate(version)
    if version.processing_status not in {
        DocumentProcessingStatus.PENDING,
        DocumentProcessingStatus.FAILED,
    }:
        raise HTTPException(
            status_code=409,
            detail=f"Processing cannot start from '{version.processing_status}' status.",
        )
    if extraction is None:
        extraction = ContractVersionExtraction(contract_version_id=version.id)
        session.add(extraction)
        session.flush()

    version.processing_status = DocumentProcessingStatus.PROCESSING
    version.processing_started_at = datetime.now(UTC)
    version.processing_completed_at = None
    version.processing_error = None
    extraction.error = None
    session.commit()

    try:
        document_path = storage.validate_existing_document(
            version.storage_key, version.original_filename, version.content_type
        )
    except StoredDocumentNotFoundError as error:
        return _record_processing_failure(
            session, version, extraction, "The stored document is missing.", 404, error
        )
    except InvalidUploadError as error:
        return _record_processing_failure(
            session, version, extraction, str(error), 422, error
        )
    except DocumentStorageError as error:
        logger.exception("Document processing could not access stored content.")
        return _record_processing_failure(
            session,
            version,
            extraction,
            "The stored document could not be accessed.",
            503,
            error,
        )
    try:
        blocks = extract_document(document_path, version.content_type)
    except DocumentExtractionError as error:
        return _record_processing_failure(
            session, version, extraction, str(error), 422, error
        )

    session.execute(
        delete(ContractExtractionBlock).where(
            ContractExtractionBlock.extraction_id == extraction.id
        )
    )
    session.add_all(
        [
            ContractExtractionBlock(
                extraction_id=extraction.id,
                block_index=block.block_index,
                block_type=block.block_type,
                page_number=block.page_number,
                text=block.text,
            )
            for block in blocks
        ]
    )
    extracted_at = datetime.now(UTC)
    extraction.extracted_at = extracted_at
    extraction.error = None
    version.processing_status = DocumentProcessingStatus.COMPLETED
    version.processing_completed_at = extracted_at
    version.processing_error = None
    session.commit()
    session.refresh(version)
    return ContractVersionRead.model_validate(version)


@router.get(
    "/contracts/{contract_id}/versions/{version_id}/extraction",
    response_model=ContractVersionExtractionRead,
)
def get_contract_version_extraction(
    contract_id: int, version_id: int, session: Database
) -> ContractVersionExtractionRead:
    if session.get(Contract, contract_id) is None:
        raise HTTPException(status_code=404, detail="Contract not found.")
    version = session.scalar(
        select(ContractVersion).where(
            ContractVersion.id == version_id,
            ContractVersion.contract_id == contract_id,
        )
    )
    if version is None:
        raise HTTPException(status_code=404, detail="Contract version not found.")
    if version.processing_status is DocumentProcessingStatus.PENDING:
        raise HTTPException(status_code=409, detail="Document extraction has not started.")
    if version.processing_status is DocumentProcessingStatus.PROCESSING:
        raise HTTPException(status_code=409, detail="Document extraction is in progress.")
    if version.processing_status is DocumentProcessingStatus.FAILED:
        raise HTTPException(
            status_code=422,
            detail=version.processing_error or "Document extraction failed.",
        )

    extraction = session.scalar(
        select(ContractVersionExtraction)
        .options(selectinload(ContractVersionExtraction.blocks))
        .where(ContractVersionExtraction.contract_version_id == version.id)
    )
    if (
        extraction is None
        or extraction.extracted_at is None
        or not extraction.blocks
    ):
        raise HTTPException(
            status_code=409, detail="The completed extraction result is unavailable."
        )
    return ContractVersionExtractionRead(
        contract_id=contract_id,
        version_id=version.id,
        status=version.processing_status,
        extracted_at=extraction.extracted_at,
        error=extraction.error,
        blocks=extraction.blocks,
    )


def _record_processing_failure(
    session: Session,
    version: ContractVersion,
    extraction: ContractVersionExtraction,
    reason: str,
    response_status: int,
    error: Exception,
) -> NoReturn:
    version.processing_status = DocumentProcessingStatus.FAILED
    version.processing_completed_at = datetime.now(UTC)
    version.processing_error = reason
    extraction.error = reason
    session.commit()
    raise HTTPException(status_code=response_status, detail=reason) from error


@router.post(
    "/categories", response_model=CategoryRead, status_code=status.HTTP_201_CREATED
)
def create_category(payload: CategoryCreate, session: Database) -> Category:
    category = Category(name=payload.name)
    session.add(category)
    _commit_or_conflict(session, "A category with this name already exists.")
    session.refresh(category)
    return category


@router.get("/categories", response_model=list[CategoryRead])
def list_categories(session: Database) -> list[Category]:
    return list(session.scalars(select(Category).order_by(Category.name)).all())


@router.patch("/categories/{category_id}", response_model=CategoryRead)
def update_category(
    category_id: int, payload: CategoryUpdate, session: Database
) -> Category:
    category = session.get(Category, category_id)
    if category is None:
        raise HTTPException(status_code=404, detail="Category not found.")
    category.name = payload.name
    _commit_or_conflict(session, "A category with this name already exists.")
    session.refresh(category)
    return category


@router.post("/tags", response_model=TagRead, status_code=status.HTTP_201_CREATED)
def create_tag(payload: TagCreate, session: Database) -> Tag:
    tag = Tag(name=payload.name)
    session.add(tag)
    _commit_or_conflict(session, "A tag with this name already exists.")
    session.refresh(tag)
    return tag


@router.get("/tags", response_model=list[TagRead])
def list_tags(session: Database) -> list[Tag]:
    return list(session.scalars(select(Tag).order_by(Tag.name)).all())
