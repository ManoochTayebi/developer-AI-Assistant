import json
import os
import subprocess
import uuid
from pathlib import Path

import httpx

from demo.git import git


def payload(path: Path, check: str, feature: str, revision: str = "") -> dict:
    if revision:
        names = git(path, "ls-tree", "-r", "--name-only", revision).splitlines()
        def read(name):
            return subprocess.check_output(["git", "-C", str(path), "show", f"{revision}:{name}"]).decode()
    else:
        names = [p.relative_to(path).as_posix() for p in path.glob("*/*") if p.is_file() and not p.is_symlink()]
        def read(name):
            return (path / name).read_text()
    files = {n: read(n) for n in names if n.startswith(("orders/", "generated_tests/")) and n.endswith(".py")
             and (check == "tests" or n.startswith("orders/"))}
    features = {n.split("/")[1] for n in names if n.startswith(".acceptance/")}
    return {"files": files, "features": sorted(features | {feature}), "check": check}


def launch(job: dict) -> dict:
    name = "orders-check-" + uuid.uuid4().hex
    cmd = ["docker", "run", "--rm", "-i", "--name", name, "--network", "none",
           "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges", "--user", "65534:65534",
           "--cpus=1", "--memory=256m", "--pids-limit=64", "--ulimit", "fsize=1048576:1048576",
           "--tmpfs", "/work:rw,nosuid,nodev,noexec,size=16m,mode=1777",
           "--tmpfs", "/tmp:rw,nosuid,nodev,noexec,size=16m,mode=1777", "orders-sandbox:local"]
    try:
        result = subprocess.run(cmd, input=json.dumps(job), capture_output=True, text=True, timeout=50)
    except subprocess.TimeoutExpired:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=10)
        return {"passed": False, "output": "Sandbox deadline exceeded"}
    if result.returncode == 125:
        raise RuntimeError("Sandbox unavailable: " + result.stderr[-1000:])
    if result.returncode:
        return {"passed": False, "output": result.stderr[-2000:]}
    return json.loads(result.stdout)


def check(path: Path, kind: str, feature: str, revision: str = "") -> dict:
    job = payload(path, kind, feature, revision)
    launcher = os.getenv("LAUNCHER_URL")
    if launcher:
        response = httpx.post(launcher + "/check", json=job, timeout=65)
        response.raise_for_status()
        return response.json()
    return launch(job)
