from datetime import date

import pytest
from fastapi.testclient import TestClient

from order_intake.api import app, get_parser
from order_intake.parser import ParseError
from order_intake.schemas import ParsedOrder

EMPTY = ParsedOrder(
    customer_name=None, delivery_date=None, notes=None, lines=[], unmatched=[], total_cents=0
)


class StubParser:
    def __init__(self, result):
        self.result = result

    def parse(self, message: str, today: date) -> ParsedOrder:
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.fixture
def client_with():
    def make(result):
        app.dependency_overrides[get_parser] = lambda: StubParser(result)
        return TestClient(app)

    yield make
    app.dependency_overrides.clear()


def test_health():
    assert TestClient(app).get("/health").json() == {"status": "ok"}


def test_parse_ok(client_with):
    res = client_with(EMPTY).post("/orders/parse", json={"message": "olá"})
    assert res.status_code == 200
    assert res.json()["total_cents"] == 0


def test_parse_error_is_422(client_with):
    res = client_with(ParseError("nope")).post("/orders/parse", json={"message": "olá"})
    assert res.status_code == 422


def test_empty_message_rejected(client_with):
    assert client_with(EMPTY).post("/orders/parse", json={"message": ""}).status_code == 422
