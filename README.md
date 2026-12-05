# Contract Intelligence — Phase 1

Contract Management MVP foundations using Next.js, FastAPI, SQLAlchemy 2, Alembic, and PostgreSQL.

## Current milestone

The initial frontend/backend foundations and PostgreSQL data model are being established. API behavior and role enforcement are gated on the authentication provider and user/role provisioning details; production document storage is also not selected.

## Approved product decisions

- Contract metadata fields: title, client, effective date, expiration date, status, category, and tags.
- PDF/DOCX parsing may make deterministic suggestions for title, client, and dates where clear; users confirm or correct them. Status/category/tags are user-assigned. No summaries, clause extraction, or NLP.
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