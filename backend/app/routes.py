import logging
from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.db.session import get_db
from app.dependencies import get_storage
from app.document_extraction import DocumentExtractionError, extract_document
from app.clause_segmentation import (
    CLAUSE_SEGMENTATION_RULESET_VERSION,
    ClauseSegmentationError,
    assess_source_coverage,
    identify_clause_segments,
)
from app.clause_intelligence import (
    CLAUSE_INTELLIGENCE_RULESET_VERSION,
    enrich_clauses,
)
from app.document_structure import (
    StructureRecognitionError,
    recognize_document_structure,
)
from app.document_normalization import (
    NORMALIZATION_RULESET_VERSION,
    ExtractionQualityError,
    TextNormalizationError,
    assess_extraction_quality,
    normalize_extraction_blocks,
)
from app.metadata_suggestions import extract_document_text, suggest_metadata
from app.models import (
    Category,
    Client,
    Contract,
    ClauseAnalysisStatus,
    ClauseClassificationStatus,
    ClauseSegmentType,
    ContractClause,
    ContractClauseReviewEvent,
    ContractClauseSourceSpan,
    ContractExtractionBlock,
    ContractNormalizedBlock,
    ContractNormalizedBlockStructureElement,
    ContractQualityWarning,
    ContractStructureElement,
    ContractStatus,
    ContractVersion,
    ContractVersionClauseAnalysis,
    ContractVersionExtraction,
    ContractVersionNormalization,
    ContractVersionQualityAssessment,
    ContractVersionStructure,
    DocumentProcessingStatus,
    StructureRecognitionStatus,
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
    ContractStructureElementRead,
    ContractVersionStructureRead,
    ContractNormalizedBlockRead,
    ContractVersionNormalizationRead,
    ContractQualityWarningRead,
    ContractVersionQualityAssessmentRead,
    ContractSourceBlockCoverageRead,
    ContractSourceCoverageRangeRead,
    ContractVersionClauseAnalysisRead,
    ContractVersionClauseStatusRead,
    ContractClauseReviewInput,
    ContractClauseReviewEventRead,
    ContractClauseReviewRead,
    ContractVersionClauseReviewsRead,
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
    extraction = (
        session.get(ContractVersionExtraction, version.current_extraction_id)
        if version.current_extraction_id is not None
        else None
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
    # Each extraction attempt has its own immutable output row. The current pointer
    # advances only after extraction and block persistence succeed.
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

    _invalidate_version_quality_results(session, version.id)
    session.add_all(
        [
            ContractExtractionBlock(
                extraction_id=extraction.id,
                block_index=block.block_index,
                block_type=block.block_type,
                page_number=block.page_number,
                text=block.text,
                paragraph_style=block.paragraph_style,
                list_format=block.list_format,
                list_level=block.list_level,
            )
            for block in blocks
        ]
    )
    extracted_at = datetime.now(UTC)
    extraction.extracted_at = extracted_at
    extraction.error = None
    version.current_extraction_id = extraction.id
    version.processing_status = DocumentProcessingStatus.COMPLETED
    version.processing_completed_at = extracted_at
    version.processing_error = None
    session.execute(
        update(ContractVersionClauseAnalysis)
        .where(
            ContractVersionClauseAnalysis.contract_version_id == version.id,
            ContractVersionClauseAnalysis.source_extraction_id != extraction.id,
            ContractVersionClauseAnalysis.status != ClauseAnalysisStatus.SUPERSEDED,
        )
        .values(status=ClauseAnalysisStatus.SUPERSEDED)
    )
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
    if (
        version.processing_status is DocumentProcessingStatus.FAILED
        and version.current_extraction_id is None
    ):
        raise HTTPException(
            status_code=422,
            detail=version.processing_error or "Document extraction failed.",
        )

    extraction = session.scalar(
        select(ContractVersionExtraction)
        .options(selectinload(ContractVersionExtraction.blocks))
        .where(ContractVersionExtraction.id == version.current_extraction_id)
    )
    if extraction is not None and extraction.contract_version_id != version.id:
        raise HTTPException(
            status_code=409,
            detail="The current extraction does not belong to this contract version.",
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
        error=(
            version.processing_error
            if version.processing_status is DocumentProcessingStatus.FAILED
            else extraction.error
        ),
        blocks=extraction.blocks,
    )


@router.post(
    "/contracts/{contract_id}/versions/{version_id}/structure",
    response_model=ContractVersionStructureRead,
)
def recognize_contract_version_structure(
    contract_id: int, version_id: int, session: Database
) -> ContractVersionStructureRead:
    version, extraction = _completed_version_extraction(
        session, contract_id, version_id, lock_version=True
    )
    structure = session.scalar(
        select(ContractVersionStructure)
        .options(selectinload(ContractVersionStructure.elements))
        .where(
            ContractVersionStructure.contract_version_id == version.id,
            ContractVersionStructure.source_extraction_id == extraction.id,
        )
        .with_for_update()
    )
    if structure is not None and structure.source_extraction_id != extraction.id:
        raise HTTPException(
            status_code=409,
            detail="The structure result does not match the completed extraction.",
        )
    if structure is not None:
        if structure.status is StructureRecognitionStatus.PROCESSING:
            raise HTTPException(
                status_code=409, detail="Structure recognition is in progress."
            )
        if (
            structure.status is StructureRecognitionStatus.COMPLETED
            and structure.elements
        ):
            return _structure_read(contract_id, version.id, structure)
        structure.status = StructureRecognitionStatus.PROCESSING
        structure.started_at = datetime.now(UTC)
        structure.recognized_at = None
        structure.error = None
    else:
        structure = ContractVersionStructure(
            contract_version_id=version.id,
            source_extraction_id=extraction.id,
            status=StructureRecognitionStatus.PROCESSING,
            started_at=datetime.now(UTC),
        )
        session.add(structure)

    session.commit()

    try:
        recognized = recognize_document_structure(extraction.blocks)
    except StructureRecognitionError as error:
        return _record_structure_failure(
            session, structure, str(error), status.HTTP_422_UNPROCESSABLE_CONTENT, error
        )
    if not recognized:
        error = StructureRecognitionError(
            "No usable document structure was recognized."
        )
        return _record_structure_failure(
            session, structure, str(error), status.HTTP_422_UNPROCESSABLE_CONTENT, error
        )

    for existing_element in reversed(structure.elements):
        session.delete(existing_element)
    session.flush()

    elements: list[ContractStructureElement] = []
    for item in recognized:
        parent = (
            elements[item.parent_index]
            if item.parent_index is not None
            else None
        )
        element = ContractStructureElement(
            structure_id=structure.id,
            source_block_id=item.source_block_id,
            block_order=item.block_order,
            element_order=item.element_order,
            element_type=item.element_type,
            text=item.text,
            section_number=item.section_number,
            parent=parent,
            hierarchy_level=item.hierarchy_level,
            page_number=item.page_number,
            confidence=item.confidence,
            uncertain=item.uncertain,
        )
        elements.append(element)
    session.add_all(elements)
    structure.status = StructureRecognitionStatus.COMPLETED
    structure.recognized_at = datetime.now(UTC)
    structure.error = None
    session.commit()
    structure = session.scalar(
        select(ContractVersionStructure)
        .options(selectinload(ContractVersionStructure.elements))
        .execution_options(populate_existing=True)
        .where(ContractVersionStructure.id == structure.id)
    )
    if structure is None:
        raise HTTPException(
            status_code=500, detail="The completed structure result is unavailable."
        )
    return _structure_read(contract_id, version.id, structure)


@router.get(
    "/contracts/{contract_id}/versions/{version_id}/structure",
    response_model=ContractVersionStructureRead,
)
def get_contract_version_structure(
    contract_id: int, version_id: int, session: Database
) -> ContractVersionStructureRead:
    version, extraction = _completed_version_extraction(
        session, contract_id, version_id
    )
    structure = session.scalar(
        select(ContractVersionStructure)
        .options(selectinload(ContractVersionStructure.elements))
        .where(
            ContractVersionStructure.contract_version_id == version.id,
            ContractVersionStructure.source_extraction_id == extraction.id,
        )
    )
    if structure is None:
        return ContractVersionStructureRead(
            contract_id=contract_id,
            version_id=version.id,
            source_extraction_id=extraction.id,
            status=StructureRecognitionStatus.PENDING,
            error=None,
            started_at=None,
            recognized_at=None,
            elements=[],
        )
    if structure.status is StructureRecognitionStatus.PROCESSING:
        raise HTTPException(
            status_code=409, detail="Structure recognition is in progress."
        )
    if structure.status is StructureRecognitionStatus.FAILED:
        raise HTTPException(
            status_code=422,
            detail=structure.error or "Document structure recognition failed.",
        )
    if not structure.elements:
        raise HTTPException(
            status_code=409, detail="The completed structure result is unavailable."
        )
    return _structure_read(contract_id, version.id, structure)


@router.post(
    "/contracts/{contract_id}/versions/{version_id}/normalize",
    response_model=ContractVersionNormalizationRead,
)
def normalize_contract_version(
    contract_id: int, version_id: int, session: Database
) -> ContractVersionNormalizationRead:
    version, extraction = _completed_version_extraction(
        session,
        contract_id,
        version_id,
        allow_empty_blocks=True,
        lock_version=True,
    )
    source_structure = _available_structure(session, version, extraction)
    normalization = session.scalar(
        select(ContractVersionNormalization)
        .options(
            selectinload(ContractVersionNormalization.blocks).selectinload(
                ContractNormalizedBlock.source_structure_elements
            )
        )
        .where(ContractVersionNormalization.contract_version_id == version.id)
        .with_for_update()
    )
    if (
        normalization is not None
        and normalization.status is DocumentProcessingStatus.PROCESSING
    ):
        raise HTTPException(status_code=409, detail="Text normalization is in progress.")
    if normalization is None:
        normalization = ContractVersionNormalization(
            contract_version_id=version.id,
            source_extraction_id=extraction.id,
            status=DocumentProcessingStatus.PROCESSING,
            ruleset_version=NORMALIZATION_RULESET_VERSION,
            started_at=datetime.now(UTC),
        )
        session.add(normalization)
    else:
        if normalization.source_extraction_id != extraction.id:
            raise HTTPException(
                status_code=409,
                detail="The normalization result does not match the completed extraction.",
            )
        normalization.status = DocumentProcessingStatus.PROCESSING
        normalization.started_at = datetime.now(UTC)
        normalization.error = None
    session.commit()

    try:
        normalized_blocks = normalize_extraction_blocks(
            extraction.blocks,
            source_structure.elements if source_structure is not None else (),
        )
    except TextNormalizationError as error:
        return _record_normalization_failure(
            session, normalization, str(error), error
        )

    for existing_block in list(normalization.blocks):
        session.delete(existing_block)
    session.flush()
    persisted_blocks = [
        ContractNormalizedBlock(
            normalization_id=normalization.id,
            source_extraction_block_id=block.source_extraction_block_id,
            unit_index=block.unit_index,
            block_order=block.block_order,
            block_type=block.block_type,
            page_number=block.page_number,
            normalized_text=block.normalized_text,
            source_structure_elements=[
                ContractNormalizedBlockStructureElement(
                    structure_element_id=element_id,
                    element_order=element_order,
                )
                for element_order, element_id in enumerate(
                    block.source_structure_element_ids
                )
            ],
        )
        for block in normalized_blocks
    ]
    session.add_all(persisted_blocks)
    normalization.source_structure_id = (
        source_structure.id if source_structure is not None else None
    )
    normalization.ruleset_version = NORMALIZATION_RULESET_VERSION
    normalization.status = DocumentProcessingStatus.COMPLETED
    normalization.completed_at = datetime.now(UTC)
    normalization.error = None
    session.commit()
    normalization = session.scalar(
        select(ContractVersionNormalization)
        .options(
            selectinload(ContractVersionNormalization.blocks).selectinload(
                ContractNormalizedBlock.source_structure_elements
            )
        )
        .execution_options(populate_existing=True)
        .where(ContractVersionNormalization.id == normalization.id)
    )
    if normalization is None:
        raise HTTPException(
            status_code=500, detail="The normalized result is unavailable."
        )
    return _normalization_read(contract_id, version.id, normalization)


@router.get(
    "/contracts/{contract_id}/versions/{version_id}/normalization",
    response_model=ContractVersionNormalizationRead,
)
def get_contract_version_normalization(
    contract_id: int, version_id: int, session: Database
) -> ContractVersionNormalizationRead:
    version, extraction = _completed_version_extraction(
        session, contract_id, version_id, allow_empty_blocks=True
    )
    normalization = session.scalar(
        select(ContractVersionNormalization)
        .options(
            selectinload(ContractVersionNormalization.blocks).selectinload(
                ContractNormalizedBlock.source_structure_elements
            )
        )
        .where(ContractVersionNormalization.contract_version_id == version.id)
    )
    source_structure = _available_structure(session, version, extraction)
    if normalization is None or (
        normalization.status is DocumentProcessingStatus.COMPLETED
        and _result_is_stale(normalization.completed_at, extraction.extracted_at)
    ):
        return ContractVersionNormalizationRead(
            contract_id=contract_id,
            version_id=version.id,
            source_extraction_id=extraction.id,
            source_structure_id=(
                source_structure.id if source_structure is not None else None
            ),
            status=DocumentProcessingStatus.PENDING,
            error=None,
            ruleset_version=NORMALIZATION_RULESET_VERSION,
            started_at=None,
            completed_at=None,
            blocks=[],
        )
    return _normalization_read(contract_id, version.id, normalization)


@router.post(
    "/contracts/{contract_id}/versions/{version_id}/quality",
    response_model=ContractVersionQualityAssessmentRead,
)
def assess_contract_version_quality(
    contract_id: int, version_id: int, session: Database
) -> ContractVersionQualityAssessmentRead:
    version, extraction = _completed_version_extraction(
        session,
        contract_id,
        version_id,
        allow_empty_blocks=True,
        lock_version=True,
    )
    source_structure = _available_structure(session, version, extraction)
    assessment = session.scalar(
        select(ContractVersionQualityAssessment)
        .options(selectinload(ContractVersionQualityAssessment.warnings))
        .where(ContractVersionQualityAssessment.contract_version_id == version.id)
        .with_for_update()
    )
    if (
        assessment is not None
        and assessment.status is DocumentProcessingStatus.PROCESSING
    ):
        raise HTTPException(
            status_code=409, detail="Extraction quality assessment is in progress."
        )
    if assessment is None:
        assessment = ContractVersionQualityAssessment(
            contract_version_id=version.id,
            source_extraction_id=extraction.id,
            status=DocumentProcessingStatus.PROCESSING,
            block_count=0,
            non_whitespace_char_count=0,
            started_at=datetime.now(UTC),
        )
        session.add(assessment)
    else:
        if assessment.source_extraction_id != extraction.id:
            raise HTTPException(
                status_code=409,
                detail="The quality result does not match the completed extraction.",
            )
        assessment.status = DocumentProcessingStatus.PROCESSING
        assessment.started_at = datetime.now(UTC)
        assessment.error = None
    session.commit()

    try:
        result = assess_extraction_quality(
            extraction.blocks,
            source_structure.elements if source_structure is not None else (),
        )
    except ExtractionQualityError as error:
        return _record_quality_failure(session, assessment, str(error), error)

    for existing_warning in list(assessment.warnings):
        session.delete(existing_warning)
    session.flush()
    assessment.source_structure_id = (
        source_structure.id if source_structure is not None else None
    )
    assessment.quality_level = result.quality_level
    assessment.block_count = result.block_count
    assessment.non_whitespace_char_count = result.non_whitespace_char_count
    assessment.assessed_at = datetime.now(UTC)
    assessment.status = DocumentProcessingStatus.COMPLETED
    assessment.error = None
    assessment.warnings = [
        ContractQualityWarning(
            warning_index=warning_index,
            code=warning.code,
            severity=warning.severity,
            explanation=warning.explanation,
            source_extraction_block_id=warning.source_extraction_block_id,
            page_number=warning.page_number,
        )
        for warning_index, warning in enumerate(result.warnings)
    ]
    session.commit()
    assessment = session.scalar(
        select(ContractVersionQualityAssessment)
        .options(selectinload(ContractVersionQualityAssessment.warnings))
        .execution_options(populate_existing=True)
        .where(ContractVersionQualityAssessment.id == assessment.id)
    )
    if assessment is None:
        raise HTTPException(
            status_code=500, detail="The extraction quality result is unavailable."
        )
    return _quality_assessment_read(contract_id, version.id, assessment)


@router.get(
    "/contracts/{contract_id}/versions/{version_id}/quality",
    response_model=ContractVersionQualityAssessmentRead,
)
def get_contract_version_quality(
    contract_id: int, version_id: int, session: Database
) -> ContractVersionQualityAssessmentRead:
    version, extraction = _completed_version_extraction(
        session, contract_id, version_id, allow_empty_blocks=True
    )
    assessment = session.scalar(
        select(ContractVersionQualityAssessment)
        .options(selectinload(ContractVersionQualityAssessment.warnings))
        .where(ContractVersionQualityAssessment.contract_version_id == version.id)
    )
    source_structure = _available_structure(session, version, extraction)
    if assessment is None or (
        assessment.status is DocumentProcessingStatus.COMPLETED
        and _result_is_stale(assessment.assessed_at, extraction.extracted_at)
    ):
        return ContractVersionQualityAssessmentRead(
            contract_id=contract_id,
            version_id=version.id,
            source_extraction_id=extraction.id,
            source_structure_id=(
                source_structure.id if source_structure is not None else None
            ),
            status=DocumentProcessingStatus.PENDING,
            quality_level=None,
            error=None,
            block_count=None,
            non_whitespace_char_count=None,
            started_at=None,
            assessed_at=None,
            scope_note=(
                "Extraction quality signals do not assess legal completeness, "
                "accuracy, or correctness."
            ),
            warnings=[],
        )
    return _quality_assessment_read(contract_id, version.id, assessment)


@router.post(
    "/contracts/{contract_id}/versions/{version_id}/clauses",
    response_model=ContractVersionClauseStatusRead,
)
def identify_contract_version_clauses(
    contract_id: int,
    version_id: int,
    session: Database,
    retry: bool = Query(default=False),
) -> ContractVersionClauseStatusRead:
    version, extraction = _completed_version_extraction(
        session, contract_id, version_id, lock_version=True
    )
    structure = _available_structure(session, version, extraction)
    latest = session.scalar(
        select(ContractVersionClauseAnalysis)
        .where(ContractVersionClauseAnalysis.contract_version_id == version.id)
        .order_by(ContractVersionClauseAnalysis.id.desc())
        .with_for_update()
    )
    if latest is not None and latest.status is ClauseAnalysisStatus.PROCESSING:
        raise HTTPException(status_code=409, detail="Clause identification is in progress.")
    if (
        not retry
        and latest is not None
        and latest.status is ClauseAnalysisStatus.COMPLETED
        and latest.source_extraction_id == extraction.id
        and latest.source_structure_id == (structure.id if structure else None)
        and latest.ruleset_version == CLAUSE_SEGMENTATION_RULESET_VERSION
        and not _result_is_stale(latest.completed_at, extraction.extracted_at)
    ):
        return _clause_status_read(session, contract_id, version, extraction)

    analysis = ContractVersionClauseAnalysis(
        contract_version_id=version.id,
        source_extraction_id=extraction.id,
        source_structure_id=structure.id if structure else None,
        source_normalization_id=None,
        ruleset_version=CLAUSE_SEGMENTATION_RULESET_VERSION,
        status=ClauseAnalysisStatus.PROCESSING,
        started_at=datetime.now(UTC),
    )
    session.add(analysis)
    session.commit()

    try:
        segments = identify_clause_segments(
            extraction.blocks,
            structure.elements if structure is not None else (),
        )
        blocks_by_id = {block.id: block for block in extraction.blocks}
        clauses: list[ContractClause] = []
        for segment in segments:
            clause = ContractClause(
                analysis_id=analysis.id,
                contract_version_id=version.id,
                source_order=segment.source_order,
                hierarchy_level=0,
                clause_number=segment.clause_number,
                heading=segment.heading,
                text=segment.text,
                category=None,
                boundary_confidence=segment.boundary_confidence,
                classification_confidence=None,
                uncertain=segment.uncertain,
                boundary_rule=segment.boundary_rule,
                boundary_evidence=segment.boundary_evidence,
                boundary_uncertainty_reason=segment.boundary_uncertainty_reason,
                classification_status=ClauseClassificationStatus.UNCLASSIFIED,
                segment_type=ClauseSegmentType(segment.segment_type),
            )
            for span in segment.spans:
                source_block = blocks_by_id.get(span.source_block_id)
                if (
                    source_block is None
                    or span.start_char < 0
                    or span.end_char <= span.start_char
                    or span.end_char > len(source_block.text)
                ):
                    raise ClauseSegmentationError(
                        "A generated source span does not match the original extraction text."
                    )
                clause.source_spans.append(
                    ContractClauseSourceSpan(
                        analysis_id=analysis.id,
                        source_extraction_id=extraction.id,
                        source_block_id=source_block.id,
                        span_order=span.span_order,
                        start_char=span.start_char,
                        end_char=span.end_char,
                    )
                )
            clauses.append(clause)
        coverage = assess_source_coverage(extraction.blocks, clauses)
        if coverage.status == "invalid":
            raise ClauseSegmentationError(
                "Generated clause source references failed validation: "
                + ", ".join(coverage.errors)
            )
        session.add_all(clauses)
        session.flush()
        _apply_clause_enrichment(
            analysis,
            clauses,
            structure.elements if structure is not None else (),
        )
        analysis.status = ClauseAnalysisStatus.COMPLETED
        analysis.completed_at = datetime.now(UTC)
        analysis.failure_detail = None
        session.commit()
    except Exception as error:
        logger.exception(
            "Clause identification failed for contract version %s.", version.id
        )
        session.rollback()
        failed_analysis = session.get(ContractVersionClauseAnalysis, analysis.id)
        if failed_analysis is None:
            raise HTTPException(
                status_code=500, detail="Clause identification failed."
            ) from error
        failed_analysis.status = ClauseAnalysisStatus.FAILED
        failed_analysis.completed_at = datetime.now(UTC)
        failed_analysis.failure_detail = "Clause identification could not be completed safely."
        session.commit()
        raise HTTPException(
            status_code=422,
            detail=failed_analysis.failure_detail,
        ) from error

    return _clause_status_read(session, contract_id, version, extraction)


@router.get(
    "/contracts/{contract_id}/versions/{version_id}/clauses",
    response_model=ContractVersionClauseStatusRead,
)
def get_contract_version_clauses(
    contract_id: int, version_id: int, session: Database
) -> ContractVersionClauseStatusRead:
    version, extraction = _completed_version_extraction(
        session, contract_id, version_id
    )
    structure = _available_structure(session, version, extraction)
    return _clause_status_read(session, contract_id, version, extraction)


@router.post(
    "/contracts/{contract_id}/versions/{version_id}/clauses/classify",
    response_model=ContractVersionClauseStatusRead,
)
def classify_contract_version_clauses(
    contract_id: int, version_id: int, session: Database
) -> ContractVersionClauseStatusRead:
    version, extraction = _completed_version_extraction(
        session, contract_id, version_id, lock_version=True
    )
    analysis = session.scalar(
        select(ContractVersionClauseAnalysis)
        .options(
            selectinload(ContractVersionClauseAnalysis.clauses)
            .selectinload(ContractClause.source_spans)
            .selectinload(ContractClauseSourceSpan.source_block)
        )
        .where(
            ContractVersionClauseAnalysis.contract_version_id == version.id,
            ContractVersionClauseAnalysis.source_extraction_id == extraction.id,
            ContractVersionClauseAnalysis.ruleset_version == CLAUSE_SEGMENTATION_RULESET_VERSION,
            ContractVersionClauseAnalysis.status == ClauseAnalysisStatus.COMPLETED,
        )
        .order_by(ContractVersionClauseAnalysis.id.desc())
        .limit(1)
        .with_for_update()
    )
    if analysis is None:
        raise HTTPException(
            status_code=409,
            detail="Successful clause segmentation for the current extraction is required.",
        )

    elements: list[ContractStructureElement] = []
    if analysis.source_structure_id is not None:
        structure = session.get(ContractVersionStructure, analysis.source_structure_id)
        if (
            structure is None
            or structure.contract_version_id != version.id
            or structure.source_extraction_id != extraction.id
        ):
            raise HTTPException(
                status_code=409,
                detail="Clause segmentation structure provenance is unavailable.",
            )
        elements = list(
            session.scalars(
                select(ContractStructureElement).where(
                    ContractStructureElement.structure_id == structure.id
                )
            ).all()
        )

    try:
        _apply_clause_enrichment(analysis, analysis.clauses, elements)
        session.commit()
    except Exception as error:
        logger.exception(
            "Clause classification failed for contract version %s.", version.id
        )
        session.rollback()
        raise HTTPException(
            status_code=422,
            detail="Clause hierarchy and classification could not be completed safely.",
        ) from error

    return _clause_status_read(session, contract_id, version, extraction)


@router.get(
    "/contracts/{contract_id}/versions/{version_id}/clauses/{clause_id}/reviews",
    response_model=ContractClauseReviewRead,
)
def get_contract_clause_reviews(
    contract_id: int, version_id: int, clause_id: int, session: Database
) -> ContractClauseReviewRead:
    version, extraction = _completed_version_extraction(
        session, contract_id, version_id
    )
    clause, analysis = _clause_review_context(
        session, version, clause_id, extraction.id
    )
    return _clause_review_read(session, contract_id, version, clause, analysis)


@router.get(
    "/contracts/{contract_id}/versions/{version_id}/clauses/reviews",
    response_model=ContractVersionClauseReviewsRead,
)
def get_contract_version_clause_reviews(
    contract_id: int,
    version_id: int,
    session: Database,
    analysis_id: int | None = Query(default=None, ge=1),
) -> ContractVersionClauseReviewsRead:
    version, extraction = _completed_version_extraction(
        session, contract_id, version_id
    )
    query = (
        select(ContractVersionClauseAnalysis)
        .options(
            selectinload(ContractVersionClauseAnalysis.clauses).selectinload(
                ContractClause.review_events
            )
        )
        .where(ContractVersionClauseAnalysis.contract_version_id == version.id)
    )
    if analysis_id is not None:
        query = query.where(ContractVersionClauseAnalysis.id == analysis_id)
    else:
        query = query.where(
            ContractVersionClauseAnalysis.source_extraction_id == extraction.id,
            ContractVersionClauseAnalysis.status == ClauseAnalysisStatus.COMPLETED,
        ).order_by(ContractVersionClauseAnalysis.id.desc()).limit(1)
    analysis = session.scalar(query)
    if analysis is None:
        return ContractVersionClauseReviewsRead(
            contract_id=contract_id,
            version_id=version.id,
            analysis_id=None,
            is_current=False,
            clauses=[],
        )
    is_current = _analysis_is_current(analysis, extraction.id)
    return ContractVersionClauseReviewsRead(
        contract_id=contract_id,
        version_id=version.id,
        analysis_id=analysis.id,
        is_current=is_current,
        clauses=[
            _clause_review_payload(
                contract_id,
                version,
                clause,
                analysis,
                list(clause.review_events),
                is_current=is_current,
            )
            for clause in analysis.clauses
        ],
    )


@router.post(
    "/contracts/{contract_id}/versions/{version_id}/clauses/{clause_id}/reviews",
    response_model=ContractClauseReviewRead,
)
def add_contract_clause_review(
    contract_id: int,
    version_id: int,
    clause_id: int,
    review: ContractClauseReviewInput,
    session: Database,
) -> ContractClauseReviewRead:
    version, extraction = _completed_version_extraction(
        session, contract_id, version_id, lock_version=True
    )
    clause, analysis = _clause_review_context(
        session, version, clause_id, extraction.id
    )
    if not _analysis_is_current(analysis, extraction.id):
        raise HTTPException(
            status_code=409,
            detail="Superseded clause analyses are read-only.",
        )

    history = list(
        session.scalars(
            select(ContractClauseReviewEvent)
            .where(ContractClauseReviewEvent.clause_id == clause.id)
            .order_by(ContractClauseReviewEvent.id)
        ).all()
    )
    corrections: dict[str, object] = {}
    for event in history:
        corrections.update(event.corrections)
    changed_fields: list[str] = []
    automated_values: dict[str, object] = {
        "category": clause.category,
        "heading": clause.heading,
        "parent_clause_id": clause.parent_clause_id,
        "corrected_text": clause.text,
    }
    for field in ("category", "heading", "parent_clause_id", "corrected_text"):
        if field not in review.model_fields_set:
            continue
        value = getattr(review, field)
        if field == "category" and value is not None:
            value = value.value
        previous = corrections.get(field, _REVIEW_VALUE_MISSING)
        if previous == value:
            continue
        if previous is _REVIEW_VALUE_MISSING and value == automated_values[field]:
            continue
        changed_fields.append(field)
        if previous is not _REVIEW_VALUE_MISSING and value == automated_values[field]:
            corrections.pop(field, None)
        else:
            corrections[field] = value
    prior_status = history[-1].review_status if history else None
    if prior_status != review.review_status.value:
        changed_fields.append("review_status")

    if "parent_clause_id" in review.model_fields_set:
        _validate_review_parent(
            session,
            analysis.id,
            clause,
            review.parent_clause_id,
        )

    event = ContractClauseReviewEvent(
        clause_id=clause.id,
        analysis_id=analysis.id,
        review_status=review.review_status.value,
        corrections=corrections,
        changed_fields=changed_fields,
    )
    session.add(event)
    try:
        session.commit()
    except Exception as error:
        logger.exception("Clause review could not be saved for clause %s.", clause.id)
        session.rollback()
        raise HTTPException(
            status_code=422,
            detail="The clause review could not be saved safely.",
        ) from error
    return _clause_review_read(session, contract_id, version, clause, analysis)


_REVIEW_VALUE_MISSING = object()


def _clause_review_context(
    session: Session,
    version: ContractVersion,
    clause_id: int,
    current_extraction_id: int,
) -> tuple[ContractClause, ContractVersionClauseAnalysis]:
    result = session.execute(
        select(ContractClause, ContractVersionClauseAnalysis)
        .join(
            ContractVersionClauseAnalysis,
            ContractVersionClauseAnalysis.id == ContractClause.analysis_id,
        )
        .where(
            ContractClause.id == clause_id,
            ContractVersionClauseAnalysis.contract_version_id == version.id,
        )
    ).one_or_none()
    if result is None:
        raise HTTPException(status_code=404, detail="Clause not found for this version.")
    clause, analysis = result
    if analysis.source_extraction_id != current_extraction_id and analysis.status is not ClauseAnalysisStatus.SUPERSEDED:
        raise HTTPException(status_code=409, detail="Clause analysis provenance is inconsistent.")
    return clause, analysis


def _analysis_is_current(
    analysis: ContractVersionClauseAnalysis, extraction_id: int
) -> bool:
    return (
        analysis.status is ClauseAnalysisStatus.COMPLETED
        and analysis.source_extraction_id == extraction_id
        and analysis.ruleset_version == CLAUSE_SEGMENTATION_RULESET_VERSION
    )


def _validate_review_parent(
    session: Session,
    analysis_id: int,
    clause: ContractClause,
    parent_clause_id: int | None,
) -> None:
    if clause.segment_type is ClauseSegmentType.UNASSIGNED and parent_clause_id is not None:
        raise HTTPException(status_code=422, detail="Unassigned text cannot be placed in the clause hierarchy.")
    clauses = list(
        session.scalars(
            select(ContractClause).where(ContractClause.analysis_id == analysis_id)
        ).all()
    )
    by_id = {item.id: item for item in clauses}
    if parent_clause_id is not None:
        parent = by_id.get(parent_clause_id)
        if parent is None or parent.segment_type is ClauseSegmentType.UNASSIGNED:
            raise HTTPException(status_code=422, detail="The parent clause must belong to this analysis.")
    parent_by_clause = {item.id: item.parent_clause_id for item in clauses}
    events = session.scalars(
        select(ContractClauseReviewEvent)
        .where(ContractClauseReviewEvent.analysis_id == analysis_id)
        .order_by(ContractClauseReviewEvent.id)
    ).all()
    for event in events:
        if "parent_clause_id" in event.corrections:
            parent_by_clause[event.clause_id] = event.corrections["parent_clause_id"]
    parent_by_clause[clause.id] = parent_clause_id
    visited = {clause.id}
    ancestor_id = parent_clause_id
    while ancestor_id is not None:
        if ancestor_id in visited:
            raise HTTPException(status_code=422, detail="The corrected hierarchy cannot contain a cycle.")
        visited.add(ancestor_id)
        ancestor_id = parent_by_clause.get(ancestor_id)


def _clause_review_read(
    session: Session,
    contract_id: int,
    version: ContractVersion,
    clause: ContractClause,
    analysis: ContractVersionClauseAnalysis,
) -> ContractClauseReviewRead:
    history = list(
        session.scalars(
            select(ContractClauseReviewEvent)
            .where(ContractClauseReviewEvent.clause_id == clause.id)
            .order_by(ContractClauseReviewEvent.id)
        ).all()
    )
    return _clause_review_payload(
        contract_id,
        version,
        clause,
        analysis,
        history,
        is_current=_analysis_is_current(analysis, version.current_extraction_id),
    )


def _clause_review_payload(
    contract_id: int,
    version: ContractVersion,
    clause: ContractClause,
    analysis: ContractVersionClauseAnalysis,
    history: list[ContractClauseReviewEvent],
    *,
    is_current: bool,
) -> ContractClauseReviewRead:
    corrections: dict[str, object] = {}
    for event in history:
        corrections.update(event.corrections)
    return ContractClauseReviewRead(
        contract_id=contract_id,
        version_id=version.id,
        clause_id=clause.id,
        analysis_id=analysis.id,
        is_current=is_current,
        review_status=history[-1].review_status if history else None,
        corrections=corrections,
        history=[ContractClauseReviewEventRead.model_validate(item) for item in history],
    )


def _clause_status_read(
    session: Session,
    contract_id: int,
    version: ContractVersion,
    extraction: ContractVersionExtraction,
) -> ContractVersionClauseStatusRead:
    analyses = list(
        session.scalars(
            select(ContractVersionClauseAnalysis)
            .options(
                selectinload(ContractVersionClauseAnalysis.clauses)
                .selectinload(ContractClause.source_spans)
                .selectinload(ContractClauseSourceSpan.source_block),
                selectinload(ContractVersionClauseAnalysis.source_extraction)
                .selectinload(ContractVersionExtraction.blocks),
            )
            .where(ContractVersionClauseAnalysis.contract_version_id == version.id)
            .order_by(ContractVersionClauseAnalysis.id.desc())
        ).all()
    )
    history_reads = []
    for item in analyses:
        history_read = ContractVersionClauseAnalysisRead.model_validate(item)
        if item.source_extraction is not None:
            history_coverage = assess_source_coverage(
                item.source_extraction.blocks, item.clauses
            )
            history_read = history_read.model_copy(
                update=_source_coverage_read_fields(history_coverage)
            )
        history_reads.append(history_read)
    extraction_analyses = [
        item for item in analyses if item.source_extraction_id == extraction.id
    ]
    latest = extraction_analyses[0] if extraction_analyses else None
    if latest is not None and _result_is_stale(latest.started_at, extraction.extracted_at):
        latest = None
    current = next(
        (
            analysis
            for analysis in analyses
            if analysis.status is ClauseAnalysisStatus.COMPLETED
            and analysis.source_extraction_id == extraction.id
            and analysis.ruleset_version == CLAUSE_SEGMENTATION_RULESET_VERSION
            and not _result_is_stale(analysis.completed_at, extraction.extracted_at)
        ),
        None,
    )
    current_read = None
    if current is not None:
        current_read = ContractVersionClauseAnalysisRead.model_validate(current)
        coverage = assess_source_coverage(extraction.blocks, current.clauses)
        current_read = current_read.model_copy(
            update=_source_coverage_read_fields(coverage)
        )
    return ContractVersionClauseStatusRead(
        contract_id=contract_id,
        version_id=version.id,
        source_extraction_id=extraction.id,
        status=latest.status if latest is not None else ClauseAnalysisStatus.PENDING,
        latest_attempt_id=latest.id if latest is not None else None,
        failure_detail=latest.failure_detail if latest is not None else None,
        current_analysis=current_read,
        analysis_history=history_reads,
    )


def _source_coverage_read_fields(coverage) -> dict[str, object]:
    return {
        "source_coverage_status": coverage.status,
        "source_coverage_errors": list(coverage.errors),
        "source_coverage": [
            ContractSourceBlockCoverageRead(
                source_block_id=item.source_block_id,
                block_index=item.block_index,
                page_number=item.page_number,
                text_length=item.text_length,
                represented_ranges=[
                    ContractSourceCoverageRangeRead(**vars(value))
                    for value in item.represented_ranges
                ],
                unassigned_ranges=[
                    ContractSourceCoverageRangeRead(**vars(value))
                    for value in item.unassigned_ranges
                ],
                uncovered_ranges=list(item.uncovered_ranges),
                uncovered_non_whitespace_char_count=item.uncovered_non_whitespace_char_count,
            )
            for item in coverage.blocks
        ],
    }


def _apply_clause_enrichment(
    analysis: ContractVersionClauseAnalysis,
    clauses: list[ContractClause],
    elements: Sequence[ContractStructureElement],
) -> None:
    enrichment = enrich_clauses(clauses, elements)
    by_id = {clause.id: clause for clause in clauses}
    if len(enrichment) != len(by_id) or any(item.clause_id not in by_id for item in enrichment):
        raise ValueError("Clause enrichment returned incomplete clause references.")
    for item in enrichment:
        clause = by_id[item.clause_id]
        clause.parent_clause_id = item.parent_clause_id
        clause.hierarchy_level = item.hierarchy_level
        clause.category = item.category.value
        clause.classification_status = item.classification_status
        clause.classification_confidence = item.classification_confidence
        clause.classification_rule = item.classification_rule
        clause.classification_evidence = item.classification_evidence
    analysis.classification_ruleset_version = CLAUSE_INTELLIGENCE_RULESET_VERSION
    analysis.classified_at = datetime.now(UTC)


def _completed_version_extraction(
    session: Session,
    contract_id: int,
    version_id: int,
    *,
    lock_version: bool = False,
    allow_empty_blocks: bool = False,
) -> tuple[ContractVersion, ContractVersionExtraction]:
    if session.get(Contract, contract_id) is None:
        raise HTTPException(status_code=404, detail="Contract not found.")
    version_query = select(ContractVersion).where(
        ContractVersion.id == version_id,
        ContractVersion.contract_id == contract_id,
    )
    if lock_version:
        version_query = version_query.with_for_update()
    version = session.scalar(version_query)
    if version is None:
        raise HTTPException(status_code=404, detail="Contract version not found.")
    if version.processing_status is DocumentProcessingStatus.PENDING:
        raise HTTPException(status_code=409, detail="Document extraction has not started.")
    if version.processing_status is DocumentProcessingStatus.PROCESSING:
        raise HTTPException(status_code=409, detail="Document extraction is in progress.")
    if (
        version.processing_status is DocumentProcessingStatus.FAILED
        and version.current_extraction_id is None
    ):
        raise HTTPException(
            status_code=422,
            detail=version.processing_error or "Document extraction failed.",
        )
    extraction = session.scalar(
        select(ContractVersionExtraction)
        .options(selectinload(ContractVersionExtraction.blocks))
        .where(ContractVersionExtraction.id == version.current_extraction_id)
    )
    if extraction is not None and extraction.contract_version_id != version.id:
        raise HTTPException(
            status_code=409,
            detail="The current extraction does not belong to this contract version.",
        )
    if (
        extraction is None
        or extraction.extracted_at is None
        or (not allow_empty_blocks and not extraction.blocks)
    ):
        raise HTTPException(
            status_code=409, detail="The completed extraction result is unavailable."
        )
    return version, extraction


def _available_structure(
    session: Session,
    version: ContractVersion,
    extraction: ContractVersionExtraction,
) -> ContractVersionStructure | None:
    structure = session.scalar(
        select(ContractVersionStructure)
        .options(selectinload(ContractVersionStructure.elements))
        .where(
            ContractVersionStructure.contract_version_id == version.id,
            ContractVersionStructure.source_extraction_id == extraction.id,
            ContractVersionStructure.status == StructureRecognitionStatus.COMPLETED,
        )
    )
    return structure if structure is not None and structure.elements else None


def _invalidate_version_quality_results(session: Session, version_id: int) -> None:
    normalization = session.scalar(
        select(ContractVersionNormalization)
        .options(
            selectinload(ContractVersionNormalization.blocks).selectinload(
                ContractNormalizedBlock.source_structure_elements
            )
        )
        .where(ContractVersionNormalization.contract_version_id == version_id)
    )
    if normalization is not None:
        session.delete(normalization)

    assessment = session.scalar(
        select(ContractVersionQualityAssessment)
        .options(selectinload(ContractVersionQualityAssessment.warnings))
        .where(ContractVersionQualityAssessment.contract_version_id == version_id)
    )
    if assessment is not None:
        session.delete(assessment)


def _result_is_stale(
    result_at: datetime | None, extracted_at: datetime | None
) -> bool:
    if result_at is None or extracted_at is None:
        return True
    comparable_result = (
        result_at.replace(tzinfo=UTC) if result_at.tzinfo is None else result_at
    )
    comparable_extraction = (
        extracted_at.replace(tzinfo=UTC)
        if extracted_at.tzinfo is None
        else extracted_at
    )
    return comparable_result < comparable_extraction


def _normalization_read(
    contract_id: int,
    version_id: int,
    normalization: ContractVersionNormalization,
) -> ContractVersionNormalizationRead:
    return ContractVersionNormalizationRead(
        contract_id=contract_id,
        version_id=version_id,
        source_extraction_id=normalization.source_extraction_id,
        source_structure_id=normalization.source_structure_id,
        status=normalization.status,
        error=normalization.error,
        ruleset_version=normalization.ruleset_version,
        started_at=normalization.started_at,
        completed_at=normalization.completed_at,
        blocks=[
            ContractNormalizedBlockRead(
                id=block.id,
                source_extraction_block_id=block.source_extraction_block_id,
                unit_index=block.unit_index,
                block_order=block.block_order,
                block_type=block.block_type,
                page_number=block.page_number,
                normalized_text=block.normalized_text,
                source_structure_element_ids=[
                    link.structure_element_id
                    for link in block.source_structure_elements
                ],
            )
            for block in normalization.blocks
        ],
    )


def _quality_assessment_read(
    contract_id: int,
    version_id: int,
    assessment: ContractVersionQualityAssessment,
) -> ContractVersionQualityAssessmentRead:
    return ContractVersionQualityAssessmentRead(
        contract_id=contract_id,
        version_id=version_id,
        source_extraction_id=assessment.source_extraction_id,
        source_structure_id=assessment.source_structure_id,
        status=assessment.status,
        quality_level=assessment.quality_level,
        error=assessment.error,
        block_count=assessment.block_count,
        non_whitespace_char_count=assessment.non_whitespace_char_count,
        started_at=assessment.started_at,
        assessed_at=assessment.assessed_at,
        scope_note=(
            "Extraction quality signals do not assess legal completeness, "
            "accuracy, or correctness."
        ),
        warnings=[
            ContractQualityWarningRead.model_validate(warning)
            for warning in assessment.warnings
        ],
    )


def _record_normalization_failure(
    session: Session,
    normalization: ContractVersionNormalization,
    reason: str,
    error: Exception,
) -> NoReturn:
    normalization.status = DocumentProcessingStatus.FAILED
    normalization.error = reason
    session.commit()
    raise HTTPException(status_code=422, detail=reason) from error


def _record_quality_failure(
    session: Session,
    assessment: ContractVersionQualityAssessment,
    reason: str,
    error: Exception,
) -> NoReturn:
    assessment.status = DocumentProcessingStatus.FAILED
    assessment.error = reason
    session.commit()
    raise HTTPException(status_code=422, detail=reason) from error


def _structure_read(
    contract_id: int,
    version_id: int,
    structure: ContractVersionStructure,
) -> ContractVersionStructureRead:
    return ContractVersionStructureRead(
        contract_id=contract_id,
        version_id=version_id,
        source_extraction_id=structure.source_extraction_id,
        status=structure.status,
        error=structure.error,
        started_at=structure.started_at,
        recognized_at=structure.recognized_at,
        elements=[
            ContractStructureElementRead.model_validate(element)
            for element in structure.elements
        ],
    )


def _record_structure_failure(
    session: Session,
    structure: ContractVersionStructure,
    reason: str,
    response_status: int,
    error: Exception,
) -> NoReturn:
    structure.status = StructureRecognitionStatus.FAILED
    structure.recognized_at = datetime.now(UTC)
    structure.error = reason
    session.commit()
    raise HTTPException(status_code=response_status, detail=reason) from error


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
