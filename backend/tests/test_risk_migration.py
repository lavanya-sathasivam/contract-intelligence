from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from app.clause_segmentation import CLAUSE_SEGMENTATION_RULESET_VERSION
from app.db.base import Base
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
    ContractVersionRiskAssessment,
    ExtractionBlockType,
    RiskAssessmentStatus,
)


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


def test_risk_migration_up_check_and_empty_downgrade(tmp_path, monkeypatch):
    config, _ = _alembic_config(tmp_path, monkeypatch, "risk-migration.sqlite")
    command.upgrade(config, "head")
    command.check(config)
    # Empty risk tables: downgrade is permitted and re-upgrade is clean.
    command.downgrade(config, "0011_clause_lawyer_review")
    command.upgrade(config, "head")
    command.check(config)


def test_risk_migration_downgrade_refuses_with_data(tmp_path, monkeypatch):
    config, database = _alembic_config(tmp_path, monkeypatch, "risk-migration-data.sqlite")
    command.upgrade(config, "head")

    engine = create_engine(f"sqlite:///{database.as_posix()}")

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    now = datetime.now(UTC)
    with Session(engine) as session:
        contract = Contract(title="Risk Migration Agreement", status=ContractStatus.DRAFT)
        version = ContractVersion(
            version_number=1, original_filename="agreement.pdf",
            storage_key="risk-migration/1.pdf", content_type="application/pdf",
            file_size=100, sha256="b" * 64,
        )
        contract.versions.append(version)
        extraction = ContractVersionExtraction(extracted_at=now - timedelta(hours=1))
        version.extractions.append(extraction)
        version.current_extraction = extraction
        block = ContractExtractionBlock(
            block_index=0, block_type=ExtractionBlockType.PAGE, page_number=1,
            text="Supplier shall defend and indemnify Customer from claims.",
        )
        extraction.blocks.append(block)
        analysis = ContractVersionClauseAnalysis(
            version=version, source_extraction=extraction,
            ruleset_version=CLAUSE_SEGMENTATION_RULESET_VERSION,
            status=ClauseAnalysisStatus.COMPLETED, started_at=now - timedelta(hours=1),
            completed_at=now,
        )
        session.add(contract)
        session.flush()
        clause = ContractClause(
            analysis=analysis, source_order=0, hierarchy_level=0, text=block.text,
            boundary_confidence=0.9,
            classification_status=ClauseClassificationStatus.UNCLASSIFIED,
        )
        clause.source_spans.append(ContractClauseSourceSpan(
            analysis_id=analysis.id, source_extraction_id=extraction.id,
            source_block=block, span_order=0, start_char=0, end_char=len(block.text)))
        session.add(clause)
        session.add(ContractVersionRiskAssessment(
            contract_version_id=version.id, clause_analysis_id=analysis.id,
            source_extraction_id=extraction.id, taxonomy_version="risk-taxonomy/1.0",
            ruleset_version="risk-rules/1.0", status=RiskAssessmentStatus.COMPLETED,
            started_at=now))
        session.commit()

    with pytest.raises(RuntimeError, match="refusing to destroy risk data"):
        command.downgrade(config, "0011_clause_lawyer_review")

    # Risk data (and Phase 3 data) intact after the refused downgrade.
    # Note: contract_version_id column was added in M1 (0013), so it does not exist
    # after downgrade to 0011; verify risk assessments persist instead.
    with Session(engine) as session:
        assert session.scalar(select(ContractVersionRiskAssessment)) is not None
        # Use id-only select to avoid requiring new M1 columns after downgrade
        assert session.scalar(select(ContractClause.id)) is not None
    engine.dispose()
    # Bring database back to head for metadata check
    command.upgrade(config, "head")
    command.check(config)
