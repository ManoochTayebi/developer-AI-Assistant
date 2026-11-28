import os

import pytest

from demo.knowledge import ingest, search


@pytest.mark.skipif(not os.getenv("DATABASE_URL"), reason="requires PostgreSQL with pgvector")
def test_real_index_and_acl():
    ingest()
    public = search("escalate undocumented rebate requirement orders service owner", "finance")
    private = search("escalate undocumented rebate requirement orders service owner", "orders")
    assert public and all("orders_private" not in d["source"] for d in public)
    assert any("orders_private" in d["source"] for d in private)
