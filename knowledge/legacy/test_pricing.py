def test_legacy_example(client):
    assert client.post("/pricing", json={"sku": "A"}).json()["price"] == 12.5
