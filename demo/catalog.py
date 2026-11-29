"""Read published OpenAPI, inspect legacy Python ASTs, and check fixed synthetic requests."""
import ast
import os

import httpx
from fastapi.testclient import TestClient
from pydantic import ValidationError

from demo.git import ROOT
from demo.mock_api import app, Decision, Price, Receipt

SAMPLES = {"/authorization": ({"actor": "manager", "permission": "orders.approve.high"}, Decision),
           "/pricing": ({"sku": "A"}, Price),
           "/audit": ({"order_id": "1", "previous": "open", "status": "shipped", "actor": "worker"}, Receipt)}
NEEDED = {"high_value": ["/authorization", "/audit"], "audit": ["/audit"], "pricing": ["/pricing"]}


def discover():
    evidence = []
    fields = set()
    for path in sorted((ROOT / "knowledge/legacy").glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, ast.Subscript) or not isinstance(node.slice, ast.Constant):
                continue
            calls = [call for call in ast.walk(node.value) if isinstance(call, ast.Call)
                     and isinstance(call.func, ast.Attribute) and call.func.attr == "post"]
            if any(call.args and isinstance(call.args[0], ast.Constant) and call.args[0].value == "/pricing" for call in calls):
                fields.add(node.slice.value)
                evidence.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    return fields, evidence


def catalog(endpoint):
    base = {"name": endpoint.strip("/").title(), "endpoint": endpoint, "method": "POST",
            "version": "1", "authentication": "none (local synthetic service)", "owner": "Unassigned",
            "status": "unknown", "evidence": [], "request_schema": {}, "response_schema": {}}
    spec = app.openapi()
    if endpoint in spec["paths"]:
        operation = spec["paths"][endpoint]["post"]
        def schema(body):
            ref = body["content"]["application/json"]["schema"]["$ref"].split("/")[-1]
            return spec["components"]["schemas"][ref]
        base.update(owner={"/audit": "Compliance", "/authorization": "Identity"}[endpoint],
                    request_schema=schema(operation["requestBody"]), response_schema=schema(operation["responses"]["200"]),
                    status="verified", evidence=["mock OpenAPI 1.0#" + endpoint])
    elif endpoint == "/pricing":
        fields, evidence = discover()
        if fields:
            base.update(owner="Pricing", status="inferred", request_schema={"required": ["sku"]},
                        response_schema={"required": sorted(fields)}, evidence=evidence)
    return base


def probe(endpoint):
    if endpoint not in SAMPLES:
        return {"matched": False, "endpoint": endpoint, "detail": "No operator-owned probe"}
    body, schema = SAMPLES[endpoint]
    url = os.getenv("MOCK_API_URL")
    with (httpx.Client(base_url=url, timeout=5) if url else TestClient(app)) as client:
        try:
            response = client.post(endpoint, json=body)
            response.raise_for_status()
            value = schema.model_validate(response.json()).model_dump()
        except (httpx.HTTPError, ValidationError, ValueError) as exc:
            return {"endpoint": endpoint, "matched": False, "detail": type(exc).__name__}
        expected = {"/authorization": {"allowed": True}, "/audit": {"recorded": True}, "/pricing": {"price": 12.5}}
        return {"endpoint": endpoint, "matched": value == expected[endpoint], "response": value,
                "evidence": "operator-owned synthetic contract example"}
