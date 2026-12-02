import json
import sys
from datetime import date
from pathlib import Path

from order_intake.catalog import load_catalog
from order_intake.schemas import OrderLine, ParsedOrder

sys.path.insert(0, str(Path(__file__).parents[1] / "evals"))
from run_evals import score  # noqa: E402

CASES = Path(__file__).parents[1] / "evals" / "cases.jsonl"


def test_cases_reference_real_products():
    catalog = load_catalog()
    for line in CASES.read_text().splitlines():
        case = json.loads(line)
        assert set(case["expected"].get("lines", {})) <= catalog.keys(), case["id"]


def test_score():
    order = ParsedOrder(
        customer_name="Ana",
        delivery_date=date(2026, 12, 5),
        notes=None,
        unmatched=[],
        lines=[
            OrderLine(
                product_id="brigadeiro",
                name="B",
                quantity=24,
                unit_price_cents=90,
                line_total_cents=2160,
            )
        ],
        total_cents=2160,
    )
    expected = {
        "lines": {"brigadeiro": 24},
        "unmatched": 0,
        "delivery_date": "2026-12-06",
        "clarify": False,
    }
    assert score(order, expected) == {
        "lines": True,
        "unmatched": True,
        "delivery_date": False,
        "clarify": True,
    }


def test_case_set_is_large_and_unique():
    ids = [json.loads(line)["id"] for line in CASES.read_text().splitlines()]
    assert len(ids) >= 50
    assert len(ids) == len(set(ids))
