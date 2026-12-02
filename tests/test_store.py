from order_intake.schemas import ParsedOrder, Usage
from order_intake.store import Store


def order(cost: float, latency: int, clarify: str | None = None) -> ParsedOrder:
    return ParsedOrder(
        customer_name=None,
        delivery_date=None,
        notes=None,
        needs_clarification=clarify,
        lines=[],
        unmatched=[],
        total_cents=0,
        usage=Usage(
            model="m",
            prompt_version="v2",
            latency_ms=latency,
            input_tokens=1,
            output_tokens=1,
            cache_read_input_tokens=0,
            cache_creation_input_tokens=0,
            cost_usd=cost,
        ),
    )


def test_save_list_and_stats():
    store = Store(":memory:")
    first = order(0.01, 100)
    assert store.save(first, "api", "olá") == first.id == 1
    store.save(order(0.03, 300, clarify="Para que dia?"), "whatsapp", "uns bolos")

    listed = store.list_orders()
    assert [o["id"] for o in listed] == [2, 1]
    assert listed[0]["order"]["needs_clarification"] == "Para que dia?"

    stats = store.stats()
    assert stats["orders"] == 2
    assert stats["total_cost_usd"] == 0.04
    assert stats["clarification_rate"] == 0.5
    assert stats["p50_latency_ms"] == 200
    assert stats["by_model_and_prompt"] == {"m / v2": 2}


def test_empty_stats():
    assert Store(":memory:").stats()["orders"] == 0
