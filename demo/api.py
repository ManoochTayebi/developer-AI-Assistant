import json
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field
from psycopg.types.json import Jsonb

from demo.db import connect, record
from demo.git import ROOT
from demo.models import WorkItem
from demo.policy import IDENTITIES, identity

app = FastAPI(title="Agentic order development")
Actor = Annotated[tuple, Depends(identity)]


class Submit(BaseModel):
    item: WorkItem
    scenario: Literal["normal", "repair", "security", "missing", "denied", "traversal"] = "normal"


class Decision(BaseModel):
    interrupt_id: str
    version: str
    action: Literal["approve", "reject", "changes"]
    comment: str = Field(default="", max_length=2000)


@app.get("/options")
def options():
    return {"identities": IDENTITIES, "work_items": [json.loads(p.read_text()) for p in
            sorted((ROOT / "examples/work_items").glob("*.json"))]}


def authorized(conn, run_id, actor, lock=False):
    row = conn.execute("SELECT * FROM runs WHERE id=%s AND team=%s" + (" FOR UPDATE" if lock else ""),
                       (run_id, actor[1])).fetchone()
    if not row:
        raise HTTPException(404, "Run unavailable")
    return row


@app.post("/runs", status_code=201)
def submit(request: Submit, actor: Actor):
    run_id = uuid4()
    with connect() as conn:
        conn.execute("INSERT INTO runs(id, developer, team, item, scenario) VALUES (%s,%s,%s,%s,%s)",
                     (run_id, actor[0], actor[1], Jsonb(request.item.model_dump()), request.scenario))
        conn.execute("INSERT INTO jobs(id,run_id) VALUES (%s,%s)", (uuid4(), run_id))
        record(conn, run_id, "submitted", {"actor": actor[0]})
    return {"id": run_id}


@app.get("/runs")
def runs(actor: Actor):
    with connect() as conn:
        return conn.execute("""SELECT id,item->>'title' AS title,status,stage,worker,developer,created
            FROM runs WHERE team=%s ORDER BY created DESC""", (actor[1],)).fetchall()


@app.get("/runs/{run_id}")
def detail(run_id: UUID, actor: Actor):
    with connect() as conn:
        row = authorized(conn, run_id, actor)
        row["jobs"] = conn.execute("SELECT id,status,attempts,error,published FROM jobs WHERE run_id=%s ORDER BY created",
                                   (run_id,)).fetchall()
        row["events"] = conn.execute("SELECT id,kind,data,created FROM events WHERE run_id=%s ORDER BY id", (run_id,)).fetchall()
    return row


@app.post("/runs/{run_id}/review")
def review(run_id: UUID, request: Decision, actor: Actor):
    if actor[2] != "reviewer":
        raise HTTPException(403, "Team reviewer required")
    with connect() as conn:
        row = authorized(conn, run_id, actor, True)
        gate = row["gate"] or {}
        if row["status"] not in {"design_review", "code_review"} or (gate.get("id"), gate.get("version")) != (request.interrupt_id, request.version):
            raise HTTPException(409, "Review was superseded or already submitted")
        if request.action == "approve" and gate.get("integration", {}).get("questions") and not request.comment.strip():
            raise HTTPException(422, "Document the contract owner's resolution before approval")
        if request.action == "changes" and not request.comment.strip():
            raise HTTPException(422, "Describe the requested change")
        decision = {**request.model_dump(), "actor": actor[0]}
        conn.execute("INSERT INTO jobs(id,run_id,decision) VALUES (%s,%s,%s)", (uuid4(), run_id, Jsonb(decision)))
        conn.execute("UPDATE runs SET status='queued',gate=NULL WHERE id=%s", (run_id,))
        record(conn, run_id, "review", decision)
    return {"status": "queued"}


@app.post("/runs/{run_id}/cancel")
def cancel(run_id: UUID, actor: Actor):
    with connect() as conn:
        row = authorized(conn, run_id, actor, True)
        if actor[0] != row["developer"] and actor[2] != "reviewer":
            raise HTTPException(403, "Owner or reviewer required")
        if row["status"] in {"completed", "cancelled", "merging", "failed", "intervention", "conflict"}:
            raise HTTPException(409, "Run is merging or has finished")
        conn.execute("UPDATE runs SET status='cancelled',stage='cancelled',gate=NULL,worker=NULL WHERE id=%s", (run_id,))
        record(conn, run_id, "cancelled", {"actor": actor[0]})
    return {"status": "cancelled"}


@app.get("/monitor")
def monitor(actor: Actor):
    team = actor[1]
    with connect() as conn:
        counts = conn.execute("SELECT status,count(*) AS count FROM runs WHERE team=%s GROUP BY status", (team,)).fetchall()
        metrics = conn.execute("""SELECT count(*) FILTER (WHERE kind='model_request' AND data->>'mode'='live') AS llm_requests,
            count(*) FILTER (WHERE kind='model_request' AND data->>'mode'='mock') AS scripted_requests,
            count(*) FILTER (WHERE kind='stage' AND data->>'stage'='retry') AS repair_decisions,
            count(*) FILTER (WHERE kind='tool' AND data->>'allowed'='false') AS denials
            FROM events JOIN runs ON runs.id=events.run_id WHERE team=%s""", (team,)).fetchone()
        times = conn.execute("""SELECT data->>'role' AS role,avg((data->>'seconds')::float) AS mean_seconds
            FROM events JOIN runs ON runs.id=events.run_id WHERE team=%s AND kind='agent' GROUP BY 1""", (team,)).fetchall()
        workers = conn.execute("""SELECT name, seen, run_id IS NULL AS available FROM workers
            WHERE seen > now()-interval '30 seconds' ORDER BY name""").fetchall()
        jobs = conn.execute("""SELECT jobs.status,count(*) AS count FROM jobs JOIN runs ON runs.id=jobs.run_id
            WHERE team=%s GROUP BY jobs.status""", (team,)).fetchall()
    totals = {r["status"]: r["count"] for r in counts}
    finished = sum(totals.get(k, 0) for k in ("completed", "conflict", "failed", "intervention", "cancelled"))
    return {"runs": totals, "workflow_success_rate": totals.get("completed", 0)/finished if finished else None,
            "workers": workers, "jobs": jobs, "agent_times": times, **metrics}
