from datetime import date
from types import SimpleNamespace

import pytest

from order_intake.catalog import load_catalog
from order_intake.parser import OrderParser, ParseError, estimate_cost, render_system
from order_intake.schemas import ExtractedItem, ExtractedOrder, ImageInput

CATALOG = load_catalog()
TODAY = date(2026, 12, 2)
USAGE = SimpleNamespace(
    input_tokens=1000, output_tokens=200, cache_read_input_tokens=0, cache_creation_input_tokens=0
)
NATAS = ExtractedOrder(
    customer_name="Rita",
    items=[ExtractedItem(product_id="pastel-de-nata", raw_text="6 natas", quantity=6)],
    delivery_date=date(2026, 12, 5),
    notes=None,
    needs_clarification=None,
)


def response(parsed, stop_reason="end_turn", text=""):
    return SimpleNamespace(
        parsed_output=parsed,
        stop_reason=stop_reason,
        usage=USAGE,
        model="claude-opus-5-5",
        content=[SimpleNamespace(type="text", text=text)],
    )


class FakeStream:
    def __init__(self, chunks, final):
        self.text_stream, self.final = iter(chunks), final

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self.final


class FakeMessages:
    def __init__(self, resp):
        self.resp, self.calls = resp, []

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        return self.resp

    def stream(self, **kwargs):
        self.calls.append(kwargs)
        return FakeStream(['{"items"', ": []}"], self.resp)


def parser_with(resp, **kwargs):
    client = SimpleNamespace(beta=SimpleNamespace(messages=FakeMessages(resp)))
    return OrderParser(CATALOG, client, **kwargs), client.beta.messages


def test_parse_builds_priced_order_and_puts_date_in_user_turn():
    parser, fake = parser_with(response(NATAS))
    order = parser.parse("6 natas para sábado", today=TODAY)

    assert order.total_cents == 720
    assert order.usage.cost_usd == pytest.approx(0.008)
    assert order.usage.prompt_version == "v2"
    call = fake.calls[0]
    assert "2026-12-02" in call["messages"][0]["content"][-1]["text"]
    assert "2026-12-02" not in call["system"]
    assert call["fallbacks"] == "default"


def test_haiku_gets_no_fallback():
    parser, fake = parser_with(response(NATAS), model="claude-haiku-5-5")
    parser.parse("x", today=TODAY)
    assert "fallbacks" not in fake.calls[0]


def test_image_block_comes_before_text():
    parser, fake = parser_with(response(NATAS))
    parser.parse(None, today=TODAY, image=ImageInput(media_type="image/png", data="aGk="))
    content = fake.calls[0]["messages"][0]["content"]
    assert [b["type"] for b in content] == ["image", "text"]


def test_clarification_is_passed_through():
    parsed = NATAS.model_copy(update={"items": [], "needs_clarification": "Para que dia?"})
    parser, _ = parser_with(response(parsed))
    assert parser.parse("uns brigadeiros", today=TODAY).needs_clarification == "Para que dia?"


@pytest.mark.parametrize("stop_reason", ["refusal", "max_tokens"])
def test_unusable_responses_raise(stop_reason):
    parser, _ = parser_with(response(None, stop_reason))
    with pytest.raises(ParseError):
        parser.parse("hi", today=TODAY)


def test_stream_yields_text_then_order():
    parser, _ = parser_with(response(NATAS))
    *chunks, order = list(parser.stream("6 natas", today=TODAY))
    assert "".join(chunks) == '{"items": []}'
    assert order.total_cents == 720


def test_batch_request_and_result():
    parser, _ = parser_with(None)
    req = parser.batch_request("msg-0", "6 natas", TODAY)
    assert req["custom_id"] == "msg-0"
    assert req["params"]["output_config"]["format"]["type"] == "json_schema"
    assert "fallbacks" not in req["params"]

    order = parser.order_from_message(response(None, text=NATAS.model_dump_json()))
    assert order.total_cents == 720
    assert order.usage.cost_usd == pytest.approx(0.004)  # batch discount


def test_system_prompt_is_deterministic_and_versioned():
    assert render_system(CATALOG) == render_system(dict(reversed(CATALOG.items())))
    assert render_system(CATALOG, "v1") != render_system(CATALOG, "v2")


def test_unknown_model_has_no_cost():
    assert estimate_cost("some-other-model", USAGE) is None
