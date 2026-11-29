"""Scripted model outputs for repeatable interviews. No generated code is imported."""
APPROVAL = '''if order["total_eur"] > 100000:
            try:
                response = client.post("/authorization", json={"actor": actor, "permission": "orders.approve.high"})
                response.raise_for_status()
                allowed = response.json().get("allowed") is True
            except Exception as exc:
                raise PermissionError("Authorization unavailable") from exc
            if not allowed:
                raise PermissionError("Manager permission required")'''
PRICING = '''try:
        response = client.post("/pricing", json={"sku": sku})
        response.raise_for_status()
        price = response.json()["price"]
        if isinstance(price, bool) or not isinstance(price, (int, float)) or not isfinite(price) or price < 0:
            raise ValueError("Invalid price")
        return price
    except Exception as exc:
        raise ValueError("Invalid pricing response") from exc'''
EVENT = '''client.post("/audit", json={"order_id": order["id"], "previous": previous, "status": status, "actor": actor}).raise_for_status()'''


def edit(source, feature, scenario, attempt):
    if scenario == "repair" and attempt == 0:
        return source + "\n# First mock attempt missed the acceptance criterion.\n"
    source = source.replace("\n# First mock attempt missed the acceptance criterion.\n", "")
    if feature == "pricing":
        source = source.replace('return client.post("/pricing", json={"sku": sku}).json()["price"]', PRICING)
    if feature == "high_value":
        source = source.replace("pass  # approval policy", APPROVAL)
    if feature in {"audit", "high_value"}:
        condition = 'status != previous' if feature == "audit" else 'status == "approved" and status != previous'
        if EVENT in source:
            if feature == "audit":
                source = source.replace('if status == "approved" and status != previous:', 'if status != previous:')
        else:
            source = source.replace("    return updated", f"    if {condition}:\n        {EVENT}\n    return updated")
    if scenario == "security" and "assert actor" not in source:
        source = source.replace('    previous =', '    assert actor\n    previous =')
    return source


GENERATED = '''from orders.service import change_status


def test_no_mutation():
    order = {"id": "T", "total_eur": 1, "status": "open"}
    assert change_status(None, order, "open", "dev") == order
    assert order["status"] == "open"
'''

GENERATED_FEATURES = {
    "pricing": '''
def test_bad_quote():
    import pytest
    from orders.service import quote
    with pytest.raises(ValueError):
        quote(None, "bad")
''',
    "high_value": '''
def test_missing_authority():
    import pytest
    with pytest.raises(PermissionError):
        change_status(None, {"id": "T", "total_eur": 120000, "status": "open"}, "approved", "staff")
''',
    "audit": '''
def test_recorded_actor():
    events = []
    class Recorder:
        def post(self, path, json):
            events.append((path, json["actor"]))
            return self
        def raise_for_status(self):
            pass
    change_status(Recorder(), {"id": "T", "total_eur": 4, "status": "open"}, "closed", "staff")
    assert events == [("/audit", "staff")]
''',
}
