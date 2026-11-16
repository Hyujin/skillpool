# [START] DAY6-STEP48B-003: Test database isolation

import os

import pytest
from dotenv import load_dotenv
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.modules.auth.router import get_db
from app.shared.models import Base


load_dotenv()

TEST_DATABASE_URL = URL.create(
    drivername="postgresql+psycopg",
    username="portal_user",
    password=os.environ["POSTGRES_PASSWORD"],
    host="127.0.0.1",
    port=int(os.environ.get("TEST_POSTGRES_PORT", "5433")),
    database="teyvatcore_test",
)

# Safety check: never allow tests to target the development database.
assert TEST_DATABASE_URL.database == "teyvatcore_test"

test_engine = create_engine(
    TEST_DATABASE_URL,
    pool_pre_ping=True,
)

TestingSessionLocal = sessionmaker(
    bind=test_engine,
    autoflush=False,
    expire_on_commit=False,
)

# [START] DAY6-STEP50A: Initialize isolated test schema

@pytest.fixture(scope="session")
def test_database():
    """Initialize the isolated PostgreSQL test database."""

    with test_engine.connect() as connection:
        database_name = connection.scalar(
            text("SELECT current_database()")
        )

    if database_name != "teyvatcore_test":
        raise RuntimeError(
            f"Unsafe test database: {database_name}"
        )

    # Create missing application tables in the test database.
    Base.metadata.create_all(bind=test_engine)

    yield test_engine

    test_engine.dispose()

# [END] DAY6-STEP50A

# [START] DAY6-STEP50D: Transaction-isolated database session

@pytest.fixture
def db_session(test_database):
    """Provide a session whose changes are rolled back after each test."""

    connection = test_engine.connect()
    transaction = connection.begin()

    session = TestingSessionLocal(
        bind=connection,
        join_transaction_mode="create_savepoint",
    )

    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()

# [END] DAY6-STEP50D


@pytest.fixture
def client(db_session):
    """Provide a FastAPI client using the test database."""

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()

# [END] DAY6-STEP48B-003

# [START] FILES-TEST-STORAGE-ISOLATION

@pytest.fixture
def isolated_upload_dir(tmp_path, monkeypatch):
    """
    Redirect file uploads to an isolated temporary directory.

    Prevents automated tests from writing to the development
    application's uploads directory.
    """
    from app.modules.files import router as files_router

    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()

    monkeypatch.setattr(
        files_router,
        "UPLOAD_DIR",
        upload_dir,
    )

    yield upload_dir

# [END] FILES-TEST-STORAGE-ISOLATION
