import re
from pathlib import Path

from demo import catalog, knowledge
from demo.git import git

READ = {"list_files", "read_file", "search_code"}
ROLES = {
    "architecture": READ | {"search_knowledge"},
    "design": READ | {"search_knowledge"},
    "integration": READ | {"search_knowledge", "search_api_catalog", "call_mock_api"},
    "development": READ | {"write_source_file", "git_diff", "run_tests", "search_api_catalog"},
    "testing": READ | {"write_test_file", "run_tests"},
    "security": READ | {"run_security_scan", "search_knowledge", "git_diff"},
}
ARGS = {"list_files": [], "read_file": ["path"], "search_code": ["query"], "search_knowledge": ["query"],
        "search_api_catalog": ["endpoint"], "call_mock_api": ["endpoint"], "write_source_file": ["path", "content"],
        "write_test_file": ["path", "content"], "git_diff": [], "run_tests": [], "run_security_scan": []}


class Gateway:
    def __init__(self, role, state, event, inspect):
        self.role, self.state, self.event, self.inspect = role, state, event, inspect
        self.path = Path(state["workspace_path"])
        self.evidence = {}

    def file(self, name, writing=""):
        if not re.fullmatch(r"(orders|generated_tests)/[A-Za-z_][A-Za-z0-9_]*\.py", name):
            raise PermissionError("Path outside authorized Python files")
        path = self.path / name
        if path.resolve() != self.path.resolve() / name or (path.is_file() and path.stat().st_nlink > 1):
            raise PermissionError("Linked files are prohibited")
        if writing == "write_source_file" and name != "orders/service.py":
            raise PermissionError("Only the order service is writable")
        if writing == "write_test_file" and name != f"generated_tests/test_{self.state['work_item_id']}.py":
            raise PermissionError("Only the generated test module is writable")
        return path

    def call(self, name, args):
        try:
            if name not in ROLES[self.role] or not isinstance(args, dict) or set(args) != set(ARGS[name]):
                raise PermissionError("Tool or arguments denied for this role")
            if not all(isinstance(v, str) and len(v) <= 32000 for v in args.values()):
                raise PermissionError("Invalid argument type or length")
            result = self.execute(name, args)
        except PermissionError as exc:
            result = {"denied": True, "error": str(exc)}
        except FileNotFoundError:
            result = {"error": "File does not exist"}
        except Exception as exc:
            self.event("tool", {"role": self.role, "name": name, "args": args, "allowed": True,
                                "observation": {"error": type(exc).__name__}})
            raise
        self.event("tool", {"role": self.role, "name": name, "args": args, "allowed": "denied" not in result,
                            "observation": result})
        return result

    def execute(self, name, args):
        if name in {"read_file", "write_source_file", "write_test_file"}:
            path = self.file(args["path"], name)
            if name == "read_file":
                return {"content": path.read_text()[:32000]}
            path.parent.mkdir(exist_ok=True)
            path.write_text(args["content"])
            return {"written": args["path"]}
        if name in {"list_files", "search_code"}:
            if (self.path / "orders").is_symlink():
                raise PermissionError("Linked directories are prohibited")
            paths = sorted(p for p in self.path.glob("orders/*.py") if p.is_file() and not p.is_symlink())
            if name == "search_code":
                paths = [p for p in paths if args["query"] in self.file(p.relative_to(self.path).as_posix()).read_text()]
            return {"paths": [p.relative_to(self.path).as_posix() for p in paths]}
        if name == "search_knowledge":
            return {"documents": knowledge.search(args["query"], self.state["team_id"])}
        if name == "search_api_catalog":
            record = catalog.catalog(args["endpoint"])
            self.evidence[args["endpoint"]] = record
            return record
        if name == "call_mock_api":
            observation = catalog.probe(args["endpoint"])
            if args["endpoint"] in self.evidence:
                self.evidence[args["endpoint"]]["probe"] = observation
            return observation
        if name == "git_diff":
            return {"diff": git(self.path, "diff", self.state["base_commit"], "--", "orders")[:32000]}
        kind = "security" if name == "run_security_scan" else "tests"
        return self.inspect(self.path, kind, self.state["work_item_id"])
