"""One AMQP delivery per complete graph segment. ACK follows durable processing."""
import json
import os
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID

import pika
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command
from psycopg.types.json import Jsonb

from demo.db import connect, record
from demo.git import LocalGit
from demo.graph import build, initial
from demo.models import WorkItem

QUEUE = os.getenv("WORK_QUEUE", "order-workflows")
WORKER = f"{socket.gethostname()}-{os.getpid()}"


class Cancelled(Exception):
    pass


def publish(channel):
    # Transactional outbox. A crash between confirm and commit can duplicate a delivery.
    with connect() as conn:
        row = conn.execute("""SELECT id FROM jobs WHERE status='ready'
            ORDER BY created LIMIT 1 FOR UPDATE SKIP LOCKED""").fetchone()
        if row:
            channel.basic_publish("", QUEUE, str(row["id"]).encode(), mandatory=True,
                                  properties=pika.BasicProperties(delivery_mode=2))
            conn.execute("UPDATE jobs SET status='published',published=now() WHERE id=%s", (row["id"],))


def heartbeat(run=None):
    with connect() as conn:
        conn.execute("""INSERT INTO workers VALUES (%s,now(),%s) ON CONFLICT(name)
            DO UPDATE SET seen=now(),run_id=excluded.run_id""", (WORKER, run))


def process(job_id):
    with connect(autocommit=True) as lease:
        job = lease.execute("SELECT * FROM jobs WHERE id=%s", (job_id,)).fetchone()
        if not job:
            return
        run = str(job["run_id"])
        # Session lock survives commits and is released when a dead worker disconnects.
        lease.execute("SELECT pg_advisory_lock(hashtextextended(%s,0))", (run,))
        with connect() as conn:
            job = conn.execute("SELECT * FROM jobs WHERE id=%s FOR UPDATE", (job_id,)).fetchone()
            row = conn.execute("SELECT * FROM runs WHERE id=%s FOR UPDATE", (run,)).fetchone()
            if job["status"] in {"done", "failed"} or row["status"] == "cancelled":
                if row["status"] == "cancelled":
                    conn.execute("UPDATE jobs SET status='done' WHERE id=%s", (job_id,))
                return
            if job["attempts"] >= 3:
                conn.execute("UPDATE jobs SET status='failed' WHERE id=%s", (job_id,))
                conn.execute("UPDATE runs SET status='failed',worker=NULL WHERE id=%s", (run,))
                return
            conn.execute("UPDATE jobs SET status='processing',attempts=attempts+1 WHERE id=%s", (job_id,))
            conn.execute("UPDATE runs SET status=CASE WHEN status='merging' THEN status ELSE 'running' END,worker=%s WHERE id=%s",
                         (WORKER, run))
        def event(kind, data):
            with connect() as conn:
                if kind == "stage":
                    changed = conn.execute("""UPDATE runs SET stage=%s,status=CASE WHEN %s='merge' THEN 'merging' ELSE 'running' END
                        WHERE id=%s AND status<>'cancelled' RETURNING id""", (data["stage"], data["stage"], run)).fetchone()
                    if not changed:
                        raise Cancelled()
                record(conn, run, kind, {**data, "worker": WORKER})
            print(json.dumps({"run": run, "worker": WORKER, "event": kind, "role": data.get("role"),
                              "stage": data.get("stage")}), flush=True)
        try:
            store = LocalGit(Path(os.getenv("WORK_ROOT", ".runtime")))
            with PostgresSaver.from_conn_string(os.environ["DATABASE_URL"]) as saver:
                graph = build(store, saver, event)
                cfg = {"configurable": {"thread_id": run}, "recursion_limit": 150}
                snapshot = graph.get_state(cfg)
                decision = job["decision"]
                pending = snapshot.interrupts
                if not snapshot.values:
                    request = initial(WorkItem.model_validate(row["item"]), store, row["developer"], row["team"], row["scenario"], run)
                elif pending and decision and pending[0].id == decision["interrupt_id"]:
                    request = Command(resume=decision)
                else:
                    request = None
                # A redelivered job may already have reached its *next* interrupt or END.
                if request is not None or (snapshot.next and not pending):
                    graph.invoke(request, cfg, durability="sync")
                snapshot = graph.get_state(cfg)
                state = dict(snapshot.values)
                gate = None
                if snapshot.interrupts:
                    pause = snapshot.interrupts[0]
                    gate = {"id": pause.id, **pause.value}
                if state.get("code_revision") and state.get("target_revision"):
                    path = Path(state["workspace_path"])
                    state["diff"] = store.diff(path, state["target_revision"], state["code_revision"])[:100000]
            with connect() as conn:
                conn.execute("""UPDATE runs SET status=%s,stage=%s,worker=NULL,gate=%s,state=%s
                    WHERE id=%s AND status<>'cancelled'""",
                             (state["status"], state["status"], Jsonb(gate) if gate else None, Jsonb(state), run))
                conn.execute("UPDATE jobs SET status='done' WHERE id=%s", (job_id,))
            if state["status"] in {"completed", "cancelled"}:
                try:
                    store.release(Path(state["workspace_path"]))
                except RuntimeError:
                    event("workspace_retained", {"reason": "Checkout was not clean or was busy."})
        except Cancelled:
            lease.execute("UPDATE jobs SET status='done' WHERE id=%s", (job_id,))
        except Exception as exc:
            # Keep operational errors inspectable without logging connection strings or raw prompts.
            message = f"{type(exc).__name__}: {str(exc)[:600]}"
            with connect() as conn:
                again = job["attempts"] + 1 < 3
                conn.execute("UPDATE jobs SET status=%s,error=%s WHERE id=%s", ("ready" if again else "failed", message, job_id))
                conn.execute("UPDATE runs SET status=%s,worker=NULL WHERE id=%s AND status<>'cancelled'",
                             ("queued" if again else "failed", run))
                record(conn, run, "worker_error", {"error": message, "retry": again})


def consume():
    params = pika.URLParameters(os.environ["AMQP_URL"])
    with pika.BlockingConnection(params) as connection, ThreadPoolExecutor(max_workers=1) as executor:
        channel = connection.channel()
        channel.queue_declare(queue=QUEUE, durable=True)
        channel.confirm_delivery()
        last = 0
        while True:
            publish(channel)
            method, _, body = channel.basic_get(QUEUE, auto_ack=False)
            if not method:
                if time.monotonic() - last > 4:
                    heartbeat()
                    last = time.monotonic()
                connection.sleep(0.25)
                continue
            try:
                job_id = UUID(body.decode())
            except (UnicodeDecodeError, ValueError):
                channel.basic_reject(method.delivery_tag, requeue=False)
                continue
            with connect() as conn:
                job = conn.execute("SELECT run_id FROM jobs WHERE id=%s", (job_id,)).fetchone()
            run = job["run_id"] if job else None
            heartbeat(run)
            future = executor.submit(process, job_id)
            while not future.done():
                connection.sleep(0.5)
                if time.monotonic() - last > 4:
                    heartbeat(run)
                    last = time.monotonic()
            future.result()
            channel.basic_ack(method.delivery_tag)
            heartbeat()


if __name__ == "__main__":
    while True:
        try:
            consume()
        except pika.exceptions.AMQPError as exc:
            print(f"Broker unavailable: {type(exc).__name__}", flush=True)
            time.sleep(2)
