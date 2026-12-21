from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from app.core.config import settings

BACKEND = Path(__file__).resolve().parent.parent
BEFORE_CHECKS = "91ad4b0587de"


@pytest.fixture
def alembic_cfg(tmp_path, monkeypatch) -> Config:
    url = f"sqlite:///{(tmp_path / 'migration.db').as_posix()}"
    monkeypatch.setattr(settings, "database_url", url)
    cfg = Config()
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    return cfg


def test_migration_gives_existing_cameras_helmet(alembic_cfg):
    command.upgrade(alembic_cfg, BEFORE_CHECKS)
    engine = create_engine(settings.database_url)
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO cameras (name, area, is_active) VALUES ('Eski', 'Üretim', 1)"
        ))

    command.upgrade(alembic_cfg, "head")

    with engine.connect() as conn:
        raw = conn.execute(text("SELECT checks FROM cameras WHERE name = 'Eski'")).scalar_one()
        column = next(c for c in inspect(conn).get_columns("cameras") if c["name"] == "checks")
    assert raw == '["helmet"]'
    assert column["nullable"] is False
    engine.dispose()


def test_migration_downgrade_drops_column_and_keeps_rows(alembic_cfg):
    command.upgrade(alembic_cfg, "head")
    engine = create_engine(settings.database_url)
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO cameras (name, area, is_active) VALUES ('K', 'Depo', 1)"))

    command.downgrade(alembic_cfg, BEFORE_CHECKS)

    with engine.connect() as conn:
        names = [c["name"] for c in inspect(conn).get_columns("cameras")]
        count = conn.execute(text("SELECT count(*) FROM cameras")).scalar_one()
    assert "checks" not in names
    assert count == 1
    engine.dispose()
