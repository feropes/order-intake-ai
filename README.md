# Order Intake AI

Turns free-text customer messages (WhatsApp, email, in Portuguese or English) into **validated, priced orders** for a small bakery.

```
"Olá! Queria 2 dúzias de brigadeiros para sábado. Obrigada, Ana"
```
```json
{
  "customer_name": "Ana",
  "delivery_date": "2026-12-05",
  "lines": [{"product_id": "brigadeiro", "name": "Brigadeiro tradicional", "quantity": 24,
             "unit_price_cents": 90, "line_total_cents": 2160}],
  "unmatched": [],
  "total_cents": 2160,
  "usage": {"input_tokens": "…", "output_tokens": "…", "cost_usd": "…"}
}
```

## Why it's built this way

| Decision | Reason |
|---|---|
| **Structured outputs** (Pydantic schema → `messages.parse`) | The model has to return JSON that matches the schema, so there's no brittle text parsing. |
| **The LLM is never trusted with ids or prices** | Every product id is checked against the catalog, and prices always come from the catalog. Unknown items go to `unmatched` instead of being guessed. |
| **Today's date in the user turn, catalog in the system prompt** | The system prompt stays byte-identical across requests, which prompt caching needs. Relative dates ("sábado", "amanhã") still resolve correctly. |
| **Low effort** | Extraction doesn't need deep reasoning. Lower effort means faster and cheaper calls. |
| **Server-side refusal fallback** | If a safety classifier declines, the API retries on a fallback model in the same call. |
| **Cost on every response** | Token usage and an estimated USD cost come back with each request and are logged. |
| **Evals, not vibes** | `evals/` holds labelled real-world-style messages (typos, dozens, year rollover, items not on the menu) plus a scorer. |

## Architecture

```
POST /orders/parse
      │
      ▼
 api.py ──► parser.py ──► Claude (structured output: ExtractedOrder)
                │
                ▼
          catalog.py  build_order(): validate ids, price lines, collect unmatched
                │
                ▼
          ParsedOrder + usage/cost
```

```
src/order_intake/
  api.py        FastAPI app, error mapping (422 / 502 / 503)
  parser.py     prompt, Claude call, cost estimation
  catalog.py    catalog loading + deterministic validation/pricing
  schemas.py    Pydantic models (LLM output vs API output)
data/catalog.json
evals/          cases.jsonl + run_evals.py
tests/          offline tests (no API key needed)
```

## Run it

Requires [uv](https://docs.astral.sh/uv/) and an Anthropic API key.

```bash
uv sync
cp .env.example .env            # add your key, then: export $(cat .env | xargs)
uv run order-intake             # http://localhost:8000/docs

curl -s localhost:8000/orders/parse \
  -H 'content-type: application/json' \
  -d '{"message": "meia dúzia de natas para amanhã"}'
```

## Test

```bash
uv run pytest        # offline, the LLM is stubbed
uv run ruff check .
```

## Evals

```bash
uv run python evals/run_evals.py
```

Each case checks the order lines (product + quantity), the count of unmatched items, the resolved delivery date, and the customer name when one is given. Results are saved to `evals/results/`.

| Model | Pass rate | Lines | Date | Cost (12 cases) | p50 latency |
|---|---|---|---|---|---|
| claude-opus-5-5 (effort low) | _run me_ | | | | |

## Next steps

- Grow the eval set with real anonymised messages
- Compare models and effort levels on accuracy against cost
- Hook into a storefront (Next.js) as a "paste your WhatsApp order" feature
