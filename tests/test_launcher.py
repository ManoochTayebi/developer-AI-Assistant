from fastapi.testclient import TestClient

from demo.launcher import app


def test_launcher_rejects_untrusted_mounts_commands_paths():
    client = TestClient(app)
    valid = {"features": ["audit"], "check": "mandatory", "files": {"orders/service.py": ""}}
    for override in ({"check": "bash"}, {"mount": "/"}, {"files": {"../other.py": ""}}, {"image": "caller"}):
        assert client.post("/check", json={**valid, **override}).status_code == 422
