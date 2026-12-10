import os

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import StaticPool, create_engine
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.migrations import run_migrations
from app.main import app

TEST_DATABASE_URL = "sqlite:///:memory:"


def _create_test_engine():
    return create_engine(
        TEST_DATABASE_URL,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )


@pytest.fixture(scope="function")
def db_session():
    engine = _create_test_engine()
    run_migrations(engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
    Base.metadata.drop_all(bind=engine)


@pytest.fixture(scope="function")
def client(db_session):
    from app.api import deps
    from app.core.geoip import geoip_service
    from app.core.notifications import notification_service
    from app.core.security import auth_rate_limiter, nonce_replay_cache, pair_rate_limiter
    from app.services.geocoding import geocoding_service

    geoip_service.reset()
    geocoding_service.reset()
    nonce_replay_cache.reset()
    pair_rate_limiter.reset()
    auth_rate_limiter.reset()
    notification_service.reset()
    SessionFactory = sessionmaker(autocommit=False, autoflush=False, bind=db_session.get_bind())
    notification_service.set_session_factory(SessionFactory)

    def override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[deps.get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    geoip_service.reset()
    geocoding_service.reset()
    nonce_replay_cache.reset()
    pair_rate_limiter.reset()
    auth_rate_limiter.reset()
    notification_service.reset()
    notification_service.set_session_factory(None)
