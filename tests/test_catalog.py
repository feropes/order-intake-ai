from order_intake.catalog import build_order, load_catalog
from order_intake.schemas import ExtractedItem, ExtractedOrder

CATALOG = load_catalog()


def extracted(*items: ExtractedItem) -> ExtractedOrder:
    return ExtractedOrder(
        customer_name="Ana",
        items=list(items),
        delivery_date=None,
        notes=None,
        needs_clarification=None,
    )


def test_prices_come_from_catalog():
    order = build_order(
        extracted(ExtractedItem(product_id="brigadeiro", raw_text="2 dúzias", quantity=24)), CATALOG
    )
    assert order.lines[0].line_total_cents == 24 * 90
    assert order.total_cents == 2160
    assert order.unmatched == []


def test_unknown_id_and_bad_quantity_are_unmatched():
    order = build_order(
        extracted(
            ExtractedItem(product_id="pizza", raw_text="uma pizza", quantity=1),
            ExtractedItem(product_id=None, raw_text="croissants", quantity=6),
            ExtractedItem(product_id="trufa", raw_text="trufas", quantity=0),
        ),
        CATALOG,
    )
    assert order.lines == []
    assert order.unmatched == ["uma pizza", "croissants", "trufas"]
    assert order.total_cents == 0


def test_repeated_products_are_merged():
    order = build_order(
        extracted(
            ExtractedItem(product_id="brigadeiro", raw_text="10 brigadeiros", quantity=10),
            ExtractedItem(product_id="beijinho", raw_text="10 beijinhos", quantity=10),
            ExtractedItem(product_id="brigadeiro", raw_text="mais 10", quantity=10),
        ),
        CATALOG,
    )
    assert [(line.product_id, line.quantity) for line in order.lines] == [
        ("brigadeiro", 20),
        ("beijinho", 10),
    ]
