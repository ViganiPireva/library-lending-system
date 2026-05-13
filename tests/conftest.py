"""Shared pytest fixtures.

The `API_KEY` env var is set BEFORE the app is imported so the auth path is
exercised in every test run (not skipped via the dev-mode bypass).
"""
import os

# Must precede any import of `app.*` so verify_api_key sees a real key.
os.environ.setdefault("API_KEY", "test-key-for-pytest")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models  # noqa: F401  — register tables on Base.metadata
from app.database import Base, get_db
from app.main import app
from scripts.seed import seed_database


@pytest.fixture(scope="function")
def engine():
    """Fresh in-memory SQLite engine per test. StaticPool keeps a single
    connection alive across the test so all sessions see the same DB."""
    eng = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(bind=eng)
    try:
        yield eng
    finally:
        Base.metadata.drop_all(bind=eng)
        eng.dispose()


@pytest.fixture(scope="function")
def db_session(engine):
    """Sessionmaker + seeded data per test."""
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    session = Session()
    seed_database(session)
    session.commit()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(scope="function")
def client(db_session):
    """TestClient with get_db overridden to return the test session."""

    def override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def auth_headers() -> dict[str, str]:
    return {"X-API-Key": "test-key-for-pytest"}
