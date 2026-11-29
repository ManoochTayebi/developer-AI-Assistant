"""Independent, operator-owned tests. Selection is derived from trusted feature IDs."""
import os
import sys

import pytest

sys.path.insert(0, "/work")
from orders.service import change_status, quote

FEATURES = set(os.environ.get("FEATURES", "").split(","))


class Internal:
    def __init__(self, price=2, allowed=False, fail=False):
        self.price = price
        self.allowed = allowed
        self.fail = fail
        self.events = []

    def post(self, path, json):
        if self.fail:
            raise ConnectionError("upstream unavailable")
        if path == "/audit":
            self.events.append(json)
            data = {"recorded": True}
        elif path == "/authorization":
            assert json == {"actor": "alice", "permission": "orders.approve.high"}
            data = {"allowed": self.allowed}
        else:
            assert path == "/pricing"
            data = {"price": self.price}
        return type("Response", (), {"json": lambda self: data, "raise_for_status": lambda self: None})()


def order(total=500):
    return {"id": "O-1", "total_eur": total, "status": "open"}


def test_regression():
    assert quote(Internal(), "A") == 2
    assert change_status(Internal(), order(), "shipped", "alice")["status"] == "shipped"


@pytest.mark.skipif("high_value" not in FEATURES, reason="feature pending")
def test_authority():
    assert change_status(Internal(), order(100000), "approved", "alice")["status"] == "approved"
    for api in (Internal(), Internal(fail=True)):
        with pytest.raises(PermissionError):
            change_status(api, order(100001), "approved", "alice")
    api = Internal(allowed=True)
    assert change_status(api, order(100001), "approved", "alice")["status"] == "approved"
    assert api.events == [{"order_id": "O-1", "previous": "open", "status": "approved", "actor": "alice"}]


@pytest.mark.skipif("audit" not in FEATURES, reason="feature pending")
def test_audit():
    api = Internal(allowed=True)
    change_status(api, order(), "shipped", "alice")
    change_status(api, order(), "open", "alice")
    assert api.events == [{"order_id": "O-1", "previous": "open", "status": "shipped", "actor": "alice"}]


@pytest.mark.skipif("pricing" not in FEATURES, reason="feature pending")
def test_pricing():
    for value in (0, 12.5):
        assert quote(Internal(value), "A") == value
    for value in (-1, True, None, "1", float("inf"), float("nan")):
        with pytest.raises(ValueError):
            quote(Internal(value), "A")
    with pytest.raises(ValueError):
        quote(Internal(fail=True), "A")


@pytest.mark.skipif("pricing" not in FEATURES, reason="feature pending")
def test_missing_price_field():
    class Missing(Internal):
        def post(self, path, json):
            response = super().post(path, json)
            response.json = lambda: {}
            return response
    with pytest.raises(ValueError):
        quote(Missing(), "A")


def test_internal_http_contracts():
    from fastapi.testclient import TestClient
    from internal_service import app

    with TestClient(app) as client:
        assert quote(client, "A") == 12.5
        if "high_value" in FEATURES:
            with pytest.raises(PermissionError):
                change_status(client, order(110000), "approved", "staff")
            assert change_status(client, order(110000), "approved", "manager")["status"] == "approved"
        if "audit" in FEATURES:
            assert change_status(client, order(), "shipped", "staff")["status"] == "shipped"
