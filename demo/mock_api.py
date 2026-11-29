import json

from fastapi import FastAPI
from pydantic import BaseModel, ConfigDict

app = FastAPI(title="Synthetic internal APIs", version="1.0")


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Permission(Record):
    actor: str
    permission: str


class Decision(Record):
    allowed: bool


class Product(Record):
    sku: str


class Price(Record):
    price: float


class Audit(Record):
    order_id: str
    previous: str
    status: str
    actor: str


class Receipt(Record):
    recorded: bool


@app.post("/authorization", response_model=Decision)
def authorize(request: Permission):
    return Decision(allowed=request.actor == "manager" and request.permission == "orders.approve.high")


@app.post("/pricing", response_model=Price, include_in_schema=False)
def pricing(request: Product):
    return Price(price=12.5)


@app.post("/audit", response_model=Receipt)
def audit(request: Audit):
    print(json.dumps({"event": "order_status_changed", **request.model_dump()}), flush=True)
    return Receipt(recorded=True)
