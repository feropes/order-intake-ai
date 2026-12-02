"""Print a markdown comparison table from the latest result of each model/effort/prompt.

uv run python evals/report.py
"""

import json
from pathlib import Path

RESULTS = Path(__file__).parent / "results"


def main() -> None:
    latest: dict[tuple, dict] = {}
    for path in sorted(RESULTS.glob("*.json")):  # timestamped names sort chronologically
        s = json.loads(path.read_text())["summary"]
        latest[(s["model"], s["effort"], s.get("prompt", "v1"))] = s

    print("| Model | Effort | Prompt | Pass rate | Lines | Date | Clarify | $/order | p50 |")
    print("|---|---|---|---|---|---|---|---|---|")
    for (model, effort, prompt), s in sorted(latest.items(), key=lambda kv: -kv[1]["pass_rate"]):
        pct = {k: f"{v:.0%}" for k, v in s["per_check"].items()}
        cells = [
            model,
            effort,
            prompt,
            f"**{s['pass_rate']:.0%}**",
            *(pct.get(k, "-") for k in ("lines", "delivery_date", "clarify")),
            f"${s['cost_per_order_usd']:.4f}",
            f"{s['p50_latency_s']}s",
        ]
        print("| " + " | ".join(cells) + " |")


if __name__ == "__main__":
    main()
