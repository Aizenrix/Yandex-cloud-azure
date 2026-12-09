"""Verify business flows against the isolated test instance."""
import base64
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import tempfile
from time import perf_counter

from fastapi.testclient import TestClient

from accounts import initialize


with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    os.environ.update(TECHNODOM_STATE=str(root / "state.json"), TECHNODOM_USERS=str(root / "users.json"),
                      TECHNODOM_SECRET=str(root / "secret"))
    (root / "secret").write_text(os.urandom(32).hex())
    credentials = initialize(root / "users.json")
    from app import app
    from seed import DATA
    from storage import JsonStore

    headers = {"x-technodom-request": "1"}

    def login(role):
        client = TestClient(app, headers=headers)
        outcome = client.post("/api/login", json={"username": role, "password": credentials[role]})
        assert outcome.status_code == 200, outcome.text
        return client

    manager, buyer, warehouse, accountant, director = map(login, ("manager", "buyer", "warehouse", "accountant", "director"))
    assert manager.get("/").status_code == 200
    assert manager.get("/api/products?q=nvme").json()[0]["id"] == "ssd"
    assert manager.get("/api/customers?q=учебный").json()
    assert warehouse.get("/api/salaries").status_code == 403
    assert warehouse.get("/api/payments").status_code == 403
    assert TestClient(app).get("/api/documents/anything").status_code == 401

    delivery = buyer.post("/api/supplies", json={"supplier_id": "demo-supplier", "product_id": "ssd", "quantity": 2})
    assert delivery.status_code == 200, delivery.text
    url = f"/api/supplies/{delivery.json()['id']}/receive"
    assert warehouse.post(url, json={}).status_code == 200
    assert warehouse.post(url, json={}).status_code == 409

    def buy(_):
        start = perf_counter()
        response = manager.post("/api/orders", json={
            "customer_id": "demo-customer", "items": [{"product_id": "psu", "quantity": 3}],
        })
        return response, perf_counter() - start

    with ThreadPoolExecutor(10) as pool:
        results = list(pool.map(buy, range(10)))
    assert sorted(result.status_code for result, _ in results) == [200] + [409] * 9
    max_latency = max(t for _, t in results)
    assert max_latency < 2, max_latency
    order = next(result.json() for result, _ in results if result.status_code == 200)
    url = f"/api/orders/{order['id']}"
    assert "total" not in warehouse.get("/api/orders").json()[0]
    assert manager.post(url + "/pay", json={}).status_code == 403
    assert accountant.post(url + "/pay", json={}).status_code == 200
    assert accountant.post(url + "/pay", json={}).status_code == 409
    assert warehouse.post(url + "/issue", json={}).status_code == 200
    psu = next(p for p in warehouse.get("/api/products").json() if p["id"] == "psu")
    assert psu["stock"] == psu["reserved"] == 0
    assert director.get("/api/reports").json()["revenue"] == order["total"]

    cancelled = manager.post("/api/orders", json={
        "customer_id": "demo-customer", "items": [{"product_id": "ram", "quantity": 1}],
    }).json()
    assert manager.post(f"/api/orders/{cancelled['id']}/cancel", json={}).status_code == 200

    src = b"TechnoDom test document"
    upload = {"order_id": order["id"], "name": "Накладная.txt", "content": base64.b64encode(src).decode()}
    docs = [accountant.post("/api/documents", json=upload).json() for _ in range(2)]
    assert [doc["version"] for doc in docs] == [1, 2]
    doc_url = "/api/documents/" + docs[1]["id"]
    assert accountant.get(doc_url).content == src
    assert warehouse.get(doc_url).status_code == 403
    assert TestClient(app).get(doc_url).status_code == 401

    batch = {"key": "catalog-smoke", "products": [{"name": "Кабель", "price": 9900, "supplier_id": "demo-supplier"}]}
    assert buyer.post("/api/imports", json=batch).json() == buyer.post("/api/imports", json=batch).json()
    reloaded = JsonStore(root / "state.json", DATA).read()
    assert sum(p["name"] == "Кабель" for p in reloaded["products"]) == 1
    assert len(reloaded["payments"]) == 1
    assert len(reloaded["documents"]) == 2
    print(f"OK: роли, поставка, оплата, выдача, отмена, версии документов, повторный импорт и JSON. 10 запросов: максимум {max_latency:.3f} с.")
