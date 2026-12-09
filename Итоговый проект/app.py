import base64
import binascii
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.staticfiles import StaticFiles
from itsdangerous import BadSignature, URLSafeTimedSerializer
from pydantic import BaseModel, Field, StringConstraints

from accounts import authenticate
from seed import DATA
from storage import JsonStore


ROOT = Path(__file__).parent
STORE = JsonStore(os.environ["TECHNODOM_STATE"], DATA)
USERS = json.loads(Path(os.environ["TECHNODOM_USERS"]).read_text())
SIGNER = URLSafeTimedSerializer(Path(os.environ["TECHNODOM_SECRET"]).read_text().strip(), salt="technodom-session")
COOKIE = "technodom_session"
SESSION_AGE = 8 * 60 * 60
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
OptionalText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)]
Quantity = Annotated[int, Field(gt=0, le=100_000)]
Money = Annotated[int, Field(gt=0, le=1_000_000_000)]


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def record(**fields):
    return {"id": uuid4().hex, **fields}


def problem(status, message):
    raise HTTPException(status, message)


def find(records, key):
    for item in records:
        if item["id"] == key:
            return item
    problem(404, "Запись не найдена")


def current_user(request: Request):
    try:
        login = SIGNER.loads(request.cookies.get(COOKIE, ""), max_age=SESSION_AGE)
    except BadSignature:
        problem(401, "Войдите в систему")
    if login not in USERS:
        problem(401, "Войдите в систему")
    return {"login": login, "role": USERS[login]["role"]}


def allow(*roles):
    def check(user=Depends(current_user)):
        if user["role"] not in roles:
            problem(403, "У этой роли нет доступа")
        return user
    return check


def same_origin(request: Request):
    if request.headers.get("x-technodom-request") != "1":
        problem(403, "Запрос из неподдерживаемого источника")


def change(user, action, callback):
    def apply(state):
        result = callback(state)
        state["audit"].append({"at": now(), "user": user["login"], "action": action, "object": result.get("id", "")})
        return result
    return STORE.change(apply)


def append(state, collection, **fields):
    item = record(**fields)
    state[collection].append(item)
    return item


class Login(BaseModel):
    username: Text
    password: Annotated[str, Field(min_length=1, max_length=160)]


class Customer(BaseModel):
    name: Text
    phone: OptionalText = ""
    email: OptionalText = ""


class Supplier(BaseModel):
    name: Text
    contact: OptionalText = ""


class Product(BaseModel):
    name: Text
    supplier_id: Text
    price: Money


class Line(BaseModel):
    product_id: Text
    quantity: Quantity


class NewOrder(BaseModel):
    customer_id: Text
    items: Annotated[list[Line], Field(min_length=1, max_length=30)]


class NewSupply(Line):
    supplier_id: Text


class NewDocument(BaseModel):
    order_id: Text
    name: Text
    content: Annotated[str, Field(min_length=1, max_length=1_398_104)]


class ImportProducts(BaseModel):
    key: Text
    products: Annotated[list[Product], Field(min_length=1, max_length=100)]


@app.post("/api/login", dependencies=[Depends(same_origin)])
def login(data: Login, request: Request, response: Response):
    account = authenticate(USERS, data.username, data.password)
    if not account:
        problem(401, "Неверный логин или пароль")
    response.set_cookie(COOKIE, SIGNER.dumps(data.username), max_age=SESSION_AGE, httponly=True,
                        secure=request.url.scheme == "https", samesite="strict")
    return {"login": data.username, "role": account["role"]}


@app.post("/api/logout", dependencies=[Depends(same_origin)])
def logout(response: Response):
    response.delete_cookie(COOKIE)
    return {"ok": True}


@app.get("/api/me")
def me(user=Depends(current_user)):
    return user


@app.get("/api/health")
def health():
    STORE.read()
    return {"status": "ok"}


@app.get("/api/customers")
def customers(q: str = "", user=Depends(allow("manager"))):
    return [c for c in STORE.read()["customers"] if q.casefold() in " ".join(
        (c["name"], c["phone"], c["email"])).casefold()]


@app.post("/api/customers", dependencies=[Depends(same_origin)])
def add_customer(data: Customer, user=Depends(allow("manager"))):
    return change(user, "customer.create", lambda state: append(state, "customers", **data.model_dump()))


@app.get("/api/products")
def products(q: str = "", user=Depends(allow("manager", "warehouse", "buyer", "accountant", "director", "assistant"))):
    return [p for p in STORE.read()["products"] if q.casefold() in p["name"].casefold()]


@app.get("/api/suppliers")
def suppliers(user=Depends(allow("buyer", "warehouse"))):
    return STORE.read()["suppliers"]


@app.post("/api/suppliers", dependencies=[Depends(same_origin)])
def add_supplier(data: Supplier, user=Depends(allow("buyer"))):
    return change(user, "supplier.create", lambda state: append(state, "suppliers", **data.model_dump()))


def new_product(state, data):
    find(state["suppliers"], data.supplier_id)
    return append(state, "products", **data.model_dump(), stock=0, reserved=0)


@app.post("/api/products", dependencies=[Depends(same_origin)])
def add_product(data: Product, user=Depends(allow("buyer"))):
    return change(user, "product.create", lambda state: new_product(state, data))


@app.get("/api/supplies")
def supplies(user=Depends(allow("buyer", "warehouse"))):
    return STORE.read()["supplies"]


@app.post("/api/supplies", dependencies=[Depends(same_origin)])
def add_supply(data: NewSupply, user=Depends(allow("buyer"))):
    def receive_plan(state):
        product = find(state["products"], data.product_id)
        find(state["suppliers"], data.supplier_id)
        if product["supplier_id"] != data.supplier_id:
            problem(409, "Выберите поставщика этого товара")
        return append(state, "supplies", **data.model_dump(), status="expected", at=now())
    return change(user, "supply.create", receive_plan)


@app.post("/api/supplies/{key}/receive", dependencies=[Depends(same_origin)])
def receive_supply(key: str, user=Depends(allow("warehouse"))):
    def receive(state):
        delivery = find(state["supplies"], key)
        if delivery["status"] != "expected":
            problem(409, "Поставка уже принята")
        find(state["products"], delivery["product_id"])["stock"] += delivery["quantity"]
        delivery.update(status="received", received_at=now())
        return delivery
    return change(user, "supply.receive", receive)


@app.get("/api/orders")
def orders(user=Depends(allow("manager", "warehouse", "accountant", "director"))):
    state = STORE.read()
    names = {customer["id"]: customer["name"] for customer in state["customers"]}
    result = []
    for order in reversed(state["orders"]):
        view = {**order, "customer": names[order["customer_id"]]}
        if user["role"] == "warehouse":
            view.pop("total")
            view["items"] = [{k: v for k, v in item.items() if k != "price"} for item in order["items"]]
        result.append(view)
    return result


@app.post("/api/orders", dependencies=[Depends(same_origin)])
def add_order(data: NewOrder, user=Depends(allow("manager"))):
    def reserve(state):
        find(state["customers"], data.customer_id)
        quantities = {}
        for line in data.items:
            quantities[line.product_id] = quantities.get(line.product_id, 0) + line.quantity
        items = []
        for key, quantity in quantities.items():
            product = find(state["products"], key)
            if product["stock"] - product["reserved"] < quantity:
                problem(409, f"Недостаточно товара «{product['name']}». Выбери замену в каталоге")
            product["reserved"] += quantity
            items.append({"product_id": key, "name": product["name"], "quantity": quantity, "price": product["price"]})
        total = sum(item["price"] * item["quantity"] for item in items)
        return append(state, "orders", customer_id=data.customer_id, employee=user["login"], status="reserved",
                      items=items, total=total, at=now())
    return change(user, "order.reserve", reserve)


TRANSITIONS = {
    "pay": ("accountant", "reserved", "paid"),
    "issue": ("warehouse", "paid", "issued"),
    "cancel": ("manager", "reserved", "cancelled"),
}


@app.post("/api/orders/{key}/{action}", dependencies=[Depends(same_origin)])
def update_order(key: str, action: Literal["pay", "issue", "cancel"], user=Depends(current_user)):
    role, expected, target = TRANSITIONS[action]
    if user["role"] != role:
        problem(403, "У этой роли нет доступа")

    def update(state):
        order = find(state["orders"], key)
        if order["status"] != expected:
            problem(409, "Действие недоступно для текущего статуса")
        if action == "pay":
            append(state, "payments", order_id=key, amount=order["total"], status="confirmed", at=now())
        else:
            for item in order["items"]:
                product = find(state["products"], item["product_id"])
                product["reserved"] -= item["quantity"]
                if action == "issue":
                    product["stock"] -= item["quantity"]
        order["status"] = target
        return {"id": key, "status": target}
    return change(user, f"order.{action}", update)


@app.get("/api/payments")
def payments(user=Depends(allow("accountant", "director"))):
    return STORE.read()["payments"]


@app.get("/api/salaries")
def salaries(user=Depends(allow("accountant"))):
    return {"items": [], "message": "В учебной системе зарплаты не внесены"}


@app.get("/api/reports")
def reports(user=Depends(allow("director"))):
    state = STORE.read()
    return {
        "revenue": sum(payment["amount"] for payment in state["payments"]),
        "orders": len(state["orders"]),
        "issued": sum(order["status"] == "issued" for order in state["orders"]),
        "low_stock": [p for p in state["products"] if p["stock"] - p["reserved"] <= 3],
    }


@app.get("/api/documents")
def documents(user=Depends(allow("accountant"))):
    return [{k: v for k, v in doc.items() if k != "content"} for doc in STORE.read()["documents"]]


@app.post("/api/documents", dependencies=[Depends(same_origin)])
def add_document(data: NewDocument, user=Depends(allow("accountant"))):
    try:
        contents = base64.b64decode(data.content, validate=True)
    except (ValueError, binascii.Error):
        problem(422, "Файл не удалось прочитать")
    if not contents or len(contents) > 1024 * 1024:
        problem(422, "Размер файла должен быть от 1 байта до 1 МБ")
    name = data.name.replace("\\", "/").rsplit("/", 1)[-1]
    if not name or any(ord(char) < 32 or ord(char) == 127 for char in name):
        problem(422, "Некорректное имя файла")

    def save(state):
        find(state["orders"], data.order_id)
        version = 1 + max((d["version"] for d in state["documents"]
                           if d["order_id"] == data.order_id and d["name"] == name), default=0)
        doc = append(state, "documents", order_id=data.order_id, name=name, content=data.content,
                     version=version, author=user["login"], at=now())
        return {k: v for k, v in doc.items() if k != "content"}
    return change(user, "document.upload", save)


@app.get("/api/documents/{key}")
def download(key: str, user=Depends(allow("accountant"))):
    from urllib.parse import quote

    doc = find(STORE.read()["documents"], key)
    return Response(base64.b64decode(doc["content"]), media_type="application/octet-stream", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(doc['name'], safe='')}",
        "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store",
    })


@app.post("/api/imports", dependencies=[Depends(same_origin)])
def import_catalog(data: ImportProducts, user=Depends(allow("buyer"))):
    def run(state):
        if data.key in state["import_jobs"]:
            return state["import_jobs"][data.key]
        for product in data.products:
            new_product(state, product)
        result = {"id": data.key, "status": "completed", "count": len(data.products), "at": now()}
        state["import_jobs"][data.key] = result
        return result
    return change(user, "catalog.import", run)


@app.get("/api/audit")
def audit(user=Depends(allow("admin"))):
    return list(reversed(STORE.read()["audit"][-100:]))


@app.get("/api/system")
def system(user=Depends(allow("admin"))):
    disk = shutil.disk_usage(STORE.path.parent)
    return {"storage": "JSON", "health": "ok", "disk_percent": round(100 * disk.used / disk.total, 1),
            "records": sum(len(values) for values in STORE.read().values()), "at": now()}


app.mount("/", StaticFiles(directory=ROOT / "static", html=True), name="site")
