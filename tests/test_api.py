import base64
import hashlib
import hmac
from datetime import date
from urllib.parse import urlencode

import pytest
from fastapi.testclient import TestClient

from order_intake.api import app, get_parser, get_store
from order_intake.parser import ParseError
from order_intake.schemas import OrderLine, ParsedOrder
from order_intake.store import Store

ORDER = ParsedOrder(
    customer_name="Ana",
    delivery_date=date(2026, 12, 5),
    notes=None,
    unmatched=[],
    lines=[
        OrderLine(
            product_id="brigadeiro",
            name="Brigadeiro tradicional",
            quantity=24,
            unit_price_cents=90,
            line_total_cents=2160,
        )
    ],
    total_cents=2160,
)


class StubParser:
    def __init__(self, result):
        self.result = result

    def parse(self, message, today, image=None):
        if isinstance(self.result, Exception):
            raise self.result
        return self.result.model_copy()

    def stream(self, message, today, image=None):
        yield '{"items": '
        yield from [self.parse(message, today)]

    def submit_batch(self, messages, today):
        return "msgbatch_abc"

    def batch_results(self, batch_id):
        return "ended", [{"index": 0, "order": {"total_cents": 1}}]


@pytest.fixture
def client_with():
    store = Store(":memory:")

    def make(result=ORDER):
        app.dependency_overrides[get_parser] = lambda: StubParser(result)
        app.dependency_overrides[get_store] = lambda: store
        return TestClient(app)

    yield make
    app.dependency_overrides.clear()


def test_health_and_demo_page(client_with):
    client = client_with()
    assert client.get("/health").json() == {"status": "ok"}
    assert "<html" in client.get("/").text


def test_parse_saves_to_inbox_and_stats(client_with):
    client = client_with()
    res = client.post("/orders/parse", json={"message": "2 dúzias de brigadeiros"})
    assert res.status_code == 200
    assert res.json()["id"] == 1
    assert client.get("/orders").json()[0]["message"] == "2 dúzias de brigadeiros"
    assert client.get("/stats").json()["orders"] == 1


def test_parse_error_is_422(client_with):
    res = client_with(ParseError("nope")).post("/orders/parse", json={"message": "olá"})
    assert res.status_code == 422


@pytest.mark.parametrize(
    "body",
    [{}, {"message": ""}, {"image": {"media_type": "image/bmp", "data": "x"}}],
)
def test_invalid_requests_rejected(client_with, body):
    assert client_with().post("/orders/parse", json=body).status_code == 422


def test_image_only_request_accepted(client_with):
    body = {"image": {"media_type": "image/png", "data": "aGk="}}
    assert client_with().post("/orders/parse", json=body).status_code == 200


def test_stream_emits_delta_then_order(client_with):
    text = client_with().post("/orders/parse/stream", json={"message": "x"}).text
    assert text.index("event: delta") < text.index("event: order")


def test_stream_reports_errors_as_events(client_with):
    text = client_with(ParseError("nope")).post("/orders/parse/stream", json={"message": "x"}).text
    assert "event: error" in text


def test_batch_endpoints(client_with):
    client = client_with()
    assert client.post("/orders/batch", json={"messages": ["a", "b"]}).json() == {
        "batch_id": "msgbatch_abc"
    }
    assert client.get("/orders/batch/msgbatch_abc").json()["status"] == "ended"
    assert client.get("/orders/batch/..%2Fetc").status_code in (404, 422)


# --- WhatsApp webhook ---

URL = "http://testserver/webhooks/twilio"


def signed(token, params):
    payload = URL + "".join(k + params[k] for k in sorted(params))
    return base64.b64encode(
        hmac.new(token.encode(), payload.encode(), hashlib.sha1).digest()
    ).decode()


def post_twilio(client, params, signature):
    return client.post(
        "/webhooks/twilio",
        content=urlencode(params),
        headers={
            "content-type": "application/x-www-form-urlencoded",
            "X-Twilio-Signature": signature,
        },
    )


def test_twilio_requires_configuration(client_with, monkeypatch):
    monkeypatch.delenv("TWILIO_AUTH_TOKEN", raising=False)
    assert post_twilio(client_with(), {"Body": "x"}, "sig").status_code == 503


def test_twilio_rejects_bad_signature(client_with, monkeypatch):
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "secret")
    params = {"Body": "2 dúzias", "From": "whatsapp:+351900000000"}
    assert post_twilio(client_with(), params, signed("wrong", params)).status_code == 403


def test_twilio_replies_with_order_summary(client_with, monkeypatch):
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "secret")
    monkeypatch.delenv("PUBLIC_URL", raising=False)
    client = client_with()
    params = {"Body": "2 dúzias de brigadeiros para sábado", "From": "whatsapp:+351900000000"}
    res = post_twilio(client, params, signed("secret", params))
    assert res.status_code == 200
    assert "24x Brigadeiro tradicional" in res.text
    assert "21,60 €" in res.text
    assert client.get("/orders").json()[0]["source"] == "whatsapp"
