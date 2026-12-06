from pathlib import Path

from alembic import command
from alembic.config import Config


def test_clause_segmentation_migration_up_and_down(tmp_path, monkeypatch):
    repository = Path(__file__).resolve().parents[2]
    backend = repository / "backend"
    monkeypatch.syspath_prepend(str(backend))
    database = tmp_path / "clause-migration.sqlite"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database.as_posix()}")

    config = Config(str(backend / "alembic.ini"))
    config.set_main_option("script_location", str(backend / "alembic"))
    config.set_main_option("prepend_sys_path", str(backend))
    config.set_main_option("path_separator", "os")

    command.upgrade(config, "head")
    command.check(config)
    command.downgrade(config, "0007_clause_segmentation")
    command.upgrade(config, "head")
    command.downgrade(config, "0006_clause_knowledge_foundation")
    command.upgrade(config, "head")

