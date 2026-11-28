def lookup(client, sku):
    return client.post("/pricing", json={"sku": sku}).json()["price"]
