"""Migration safety tests for relationship ownership constraints."""

from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    ClauseAnalysisStatus,
    Contract,
    ContractClause,
    ContractRelationship,
    ContractVersion,
    ContractVersionClauseAnalysis,
    ContractVersionExtraction,
)


NOW = datetime.now(timezone.utc)


def _alembic_config(tmp_path, monkeypatch, name):
    repository = Path(__file__).resolve().parents[2]
    backend = repository / "backend"
    monkeypatch.syspath_prepend(str(backend))
    database = tmp_path / name
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database.as_posix()}")
    config = Config(str(backend / "alembic.ini"))
    config.set_main_option("script_location", str(backend / "alembic"))
    config.set_main_option("prepend_sys_path", str(backend))
    config.set_main_option("path_separator", "os")
    return config, database


def _engine(database):
    engine = create_engine(f"sqlite:///{database.as_posix()}")

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    return engine


def _version_chain(session, contract, version_number, slug):
    version = ContractVersion(
        version_number=version_number,
        original_filename=f"{slug}.pdf",
        storage_key=f"{slug}/{version_number}.pdf",
        content_type="application/pdf",
        file_size=100,
        sha256="c" * 64,
        contract_id=contract.id,
    )
    session.add(version)
    session.flush()

    extraction = ContractVersionExtraction(contract_version_id=version.id)
    session.add(extraction)
    session.flush()

    analysis = ContractVersionClauseAnalysis(
        contract_version_id=version.id,
        source_extraction_id=extraction.id,
        ruleset_version="migration-test",
        status=ClauseAnalysisStatus.COMPLETED,
        started_at=NOW,
    )
    session.add(analysis)
    session.flush()

    clauses = []
    for index, text in enumerate((f"{slug} first", f"{slug} second")):
        clause = ContractClause(
            analysis_id=analysis.id,
            contract_version_id=version.id,
            source_order=index,
            text=text,
            boundary_confidence=1.0,
            classification_status="unclassified",
        )
        session.add(clause)
        clauses.append(clause)
    session.flush()
    return version, clauses


def test_relationship_migration_preserves_valid_data_and_enforces_ownership(
    tmp_path, monkeypatch
):
    config, database = _alembic_config(
        tmp_path, monkeypatch, "relationship-valid.sqlite"
    )
    command.upgrade(config, "0013_relationship_taxonomy")

    engine = _engine(database)
    with Session(engine) as session:
        contract = Contract(title="Valid Legacy", status="Draft")
        session.add(contract)
        session.flush()
        version, (source, target) = _version_chain(
            session, contract, 1, "valid"
        )
        # Insert only columns that exist at revision 0013. The ORM model has
        # newer detection-metadata columns that 0015 adds later.
        result = session.execute(
            ContractRelationship.__table__.insert().values(
                contract_version_id=version.id,
                source_clause_id=source.id,
                target_clause_id=target.id,
                relationship_type="clause-to-clause",
                validation_status="pending",
            )
        )
        relationship_id = result.inserted_primary_key[0]
        session.commit()
        contract_id = contract.id
        version_id = version.id
        source_id = source.id
        target_id = target.id

    command.upgrade(config, "head")
    command.check(config)

    with Session(engine) as session:
        preserved = session.get(ContractRelationship, relationship_id)
        assert preserved is not None
        assert preserved.source_clause_id == source_id
        assert preserved.target_clause_id == target_id

        # 0015 adds writable detection metadata without affecting ownership.
        preserved.direction = "forward"
        preserved.detection_provenance = "explicit_cross_reference"
        session.commit()
        session.expire_all()
        preserved = session.get(ContractRelationship, relationship_id)
        assert preserved.direction == "forward"
        assert preserved.detection_provenance == "explicit_cross_reference"

        # Add another version and prove the upgraded database rejects a
        # relationship that tries to cross versions.
        contract = session.get(Contract, contract_id)
        _, (other_clause, _) = _version_chain(
            session, contract, 2, "valid-v2"
        )
        session.add(
            ContractRelationship(
                contract_version_id=version_id,
                source_clause_id=source_id,
                target_clause_id=other_clause.id,
                relationship_type="clause-to-clause",
                validation_status="pending",
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

    engine.dispose()


def test_relationship_migration_refuses_inconsistent_legacy_data(
    tmp_path, monkeypatch
):
    config, database = _alembic_config(
        tmp_path, monkeypatch, "relationship-invalid.sqlite"
    )
    command.upgrade(config, "0013_relationship_taxonomy")

    engine = _engine(database)
    with Session(engine) as session:
        contract = Contract(title="Invalid Legacy", status="Draft")
        session.add(contract)
        session.flush()
        version_a, (source, _) = _version_chain(
            session, contract, 1, "invalid-v1"
        )
        _, (other_version_clause, _) = _version_chain(
            session, contract, 2, "invalid-v2"
        )
        result = session.execute(
            ContractRelationship.__table__.insert().values(
                contract_version_id=version_a.id,
                source_clause_id=source.id,
                target_clause_id=other_version_clause.id,
                relationship_type="clause-to-clause",
                validation_status="pending",
            )
        )
        legacy_id = result.inserted_primary_key[0]
        session.commit()

    with pytest.raises(RuntimeError, match="refusing to add relationship ownership"):
        command.upgrade(config, "head")

    with Session(engine) as session:
        # The database is still at 0013, so query with raw SQL rather than
        # the ORM model, which now expects the 0015 columns.
        assert (
            session.execute(
                text(
                    "SELECT id FROM contract_relationships WHERE id = :id"
                ),
                {"id": legacy_id},
            ).scalar_one_or_none()
            == legacy_id
        )
        revision = session.execute(
            text("SELECT version_num FROM alembic_version")
        ).scalar_one()
        assert revision == "0013_relationship_taxonomy"

    engine.dispose()
