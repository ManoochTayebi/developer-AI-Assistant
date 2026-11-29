"""Real broker redelivery, two independent worker processes and ten parked workflows."""
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pika
import pytest
from fastapi.testclient import TestClient

from demo.api import app
from demo.db import connect

pytestmark = pytest.mark.skipif(not (os.getenv("AMQP_URL") and os.getenv("DATABASE_URL")),
                                reason="requires RabbitMQ and isolated PostgreSQL")


def test_redelivery_and_ten_workflows(tmp_path):
    queue = "test-orders-" + uuid4().hex
    env = {**os.environ, "WORK_ROOT": str(tmp_path), "WORK_QUEUE": queue}
    client = TestClient(app)
    item = client.get("/options").json()["work_items"][0]
    def submit(i):
        who, team = ("alice", "orders") if i % 2 else ("eva", "finance")
        return client.post("/runs", headers={"X-Identity": who, "X-Team": team},
                           json={"item": item}).raise_for_status().json()["id"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        runs = list(pool.map(submit, range(10)))

    child = """
import os
import demo.graph as graph
from demo.worker import consume
original = graph.agent
def crash(role, *args):
    if role == 'design':
        os._exit(47)
    return original(role, *args)
graph.agent = crash
consume()
"""
    workers = []
    try:
        failed = subprocess.run([sys.executable, "-c", child], env=env, stdout=subprocess.DEVNULL, timeout=60)
        assert failed.returncode == 47
        for _ in range(2):
            workers.append(subprocess.Popen([sys.executable, "-m", "demo.worker"], env=env, stdout=subprocess.DEVNULL))
        deadline = time.monotonic() + 100
        while time.monotonic() < deadline:
            with connect() as conn:
                rows = conn.execute("SELECT status,worker,state FROM runs WHERE id=ANY(%s::uuid[])", (runs,)).fetchall()
            if all(r["status"] == "design_review" for r in rows):
                break
            time.sleep(0.3)
        assert len(rows) == 10 and all(r["status"] == "design_review" and r["worker"] is None for r in rows)
        assert len({r["state"]["workspace_path"] for r in rows}) == 10
        assert len({r["state"]["branch"] for r in rows}) == 10
        with connect() as conn:
            jobs = conn.execute("SELECT status,attempts FROM jobs WHERE run_id=ANY(%s::uuid[])", (runs,)).fetchall()
        assert all(j["status"] == "done" for j in jobs)
        assert sorted(j["attempts"] for j in jobs) == [1]*9 + [2]
    finally:
        for worker in workers:
            worker.terminate()
            worker.wait(timeout=10)
        with pika.BlockingConnection(pika.URLParameters(env["AMQP_URL"])) as broker:
            broker.channel().queue_delete(queue=queue)
