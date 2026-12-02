"""Run the eval set against the real model and report accuracy, cost and latency.

Usage: uv run python evals/run_evals.py
Costs real money (roughly a cent per case on the default model).
"""

import json
import statistics
import time
from datetime import date, datetime
from pathlib import Path

from order_intake.catalog import load_catalog
from order_intake.parser import MODEL, OrderParser, ParseError
from order_intake.schemas import ParsedOrder

HERE = Path(__file__).parent
CHECKS = ("lines", "unmatched", "delivery_date", "customer_name")


def score(order: ParsedOrder, expected: dict) -> dict[str, bool]:
    actual = {
        "lines": {line.product_id: line.quantity for line in order.lines},
        "unmatched": len(order.unmatched),
        "delivery_date": order.delivery_date.isoformat() if order.delivery_date else None,
        "customer_name": order.customer_name,
    }
    # customer_name is only checked when the case states one.
    return {k: actual[k] == expected[k] for k in CHECKS if k in expected}


def main() -> None:
    parser = OrderParser(load_catalog())
    cases = [json.loads(line) for line in (HERE / "cases.jsonl").read_text().splitlines() if line]
    results = []

    for case in cases:
        start = time.perf_counter()
        try:
            order = parser.parse(case["message"], today=date.fromisoformat(case["today"]))
            checks, cost, error = score(order, case["expected"]), order.usage.cost_usd, None
        except ParseError as e:
            checks, cost, error = {k: False for k in CHECKS if k in case["expected"]}, 0.0, str(e)
        latency = time.perf_counter() - start
        passed = all(checks.values())
        results.append(
            {
                "id": case["id"],
                "passed": passed,
                "checks": checks,
                "cost_usd": cost,
                "latency_s": round(latency, 2),
                "error": error,
            }
        )
        failed = [k for k, ok in checks.items() if not ok]
        print(f"{'PASS' if passed else 'FAIL'}  {case['id']:<24} {latency:5.2f}s  {failed or ''}")

    n = len(results)
    summary = {
        "model": MODEL,
        "cases": n,
        "pass_rate": round(sum(r["passed"] for r in results) / n, 3),
        "per_check": {
            k: round(statistics.mean(r["checks"][k] for r in results if k in r["checks"]), 3)
            for k in CHECKS
        },
        "total_cost_usd": round(sum(r["cost_usd"] or 0 for r in results), 4),
        "p50_latency_s": round(statistics.median(r["latency_s"] for r in results), 2),
    }
    print(json.dumps(summary, indent=2))

    out = HERE / "results" / f"{datetime.now():%Y%m%d-%H%M%S}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"summary": summary, "results": results}, indent=2))
    print(f"saved {out}")


if __name__ == "__main__":
    main()
