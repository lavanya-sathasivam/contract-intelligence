"""Test-only backend identity diagnostics endpoint.

Exposed strictly when running explicitly in test mode (ENVIRONMENT=test,
CONTRACT_TEST_MODE=1, and a non-empty CONTRACT_TEST_RUN_ID). Hidden from
the OpenAPI schema and returns 404 in all non-test environments, including
production and development. Never exposes credentials, passwords, or
database connection strings.
"""

from __future__ import annotations

import hashlib
import os
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.session import get_db
from app.dependencies import get_storage
from app.storage import LocalDocumentStorage

router = APIRouter(prefix="/api", include_in_schema=False)


def _canonical_path(raw_path: str) -> str:
    resolved = os.path.realpath(raw_path)
    normalized = os.path.normcase(resolved).replace("\\", "/")
    return normalized


def _sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _is_diagnostics_enabled(settings: Settings) -> bool:
    if settings.environment.strip().lower() != "test":
        return False
    if not settings.contract_test_mode:
        return False
    if not (settings.contract_test_run_id or "").strip():
        return False
    return True


def _database_identity(session: Session, settings: Settings) -> tuple[str, str]:
    bind = session.get_bind()
    bind_url = bind.url
    dialect = bind_url.get_backend_name()

    if dialect == "sqlite":
        rows = session.execute(text("PRAGMA database_list")).fetchall()
        main_file = ""
        for row in rows:
            if len(row) >= 3 and row[1] == "main":
                main_file = str(row[2] or "")
                break

        if not main_file:
            canonical = "sqlite::memory:"
        else:
            canonical = _canonical_path(main_file)
            configured_url = make_url(settings.database_url)
            if (
                configured_url.get_backend_name() == "sqlite"
                and configured_url.database
                and configured_url.database != ":memory:"
            ):
                configured_canonical = _canonical_path(configured_url.database)
                if configured_canonical != canonical:
                    raise HTTPException(
                        status_code=500,
                        detail="Configured database identity does not match active SQLite connection.",
                    )
        return dialect, f"sqlite:sha256:{_sha256_hex(canonical)}"

    canonical = (
        f"{dialect}:{bind_url.host or ''}:{bind_url.port or ''}:{bind_url.database or ''}"
    )
    return dialect, f"{dialect}:sha256:{_sha256_hex(canonical)}"


def _alembic_revision(session: Session) -> str | None:
    try:
        row = session.execute(text("SELECT version_num FROM alembic_version LIMIT 1")).first()
        return str(row[0]) if row and row[0] is not None else None
    except SQLAlchemyError:
        return None


@router.get("/__test/diagnostics", include_in_schema=False)
def get_test_diagnostics(
    session: Annotated[Session, Depends(get_db)],
    storage: Annotated[LocalDocumentStorage, Depends(get_storage)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, str | int | None]:
    if not _is_diagnostics_enabled(settings):
        raise HTTPException(status_code=404, detail="Not Found")

    dialect, database_identity = _database_identity(session, settings)
    storage_identity = f"dir:sha256:{_sha256_hex(_canonical_path(str(storage.root)))}"
    run_id = (settings.contract_test_run_id or "").strip()

    return {
        "test_run_id": run_id,
        "pid": os.getpid(),
        "ppid": os.getppid(),
        "database_dialect": dialect,
        "database_identity": database_identity,
        "storage_identity": storage_identity,
        "alembic_revision": _alembic_revision(session),
    }
