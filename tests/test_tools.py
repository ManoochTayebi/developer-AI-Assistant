from demo.catalog import catalog, probe
from demo.knowledge import search
from demo.tools import Gateway


def test_catalog_and_probe():
    assert catalog("/authorization")["status"] == "verified"
    assert catalog("/pricing")["status"] == "inferred"
    assert len(catalog("/pricing")["evidence"]) == 2
    assert probe("/pricing")["matched"]
    assert catalog("/rebates")["status"] == "unknown"


def test_access_filters_and_tools(tmp_path):
    events = []
    g = Gateway("development", {"workspace_path": str(tmp_path)}, lambda k, v: events.append(v), None)
    for name in ("../other/orders/service.py", "/etc/passwd", ".git/config", ".env"):
        assert g.call("read_file", {"path": name})["denied"]
    (tmp_path / "orders").symlink_to(tmp_path.parent)
    assert g.call("write_source_file", {"path": "orders/service.py", "content": "x"})["denied"]
    assert g.call("list_files", {})["denied"]
    assert g.call("merge", {})["denied"]
    assert all(not e["allowed"] for e in events)
    assert all("orders_private" not in d["source"] for d in search("rebate", "finance"))


def test_audit_service_emits_structured_event(capsys):
    import json

    assert probe("/audit")["matched"]
    assert json.loads(capsys.readouterr().out) == {
        "event": "order_status_changed", "order_id": "1", "previous": "open", "status": "shipped", "actor": "worker"}
