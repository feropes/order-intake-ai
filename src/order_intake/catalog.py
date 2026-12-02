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
    lines: list[OrderLine] = []
    unmatched: list[str] = []
    for item in extracted.items:
        product = catalog.get(item.product_id or "")
        if product is None or item.quantity < 1:
            unmatched.append(item.raw_text)
            continue
        lines.append(
            OrderLine(
                product_id=product.id,
                name=product.name,
                quantity=item.quantity,
                unit_price_cents=product.unit_price_cents,
                line_total_cents=product.unit_price_cents * item.quantity,
            )
        )
    return ParsedOrder(
        customer_name=extracted.customer_name,
        delivery_date=extracted.delivery_date,
        notes=extracted.notes,
        needs_clarification=extracted.needs_clarification,
        lines=lines,
        unmatched=unmatched,
        total_cents=sum(line.line_total_cents for line in lines),
    )
