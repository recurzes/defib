import os
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

# Throwaway database only: the tests drop and recreate its public schema.
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

os.environ.setdefault("API_KEY", "test-key")
# Forced, so a GHL_MODE=live in your shell can never make tests send real SMS.
os.environ["GHL_MODE"] = "mock"
os.environ["BUSINESS_NAME"] = "Acme Lawn Care"
os.environ.pop("OPT_OUT_TEMPLATE", None)
# Always override, so tests never touch a real DATABASE_URL from your shell.
os.environ["DATABASE_URL"] = TEST_DATABASE_URL or "postgresql://unused"

MIGRATIONS = Path(__file__).parent.parent / "supabase" / "migrations"


@pytest.fixture(scope="session")
def _schema():
    if not TEST_DATABASE_URL:
        pytest.skip("set TEST_DATABASE_URL to run database tests")
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("drop schema public cascade; create schema public")
        for f in sorted(MIGRATIONS.glob("*.sql")):
            conn.execute(f.read_text())


@pytest.fixture
def db(_schema):
    with psycopg.connect(TEST_DATABASE_URL, row_factory=dict_row, autocommit=True) as conn:
        conn.execute("truncate messages, opt_outs, contacts, campaigns cascade")
        yield conn


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app, headers={"X-API-Key": os.environ["API_KEY"]})
