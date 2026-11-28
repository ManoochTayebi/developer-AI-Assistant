"""Fixed entrypoint in the disposable container. Accept data, never shell commands."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path


def main():
    job = json.load(sys.stdin)
    for name, content in job["files"].items():
        if not re.fullmatch(r"(orders|generated_tests)/[A-Za-z_][A-Za-z0-9_]*\.py", name):
            raise ValueError("unexpected file")
        path = Path("/work") / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(content)
    command = {
        "mandatory": ["python", "-I", "-m", "pytest", "-q", "-p", "no:cacheprovider", "/opt/checks/test_orders.py"],
        "tests": ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "generated_tests"],
        "security": ["bandit", "--ignore-nosec", "-r", "orders", "-q"],
    }[job["check"]]
    with open("/work/check.log", "w+") as output:
        result = subprocess.run(command, stdout=output, stderr=subprocess.STDOUT, timeout=35,
                                env={**os.environ, "FEATURES": ",".join(job["features"]),
                                     "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"})
        output.seek(0)
        print(json.dumps({"passed": result.returncode == 0, "output": output.read(12000)}))


if __name__ == "__main__":
    main()
