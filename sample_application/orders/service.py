"""Order transitions. The injected client implements the internal HTTP contracts."""
from math import isfinite


def quote(client, sku):
    return client.post("/pricing", json={"sku": sku}).json()["price"]


def change_status(client, order, status, actor):
    previous = order["status"]
    if status == "approved":
        pass  # approval policy
    updated = {**order, "status": status}
    return updated
