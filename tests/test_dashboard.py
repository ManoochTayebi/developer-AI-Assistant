import os

import httpx
import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from demo.api import app
from demo.git import ROOT


@pytest.mark.skipif(not os.getenv("DATABASE_URL"), reason="uses the real backend with a test database")
def test_dashboard_navigation(monkeypatch):
    client = TestClient(app)
    def request(method, url, **kwargs):
        kwargs.pop("timeout", None)
        return client.request(method, httpx.URL(url).path, **kwargs)
    monkeypatch.setattr(httpx, "request", request)
    ui = AppTest.from_file(str(ROOT / "dashboard/app.py"), default_timeout=45).run()
    assert not ui.exception
    ui.sidebar.radio[0].set_value("Submit work").run()
    assert not ui.exception and "Specification" in [w.label for w in ui.text_area]
    ui.sidebar.radio[0].set_value("Monitoring").run()
    assert not ui.exception and len(ui.metric) == 4
