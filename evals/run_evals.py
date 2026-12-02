"""Run the eval set against the real model and report accuracy, cost and latency.

    uv run python evals/run_evals.py                                   # defaults from env
    uv run python evals/run_evals.py --model claude-haiku-5-5 --effort low
    uv run python evals/run_evals.py --min-pass-rate 0.9               # CI gate: exit 1 below it

Costs real money: about a cent per case on Opus, much less on Haiku.
"""

import argparse
import json
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

from order_intake.catalog import load_catalog
from order_intake.parser import EFFORT, MODEL, PROMPT_VERSION, OrderParser, ParseError
from order_intake.schemas import ParsedOrder

HERE = Path(__file__).parent
CHECKS = ("lines", "unmatched", "delivery_date", "customer_name", "clarify")


def score(order: ParsedOrder, expected: dict) -> dict[str, bool]:
    actual = {
        "lines": {line.product_id: line.quantity for line in order.lines},
        "unmatched": len(order.unmatched),
        "delivery_date": order.delivery_date.isoformat() if order.delivery_date else None,
        "customer_name": order.customer_name,
        "clarify": order.needs_clarification is not None,
    }
    # Only the keys a case states are checked.
    return {k: actual[k] == expected[k] for k in CHECKS if k in expected}


def run_case(parser: OrderParser, case: dict) -> dict:
    start = time.perf_counter()
    try:
        order = parser.parse(case["message"], today=date.fromisoformat(case["today"]))
        checks, cost, error = score(order, case["expected"]), order.usage.cost_usd, None
    except ParseError as e:
        checks, cost, error = {k: False for k in case["expected"]}, 0.0, str(e)
    return {
        "id": case["id"],
        "passed": all(checks.values()),
        "checks": checks,
        "cost_usd": cost,
        "latency_s": round(time.perf_counter() - start, 2),
        "error": error,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=MODEL)
    ap.add_argument("--effort", default=EFFORT)
    ap.add_argument("--prompt", default=PROMPT_VERSION)
    ap.add_argument("--limit", type=int, help="Only run the first N cases.")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--min-pass-rate", type=float, help="Exit 1 if the pass rate is below this.")
    args = ap.parse_args()

    parser = OrderParser(
        load_catalog(), model=args.model, effort=args.effort, prompt_version=args.prompt
    )
    cases = [json.loads(line) for line in (HERE / "cases.jsonl").read_text().splitlines() if line]
    cases = cases[: args.limit]

    with ThreadPoolExecutor(args.workers) as pool:
        results = list(pool.map(lambda c: run_case(parser, c), cases))
    for r in results:
        failed = [k for k, ok in r["checks"].items() if not ok]
        print(
            f"{'PASS' if r['passed'] else 'FAIL'}  {r['id']:<30} {r['latency_s']:5.2f}s  "
            f"{failed or ''} {r['error'] or ''}"
        )

    n = len(results)
    summary = {
        "model": args.model,
        "effort": args.effort,
        "prompt": args.prompt,
        "cases": n,
        "pass_rate": round(sum(r["passed"] for r in results) / n, 3),
        "per_check": {
            k: round(statistics.mean(vals), 3)
            for k in CHECKS
            if (vals := [r["checks"][k] for r in results if k in r["checks"]])
        },
        "total_cost_usd": round(sum(r["cost_usd"] or 0 for r in results), 4),
        "cost_per_order_usd": round(sum(r["cost_usd"] or 0 for r in results) / n, 5),
        "p50_latency_s": round(statistics.median(r["latency_s"] for r in results), 2),
    }
    print(json.dumps(summary, indent=2))

    out = HERE / "results" / f"{datetime.now():%Y%m%d-%H%M%S}-{args.model}-{args.effort}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"summary": summary, "results": results}, indent=2))
    print(f"saved {out}")

    if args.min_pass_rate is not None and summary["pass_rate"] < args.min_pass_rate:
        sys.exit(f"pass rate {summary['pass_rate']} is below {args.min_pass_rate}")


if __name__ == "__main__":
    main()
