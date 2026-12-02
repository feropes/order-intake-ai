import json
import os
from pathlib import Path

from order_intake.schemas import ExtractedOrder, OrderLine, ParsedOrder, Product

DEFAULT_CATALOG = Path(
    os.getenv("CATALOG_PATH", Path(__file__).resolve().parents[2] / "data" / "catalog.json")
)


def load_catalog(path: Path = DEFAULT_CATALOG) -> dict[str, Product]:
    products = [Product(**p) for p in json.loads(path.read_text())]
    return {p.id: p for p in products}


def build_order(extracted: ExtractedOrder, catalog: dict[str, Product]) -> ParsedOrder:
    """Validate the model's output against the catalog and price it.

    The LLM is not trusted with ids or prices: unknown ids become `unmatched`,
    and prices always come from the catalog.
    """
    quantities: dict[str, int] = {}  # insertion-ordered; repeated products are merged
    unmatched: list[str] = []
    for item in extracted.items:
        product = catalog.get(item.product_id or "")
        if product is None or item.quantity < 1:
            unmatched.append(item.raw_text)
            continue
        quantities[product.id] = quantities.get(product.id, 0) + item.quantity
    lines = [
        OrderLine(
            product_id=pid,
            name=catalog[pid].name,
            quantity=qty,
            unit_price_cents=catalog[pid].unit_price_cents,
            line_total_cents=catalog[pid].unit_price_cents * qty,
        )
        for pid, qty in quantities.items()
    ]
    return ParsedOrder(
        customer_name=extracted.customer_name,
        delivery_date=extracted.delivery_date,
        notes=extracted.notes,
        needs_clarification=extracted.needs_clarification,
        lines=lines,
        unmatched=unmatched,
        total_cents=sum(line.line_total_cents for line in lines),
    )
