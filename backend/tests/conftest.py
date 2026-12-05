"""Shared pytest fixtures with isolated per-test SQLite database."""

import os
import sys
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ["ASYNC_QUEUE_MODE"] = "inline"
os.environ["LLM_PROVIDER"] = "deterministic"

from app.core.security import create_access_token  # noqa: E402
from app.database.init_db import create_tables, seed_roles_users_and_policies  # noqa: E402
from app.database.session import SessionLocal, configure_engine  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models.models import User  # noqa: E402


@pytest.fixture()
def db_session(tmp_path):
    """Create a fresh isolated SQLite database for each test."""
    db_file = tmp_path / "test_trustlayer.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    engine = configure_engine(db_url)
    create_tables(engine)
    db = SessionLocal()
    seed_roles_users_and_policies(db)
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


@pytest.fixture()
def client(db_session):
    """FastAPI TestClient bound to the isolated test database."""
    app = create_app()
    with TestClient(app) as tc:
        yield tc


def _headers_for_email(db_session, email: str) -> dict[str, str]:
    user = db_session.query(User).filter(User.email == email).first()
    token = create_access_token(user_id=user.id, email=user.email, role=user.role.name)
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def admin_headers(db_session):
    return _headers_for_email(db_session, "admin@trustlayer.ai")


@pytest.fixture()
def reviewer_headers(db_session):
    return _headers_for_email(db_session, "reviewer@trustlayer.ai")


@pytest.fixture()
def analyst_headers(db_session):
    return _headers_for_email(db_session, "analyst@trustlayer.ai")


@pytest.fixture()
def viewer_headers(db_session):
    return _headers_for_email(db_session, "viewer@trustlayer.ai")
