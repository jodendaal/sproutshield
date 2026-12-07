from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import StaticPool, create_engine, inspect

from app.db import models  # noqa: F401
from app.db.base import Base
from app.db.migrations import get_alembic_config, run_migrations


def _create_memory_engine():
    return create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )


def test_alembic_migrations_have_zero_model_drift():
    engine = _create_memory_engine()
    run_migrations(engine)

    with engine.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"compare_type": True})
        diffs = compare_metadata(ctx, Base.metadata)

    assert diffs == []


def test_alembic_downgrade_and_upgrade_roundtrip():
    engine = _create_memory_engine()
    cfg = get_alembic_config()

    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")
        assert set(Base.metadata.tables.keys()).issubset(set(inspect(conn).get_table_names()))

        command.downgrade(cfg, "base")
        remaining = [t for t in inspect(conn).get_table_names() if t != "alembic_version"]
        assert remaining == []

        command.upgrade(cfg, "head")
        assert set(Base.metadata.tables.keys()).issubset(set(inspect(conn).get_table_names()))
