from datetime import date
from types import SimpleNamespace

import pytest

from order_intake.catalog import load_catalog
from order_intake.parser import OrderParser, ParseError, estimate_cost, render_system
from order_intake.schemas import ExtractedItem, ExtractedOrder

CATALOG = load_catalog()
USAGE = SimpleNamespace(
    input_tokens=1000, output_tokens=200, cache_read_input_tokens=0, cache_creation_input_tokens=0
)


class FakeMessages:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


def fake_client(response):
    return SimpleNamespace(beta=SimpleNamespace(messages=FakeMessages(response)))


def response(parsed, stop_reason="end_turn"):
    return SimpleNamespace(
        parsed_output=parsed, stop_reason=stop_reason, usage=USAGE, model="claude-opus-5-5"
    )


def test_parse_builds_priced_order_and_puts_date_in_user_turn():
    parsed = ExtractedOrder(
        customer_name="Rita",
        items=[ExtractedItem(product_id="pastel-de-nata", raw_text="6 natas", quantity=6)],
        delivery_date=date(2026, 12, 5),
        notes=None,
    )
    client = fake_client(response(parsed))
    order = OrderParser(CATALOG, client).parse("6 natas para sábado", today=date(2026, 12, 2))

    assert order.total_cents == 720
    assert order.usage.cost_usd == pytest.approx(0.008)
    call = client.beta.messages.calls[0]
    assert "2026-12-02" in call["messages"][0]["content"]
    assert "2026-12-02" not in call["system"]


@pytest.mark.parametrize("stop_reason", ["refusal", "max_tokens"])
def test_unusable_responses_raise(stop_reason):
    client = fake_client(response(None, stop_reason))
    with pytest.raises(ParseError):
        OrderParser(CATALOG, client).parse("hi", today=date(2026, 12, 2))


def test_system_prompt_is_deterministic():
    assert render_system(CATALOG) == render_system(dict(reversed(CATALOG.items())))


def test_unknown_model_has_no_cost():
    assert estimate_cost("some-other-model", USAGE) is None
