"""Tests for test-only backend identity diagnostics endpoint (Defect A)."""

import hashlib
import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import get_settings
from app.db.session import get_db
from app.dependencies import get_storage
from app.main import app
from app.storage import LocalDocumentStorage


def _canonical_sha256(prefix: str, target_path: Path) -> str:
    resolved = os.path.realpath(str(target_path))
    normalized = os.path.normcase(resolved).replace("\\", "/")
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    return f"{prefix}:sha256:{digest}"


@pytest.fixture(autouse=True)
def _reset_overrides_and_settings():
    get_settings.cache_clear()
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()
    get_settings.cache_clear()


@pytest.mark.parametrize(
    ("env_name", "test_mode", "run_id"),
    [
        ("development", "0", ""),
        ("development", "1", "run-123"),
        ("production", "0", ""),
        ("production", "1", "run-123"),
        ("staging", "1", "run-123"),
        ("test", "0", "run-123"),
        ("test", "1", ""),
        ("test", "1", "   "),
    ],
)
def test_diagnostics_disabled_outside_explicit_test_mode(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    env_name: str,
    test_mode: str,
    run_id: str,
) -> None:
    db_file = tmp_path / "diag_disabled.db"
    storage_dir = tmp_path / "storage"
    storage_dir.mkdir()

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("CONTRACT_STORAGE_PATH", str(storage_dir))
    monkeypatch.setenv("ENVIRONMENT", env_name)
    monkeypatch.setenv("CONTRACT_TEST_MODE", test_mode)
    monkeypatch.setenv("CONTRACT_TEST_RUN_ID", run_id)
    get_settings.cache_clear()

    engine = create_engine(f"sqlite:///{db_file.as_posix()}")
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_db():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_storage] = lambda: LocalDocumentStorage(storage_dir)

    try:
        with TestClient(app) as client:
            response = client.get("/api/__test/diagnostics")
            assert response.status_code == 404
    finally:
        engine.dispose()


def test_diagnostics_hidden_from_openapi_schema(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "diag_schema.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("ENVIRONMENT", "production")
    get_settings.cache_clear()

    with TestClient(app) as client:
        openapi = client.get("/openapi.json")
        assert openapi.status_code == 200
        paths = openapi.json().get("paths", {})
        assert "/api/__test/diagnostics" not in paths


def test_diagnostics_enabled_reports_exact_identity_without_secrets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = Path(__file__).resolve().parents[2]
    backend_dir = repository / "backend"
    monkeypatch.syspath_prepend(str(backend_dir))

    db_file = tmp_path / "diag_enabled.db"
    storage_dir = tmp_path / "diag_storage"
    storage_dir.mkdir()
    db_url = f"sqlite:///{db_file.as_posix()}"

    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("CONTRACT_STORAGE_PATH", str(storage_dir))
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setenv("CONTRACT_TEST_MODE", "1")
    monkeypatch.setenv("CONTRACT_TEST_RUN_ID", "run-test-abc-123")
    get_settings.cache_clear()

    alembic_cfg = Config(str(backend_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    alembic_cfg.set_main_option("prepend_sys_path", str(backend_dir))
    alembic_cfg.set_main_option("path_separator", "os")
    command.upgrade(alembic_cfg, "head")

    engine = create_engine(db_url)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_db():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_storage] = lambda: LocalDocumentStorage(storage_dir)

    try:
        with TestClient(app) as client:
            response = client.get("/api/__test/diagnostics")
            assert response.status_code == 200
            payload = response.json()

            assert payload["test_run_id"] == "run-test-abc-123"
            assert payload["pid"] == os.getpid()
            assert payload["ppid"] == os.getppid()
            assert payload["database_dialect"] == "sqlite"
            assert payload["database_identity"] == _canonical_sha256("sqlite", db_file)
            assert payload["storage_identity"] == _canonical_sha256("dir", storage_dir)
            assert payload["alembic_revision"] == "0015_relationship_detection_metadata"

            serialized = response.text.lower()
            assert "sqlite:///" not in serialized
            assert "password" not in serialized
            assert "database_url" not in serialized
            assert str(db_file).lower() not in serialized
            assert str(storage_dir).lower() not in serialized
    finally:
        engine.dispose()


def test_diagnostics_detects_mismatched_sqlite_connection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configured_db = tmp_path / "configured.db"
    actual_db = tmp_path / "actual.db"
    storage_dir = tmp_path / "storage"
    storage_dir.mkdir()

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{configured_db.as_posix()}")
    monkeypatch.setenv("CONTRACT_STORAGE_PATH", str(storage_dir))
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setenv("CONTRACT_TEST_MODE", "1")
    monkeypatch.setenv("CONTRACT_TEST_RUN_ID", "run-mismatch")
    get_settings.cache_clear()

    engine = create_engine(f"sqlite:///{actual_db.as_posix()}")
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_db():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_storage] = lambda: LocalDocumentStorage(storage_dir)

    try:
        with TestClient(app) as client:
            response = client.get("/api/__test/diagnostics")
            assert response.status_code == 500
    finally:
        engine.dispose()
