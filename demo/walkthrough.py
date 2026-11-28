"""Drive the same FastAPI routes as the dashboard. Reviews are interactive by default."""
import argparse
import os
import time

import httpx


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("feature", choices=["pricing", "audit", "high_value"])
    parser.add_argument("--scenario", default="normal", choices=["normal", "repair", "missing", "security", "denied", "traversal"])
    parser.add_argument("--approve-demo", action="store_true", help="simulate both human decisions for a synthetic smoke test")
    args = parser.parse_args()
    headers = {"X-Identity": "alice", "X-Team": "orders"}
    with httpx.Client(base_url=os.getenv("API_URL", "http://127.0.0.1:8000"), headers=headers, timeout=15) as client:
        options = client.get("/options").raise_for_status().json()
        item = next(item for item in options["work_items"] if item["id"] == args.feature)
        rid = client.post("/runs", json={"item": item, "scenario": args.scenario}).raise_for_status().json()["id"]
        print("Run", rid, flush=True)
        last = None
        deadline = time.monotonic() + 1800
        while time.monotonic() < deadline:
            d = client.get("/runs/" + rid).raise_for_status().json()
            status = d["status"], d["stage"], d["worker"]
            if status != last:
                print(*status, flush=True)
                last = status
            gate = d["gate"]
            if gate:
                print(gate, flush=True)
                if gate["kind"] == "code":
                    print(d["state"]["diff"], flush=True)
                action = "approve" if args.approve_demo else input("approve / reject / changes: ").strip()
                comment = "Synthetic smoke-test decision" if args.approve_demo else input("Review notes: ")
                client.post(f"/runs/{rid}/review", headers={"X-Identity": "ruth", "X-Team": "orders"},
                            json={"action": action, "version": gate["version"], "interrupt_id": gate["id"],
                                  "comment": comment}).raise_for_status()
            elif d["status"] in {"failed", "conflict", "cancelled", "completed", "intervention"}:
                print("Repairs", d["state"].get("retry_count"), "Jobs", [(j["status"], j["error"]) for j in d["jobs"]])
                if d["status"] != "completed":
                    raise SystemExit(1)
                return
            time.sleep(0.5)
        raise TimeoutError(f"Run {rid} exceeded the walkthrough deadline")


if __name__ == "__main__":
    main()
