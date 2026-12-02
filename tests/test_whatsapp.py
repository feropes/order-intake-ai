from order_intake.schemas import ParsedOrder
from order_intake.whatsapp import format_reply, twiml

EMPTY = ParsedOrder(
    customer_name=None, delivery_date=None, notes=None, lines=[], unmatched=[], total_cents=0
)


def test_clarification_wins():
    order = EMPTY.model_copy(update={"needs_clarification": "Quantos brigadeiros?"})
    assert format_reply(order) == "Quantos brigadeiros?"


def test_no_products():
    assert "Não encontrámos" in format_reply(EMPTY)


def test_twiml_escapes_text():
    assert "&lt;b&gt;" in twiml("<b>")
