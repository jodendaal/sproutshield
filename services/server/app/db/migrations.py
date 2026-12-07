from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy.engine import Engine

from app.db.base import engine as default_engine

SERVER_ROOT = Path(__file__).resolve().parents[2]


def get_alembic_config() -> Config:
    cfg = Config(str(SERVER_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVER_ROOT / "alembic"))
    cfg.attributes["skip_logging_config"] = True
    return cfg


def run_migrations(target_engine: Engine = default_engine) -> None:
    """Apply all pending Alembic migrations up to head on target_engine."""
    # Ensure all ORM models are registered on Base.metadata.
    from app.db import models  # noqa: F401

    cfg = get_alembic_config()
    with target_engine.begin() as connection:
        cfg.attributes["connection"] = connection
        command.upgrade(cfg, "head")
