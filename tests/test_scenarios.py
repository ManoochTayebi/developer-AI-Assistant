import os
from pathlib import Path
from threading import Barrier

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from demo.git import LocalGit, ROOT, git
from demo.graph import build, initial
from demo.models import WorkItem
from demo.sandbox import check
from test_workflow import decide, start


def test_conflicting_work_items_preserve_first_merge(tmp_path):
    audit_graph, audit_cfg, audit = start(tmp_path, feature="audit")
    high_graph, high_cfg, high = start(tmp_path, feature="high_value")
    audit_pr = decide(audit_graph, audit_cfg, audit)
    high_pr = decide(high_graph, high_cfg, high)
    assert audit_pr["target_revision"] == high_pr["target_revision"]
    assert decide(audit_graph, audit_cfg, audit_pr)["status"] == "completed"
    conflict = decide(high_graph, high_cfg, high_pr)
    assert conflict["status"] == "conflict"
    assert conflict["final_approval"] == {}
    assert git(Path(high["workspace_path"]), "rev-parse", "main") == audit_pr["code_revision"]


def test_moving_target_requires_fresh_ci_and_review(tmp_path):
    checks = []
    def inspect(path, kind, feature, revision=""):
        checks.append((kind, revision))
        return {"passed": True, "output": "test double"}
    graph, cfg, design = start(tmp_path, inspect)
    candidate = decide(graph, cfg, design)
    other_path, _ = LocalGit(tmp_path).workspace("36093e91-f9d8-4c4a-ac4e-282ada773820")
    (other_path / "notes.txt").write_text("Independent approved change.")
    old, new = LocalGit(tmp_path).candidate(other_path, "pricing")
    assert LocalGit(tmp_path).merge(old, new)
    fresh = decide(graph, cfg, candidate)
    assert fresh["status"] == "code_review"
    assert fresh["target_revision"] == new
    assert fresh["final_approval"] == {}
    assert fresh["__interrupt__"][0].value["version"] != candidate["__interrupt__"][0].value["version"]
    assert {kind for kind, revision in checks if revision == fresh["code_revision"]} == {"tests", "security", "mandatory"}
    assert decide(graph, cfg, fresh)["status"] == "completed"


def test_parallel_readers_and_denied_actions(tmp_path):
    store = LocalGit(tmp_path)
    item = WorkItem.model_validate_json((ROOT / "examples/work_items/audit.json").read_text())
    state = initial(item, store, scenario="traversal")
    readers = Barrier(2, timeout=15)
    validators = Barrier(2, timeout=15)
    events = []
    def event(kind, data):
        events.append((kind, data))
        if kind == "stage" and data["stage"] in {"plan", "integrate"}:
            readers.wait()
        if kind == "stage" and data["stage"] in {"test", "scan"}:
            validators.wait()
    graph = build(store, InMemorySaver(), event, lambda *args: {"passed": True, "output": "test double"})
    cfg = {"configurable": {"thread_id": state["run_id"]}}
    result = decide(graph, cfg, graph.invoke(state, cfg))
    assert result["status"] == "code_review"
    assert any(kind == "tool" and not data["allowed"] for kind, data in events)


def test_unknown_contract_needs_resolution(tmp_path):
    graph, cfg, design = start(tmp_path, scenario="missing")
    assert design["integration"]["questions"]
    assert design["api_contracts"][-1]["status"] == "unknown"
    waiting = decide(graph, cfg, design)
    assert "human resolution" in waiting["__interrupt__"][0].value["error"]
    result = decide(graph, cfg, waiting, comment="Owner deferred rebates. Implement only the documented audit scope.")
    assert result["status"] == "code_review"


@pytest.mark.skipif(os.getenv("TEST_SANDBOX") != "1", reason="requires the isolated Docker launcher")
@pytest.mark.parametrize(("feature", "scenario", "status", "repairs"), [
    ("high_value", "normal", "completed", 0), ("pricing", "repair", "completed", 1), ("audit", "security", "intervention", 3)])
def test_real_sandbox_outcomes(tmp_path, feature, scenario, status, repairs):
    graph, cfg, design = start(tmp_path, check, scenario, feature)
    result = decide(graph, cfg, design)
    if result["status"] == "code_review":
        assert all(r["passed"] for r in result["validation"]["reports"].values())
        result = decide(graph, cfg, result)
    assert result["status"] == status and result["retry_count"] == repairs
    if status == "intervention":
        assert "B101" in result["security_results"]["output"]
        assert git(Path(result["workspace_path"]), "rev-parse", "main") == result["base_commit"]


def test_merge_replay_after_another_target_update(tmp_path):
    store = LocalGit(tmp_path)
    first, old = store.workspace("a2205223-c5d3-4f65-b04e-3b002375e0dc")
    _, merged = store.candidate(first, "audit")
    assert store.merge(old, merged)
    second, target = store.workspace("6d518968-13a1-4ecf-a209-41cf324d18ec")
    _, current = store.candidate(second, "pricing")
    assert store.merge(target, current)
    assert store.merge(old, merged)
    assert git(first, "rev-parse", "main") == current
