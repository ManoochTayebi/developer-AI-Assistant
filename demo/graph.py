import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from demo.agents import agent
from demo.git import Conflict, VersionControl
from demo.models import RunState, WorkItem
from demo.sandbox import check
from demo.tools import Gateway


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def initial(item: WorkItem, store: VersionControl, developer="alice", team="orders", scenario="normal", run_id=None):
    run = run_id or str(uuid4())
    path, base = store.workspace(run)
    return RunState(run_id=run, work_item_id=item.id, developer_id=developer, team_id=team,
                    repository_id="orders", specification=item.model_dump(), acceptance_criteria=item.acceptance_criteria,
                    workspace_path=str(path), base_commit=base, branch=f"run/{run}", retry_count=0,
                    scenario=scenario, feedback="", findings=[], status="planning")


def build(store: VersionControl, saver, event=lambda kind, data: None, inspect=check):
    graph = StateGraph(RunState)

    def node(name, action):
        def execute(s):
            event("stage", {"stage": name})
            return action(s)
        graph.add_node(name, execute)

    def perform(role, s):
        return agent(role, s, event, inspect)

    node("analyze", lambda s: {"architecture": perform("architecture", s), "design_approval": {}, "final_approval": {}})
    node("plan", lambda s: {"design": perform("design", s)})

    def integrate(s):
        report = perform("integration", s)
        return {"integration": report, "api_contracts": report["contracts"]}
    node("integrate", integrate)

    def consolidate(s):
        version = digest([s[k] for k in ("specification", "architecture", "design", "integration", "base_commit", "feedback")])
        if os.getenv("LLM_MODE", "mock") == "mock" and s["work_item_id"] not in {"pricing", "audit", "high_value"}:
            return {"design_version": version, "status": "intervention",
                    "feedback": "The scripted model implements the three sample features. Use live mode for custom specifications."}
        return {"design_version": version, "status": "design_review"}
    node("consolidate", consolidate)

    def review(s, design):
        kind = "design" if design else "code"
        version = s["design_version"] if design else digest([s["target_revision"], s["code_revision"]])
        question = {"kind": kind, "version": version}
        if design:
            question.update(plan=s["design"], integration=s["integration"])
        else:
            question.update(candidate=s["code_revision"], target=s["target_revision"], ci=s["validation"])
        for _ in range(3):
            decision = interrupt(question)
            action = decision.get("action")
            if decision.get("version") != version or action not in ("approve", "reject", "changes"):
                question = {**question, "error": "Use the displayed version and a valid review decision."}
            elif design and s["integration"]["questions"] and action == "approve" and not decision.get("comment", "").strip():
                question = {**question, "error": "Record a human resolution for the contract questions."}
            else:
                break
        else:
            return {"status": "intervention", "feedback": "Review input limit reached."}
        status = {"approve": "implementing" if design else "merging",
                  "reject": "cancelled", "changes": "replan" if design else "revise"}[action]
        return {"design_approval" if design else "final_approval": decision,
                "status": status, "feedback": decision.get("comment", "")}
    node("design_review", lambda s: review(s, True))
    node("code_review", lambda s: review(s, False))
    node("develop", lambda s: {"implementation": perform("development", s), "final_approval": {},
                                "status": "validating", "validation": {}, "code_revision": "", "pull_request_id": ""})

    def agent_check(s, role):
        report = perform(role, s)
        gateway = Gateway(role, s, event, inspect)
        name = "run_tests" if role == "testing" else "run_security_scan"
        result = gateway.call(name, {})
        return {"test_results" if role == "testing" else "security_results": {**report, **result},
                "findings": [] if result["passed"] else [result["output"]]}
    node("test", lambda s: agent_check(s, "testing"))
    node("scan", lambda s: agent_check(s, "security"))

    def validate(s):
        reports = [s["test_results"], s["security_results"],
                   inspect(Path(s["workspace_path"]), "mandatory", s["work_item_id"])]
        event("validation", {"attempt": s["retry_count"], "reports": reports})
        failures = [r["output"] for r in reports if not r["passed"]]
        return {"status": "repair" if failures else "candidate", "feedback": "\n".join(failures),
                "validation": {"passed": not failures, "mandatory": reports[-1]}}
    node("validate", validate)

    def retry(s):
        if s["retry_count"] >= int(os.getenv("REPAIR_LIMIT", "3")):
            return {"status": "intervention"}
        event("repair", {"attempt": s["retry_count"] + 1, "feedback": s["feedback"]})
        return {"retry_count": s["retry_count"] + 1, "status": "repair"}
    node("retry", retry)

    def candidate(s):
        try:
            target, revision = store.candidate(Path(s["workspace_path"]), s["work_item_id"])
        except Conflict as exc:
            return {"status": "conflict", "feedback": str(exc), "final_approval": {}}
        return {"target_revision": target, "code_revision": revision, "final_approval": {},
                "pull_request_id": "SIM-" + s["run_id"], "status": "ci"}
    node("candidate", candidate)

    def ci(s):
        path = Path(s["workspace_path"])
        results = {kind: inspect(path, kind, s["work_item_id"], s["code_revision"])
                   for kind in ("mandatory", "security", "tests")}
        event("independent_validation", {"candidate": s["code_revision"], "target": s["target_revision"], "reports": results})
        ok = all(r["passed"] for r in results.values())
        coverage = ("Registered acceptance suite and previously merged features" if s["work_item_id"] in {"pricing", "audit", "high_value"}
                    else "Protected regression suite and prior features. Reviewer must assess the custom acceptance criteria.")
        return {"validation": {"passed": ok, "reports": results, "coverage": coverage}, "status": "code_review" if ok else "repair",
                "feedback": "\n".join(r["output"] for r in results.values() if not r["passed"])}
    node("independent_ci", ci)

    def merge(s):
        target, revision = s["target_revision"], s["code_revision"]
        approval = s["final_approval"]
        if not (s["validation"]["passed"] and approval["action"] == "approve" and approval["version"] == digest([target, revision])):
            raise PermissionError("Missing validation or revision approval")
        return {"status": "completed" if store.merge(target, revision) else "target_moved"}
    node("merge", merge)
    graph.add_edge(START, "analyze")
    for child in ("plan", "integrate"):
        graph.add_edge("analyze", child)
    graph.add_edge(["plan", "integrate"], "consolidate")
    graph.add_conditional_edges("consolidate", lambda s: s["status"], {"design_review": "design_review", "intervention": END})
    def routes(source, choices):
        graph.add_conditional_edges(source, lambda s: s["status"], choices)
    routes("design_review", {"implementing": "develop", "replan": "analyze", "cancelled": END, "intervention": END})
    for child in ("test", "scan"):
        graph.add_edge("develop", child)
    graph.add_edge(["test", "scan"], "validate")
    routes("validate", {"repair": "retry", "candidate": "candidate"})
    routes("retry", {"repair": "develop", "intervention": END})
    routes("candidate", {"ci": "independent_ci", "conflict": END})
    routes("independent_ci", {"code_review": "code_review", "repair": "retry"})
    routes("code_review", {"merging": "merge", "revise": "develop", "cancelled": END, "intervention": END})
    routes("merge", {"completed": END, "target_moved": "candidate"})
    return graph.compile(checkpointer=saver)
