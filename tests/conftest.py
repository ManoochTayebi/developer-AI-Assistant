"""When PostgreSQL is available, isolate test runs from workers and from the user's demo data."""
import os
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo


@pytest.fixture(scope="session", autouse=True)
def test_environment():
    with pytest.MonkeyPatch.context() as env:
        env.setenv("LLM_MODE", "mock")
        env.setenv("EMBEDDING_MODE", "mock")
        env.delenv("MOCK_API_URL", raising=False)
        original = os.getenv("DATABASE_URL")
        if not original:
            yield
            return
        name = "orders_test_" + uuid4().hex
        with psycopg.connect(original, autocommit=True) as admin:
            admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
            env.setenv("DATABASE_URL", make_conninfo(**{**conninfo_to_dict(original), "dbname": name}))
            try:
                from demo.db import setup
                setup()
                yield
            finally:
                admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))
