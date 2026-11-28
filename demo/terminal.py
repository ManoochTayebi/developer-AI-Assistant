"""Single-process rehearsal. The Compose platform supplies durable approvals."""
import argparse
import json
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from demo.git import LocalGit, ROOT
from demo.graph import build, initial
from demo.models import WorkItem


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("item", choices=["audit", "pricing", "high_value"])
    args = parser.parse_args()
    store = LocalGit(Path(".runtime"))
    item = WorkItem.model_validate_json((ROOT / f"examples/work_items/{args.item}.json").read_text())
    state = initial(item, store)
    graph = build(store, InMemorySaver(), lambda k, d: print(k, json.dumps(d)))
    cfg = {"configurable": {"thread_id": state["run_id"]}, "recursion_limit": 150}
    request = state
    while True:
        result = graph.invoke(request, cfg, durability="sync")
        if not result.get("__interrupt__"):
            print("Final status:", result["status"])
            return
        gate = result["__interrupt__"][0].value
        print(json.dumps(gate, indent=2))
        request = Command(resume={"version": gate["version"], "action": input("approve / changes / reject: ").strip(),
                                  "actor": "terminal-reviewer", "comment": input("Review notes: ")})


if __name__ == "__main__":
    main()
