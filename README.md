# Contract Intelligence — Phase 2

Contract Management MVP foundations using Next.js, FastAPI, SQLAlchemy 2, Alembic, and PostgreSQL.

## Current milestone

The frontend/backend foundations and PostgreSQL data model are established. Contract Management APIs use the existing schema. Authentication and role enforcement remain gated on identity-provider and user/role provisioning details; production document storage is also not selected.

## Approved product decisions

- Contract metadata fields: title, client, effective date, expiration date, status, category, and tags.
- Title, client, and dates may receive deterministic suggestions only when explicitly identifiable in the document; users review and confirm suggestions before saving. Status/category/tags are user-assigned. No summaries, clause extraction, or NLP.
- Categories: one category per contract from a configurable list maintained by Manage users; tags are multiple labels.
- Statuses: Draft, Active, Expired, Terminated, Archived; manually set, with no automatic transitions.
- Manage may create/read/update contracts and versions and manage clients/tags/categories. Edit may create/read/update contract metadata, tags, and append versions, but not manage shared client/category lists. View Only may list/search/view/download.
- Uploaded documents and prior versions are preserved. No application-level deletion or purge is provided pending an approved retention policy.
- Local filesystem storage is approved for development/testing only. A production storage provider has not been selected.
- Authentication should integrate with the organization's existing OIDC/OAuth identity provider. The provider and user/role provisioning source have not yet been identified; role enforcement must remain unavailable until they are.

## Decisions still required

1. Name the OIDC/OAuth provider and specify how users and the five Contract Management roles are provisioned/represented.
2. Select the production document storage provider and its environment/security requirements.
3. Define retention/deletion policy before adding deletion or purge behavior.

The discovery report assigns Contract Management access as Lawyer, Senior Lawyer, and Law Firm Administrator: Manage; Legal Associate: Edit; Corporate Legal Team Member: View Only.

## Development setup

Set `POSTGRES_PASSWORD` in the environment, then start PostgreSQL with `docker compose up -d postgres`. Set `DATABASE_URL` to a `postgresql+psycopg://` connection string, install the backend with `pip install -e .[dev]`, and run Alembic from `backend` using `alembic upgrade head`.

The frontend lives in `frontend/`. The backend lives in `backend/`. Do not use the development filesystem adapter for production documents.

## Contract Management API

Run the API from the repository root with `uvicorn app.main:app --app-dir backend --reload`. Interactive OpenAPI documentation is available at `/docs`.

The API provides:

- `GET/POST /api/clients` and `GET/PATCH /api/clients/{id}` for client records.
- `POST /api/contracts/suggestions` for separate, non-persisted metadata suggestions from a PDF/DOCX upload.
- `POST /api/contracts` for multipart PDF/DOCX uploads and metadata.
- `GET /api/contracts` for text search and filters; `GET /api/contracts/{id}` for details; `PATCH /api/contracts/{id}` for metadata updates.
- `PUT /api/contracts/{id}/tags` to replace a contract's tags.
- `POST /api/contracts/{id}/versions` and `GET /api/contracts/{id}/versions` to append and list preserved document versions.
- `POST /api/contracts/{id}/versions/{version_id}/process` to validate and extract readable content from the exact preserved PDF/DOCX version.
- `GET /api/contracts/{id}/versions/{version_id}/extraction` to retrieve the ordered extracted blocks for a successfully processed version.
- `GET /api/contracts/{id}/download` and `GET /api/contracts/{id}/versions/{version_id}/download` to download the original or a specific preserved version.
- `GET/POST /api/categories`, `PATCH /api/categories/{id}`, and `GET/POST /api/tags`.

Suggestions return a value plus `suggested`, `unavailable`, or `ambiguous` status per field; client suggestions are names only and are never automatically matched to client records. The suggestion endpoint does not persist data. Users submit reviewed values through the existing contract creation/update APIs. PDF text extraction uses `pypdf`; DOCX text comes from document XML. Scanned PDFs without selectable text return unavailable fields.

Uploaded file bytes are stored under the development-only `CONTRACT_STORAGE_PATH` (default `backend/contract-files`); the database stores metadata and a storage key. No delete, purge, authentication, or permission-enforcement endpoints are provided.

Processing status is tracked independently on each contract version (`pending`, `processing`, `completed`, or `failed`). Completion now means extraction succeeded; validation-only completions from the prior milestone are reset to pending by the additive migration. Repeated processing of a completed version returns its existing state, and failed versions may be retried without creating duplicate extraction records. Processing reads the existing stored document without copying or modifying it. PDF extraction is page-wise and does not use OCR; DOCX extraction preserves paragraph/table block order without assigning page numbers.

Run the API test suite with `python -m pytest -q backend/tests`. In PowerShell, run the end-to-end PostgreSQL workflow against the configured local database with `$env:RUN_POSTGRES_INTEGRATION = "1"; python -m pytest -q backend/tests/test_postgres_integration.py; Remove-Item Env:RUN_POSTGRES_INTEGRATION`. This integration test uses a rollback-only database transaction and temporary local document storage.