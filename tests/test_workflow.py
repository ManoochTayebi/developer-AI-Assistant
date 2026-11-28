import json
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from demo.git import LocalGit, ROOT, git
from demo.graph import build, initial
from demo.models import WorkItem


def start(tmp_path, inspect=lambda *args: {"passed": True, "output": "test double"}, scenario="normal", feature="audit"):
    store = LocalGit(tmp_path)
    state = initial(WorkItem.model_validate_json((ROOT / f"examples/work_items/{feature}.json").read_text()), store,
                    scenario=scenario)
    graph = build(store, InMemorySaver(), inspect=inspect)
    cfg = {"configurable": {"thread_id": state["run_id"]}, "recursion_limit": 150}
    return graph, cfg, graph.invoke(state, cfg)


def decide(graph, cfg, result, action="approve", comment=""):
    gate = result["__interrupt__"][0].value
    return graph.invoke(Command(resume={"version": gate["version"], "action": action, "actor": "reviewer",
                                        "comment": comment}), cfg)


def test_success_and_rejection(tmp_path):
    graph, cfg, design = start(tmp_path)
    pr = decide(graph, cfg, design)
    path = Path(pr["workspace_path"])
    assert git(path, "rev-parse", "main") != pr["code_revision"]
    merged = decide(graph, cfg, pr)
    assert merged["status"] == "completed"
    assert git(path, "rev-parse", "main") == pr["code_revision"]
    graph, cfg, design = start(tmp_path)
    assert decide(graph, cfg, design, "reject")["status"] == "cancelled"


def test_bounded_repair(tmp_path):
    graph, cfg, design = start(tmp_path, lambda *args: {"passed": False, "output": "failed"})
    result = decide(graph, cfg, design)
    assert result["status"] == "intervention"
    assert result["retry_count"] == 3
