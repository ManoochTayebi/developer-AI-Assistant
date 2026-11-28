import os
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from demo.api import app
from demo.db import connect, setup
from demo.worker import process

pytestmark = pytest.mark.skipif(not os.getenv("DATABASE_URL"), reason="requires PostgreSQL")
ALICE = {"X-Identity": "alice", "X-Team": "orders"}
RUTH = {"X-Identity": "ruth", "X-Team": "orders"}
EVA = {"X-Identity": "eva", "X-Team": "finance"}


def test_durable_interrupt_duplicate_and_tenant_scope(tmp_path, monkeypatch):
    monkeypatch.setenv("WORK_ROOT", str(tmp_path))
    setup()
    client = TestClient(app)
    item = client.get("/options").json()["work_items"][0]
    def submit(i):
        response = client.post("/runs", headers=ALICE if i % 2 == 0 else EVA, json={"item": item})
        assert response.status_code == 201
        return response.json()["id"]
    with ThreadPoolExecutor(max_workers=5) as pool:
        ids = list(pool.map(submit, range(10)))
    assert len(set(ids)) == 10
    run = ids[0]
    assert client.get(f"/runs/{run}", headers=EVA).status_code == 404
    def advance():
        with connect() as conn:
            job = conn.execute("SELECT id FROM jobs WHERE run_id=%s ORDER BY created DESC LIMIT 1", (run,)).fetchone()["id"]
        process(job)
        process(job)  # delivery duplicated after durable commit
        return client.get(f"/runs/{run}", headers=ALICE).json()
    try:
        detail = advance()
        gate = detail["gate"]
        assert detail["status"] == "design_review" and detail["worker"] is None
        decision = {"action": "reject", "version": gate["version"], "interrupt_id": gate["id"]}
        assert client.post(f"/runs/{run}/review", headers=ALICE, json=decision).status_code == 403
        assert client.post(f"/runs/{run}/review", headers=RUTH, json={**decision, "version": "old"}).status_code == 409
        assert client.post(f"/runs/{run}/review", headers=RUTH, json=decision).status_code == 200
        assert client.post(f"/runs/{run}/review", headers=RUTH, json=decision).status_code == 409
        assert advance()["status"] == "cancelled"
    finally:
        for i, rid in enumerate(ids):
            client.post(f"/runs/{rid}/cancel", headers=ALICE if i % 2 == 0 else EVA)
