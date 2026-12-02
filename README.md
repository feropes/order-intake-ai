# Order Intake AI

Turns free-text customer messages (WhatsApp, email, photos of handwritten notes, in Portuguese or English) into **validated, priced orders** for a small bakery. When an order is too vague to fulfil, it **asks the customer a clarifying question** instead of guessing.

```
"Olá! Queria 2 dúzias de brigadeiros para sábado. Obrigada, Ana"
```
```json
{
  "id": 42,
  "customer_name": "Ana",
  "delivery_date": "2026-12-05",
  "needs_clarification": null,
  "lines": [{"product_id": "brigadeiro", "name": "Brigadeiro tradicional", "quantity": 24,
             "unit_price_cents": 90, "line_total_cents": 2160}],
  "unmatched": [],
  "total_cents": 2160,
  "usage": {"model": "claude-opus-5-5", "prompt_version": "v2", "latency_ms": "…", "cost_usd": "…"}
}
```

## Features

- **Text or photo input:** a message, an image (handwritten order or WhatsApp screenshot), or both
- **Clarifying questions** when the quantity or date is missing or vague, written in the customer's language
- **Streaming** over Server-Sent Events, so the JSON appears while it is being generated
- **Batch parsing** through the Message Batches API at 50% of the cost, for importing a day's backlog
- **WhatsApp bot** through a Twilio webhook (signature-verified) that replies with an order summary or a question
- **Order inbox and `/stats`:** cost, p50/p95 latency and clarification rate, broken down by model and prompt version
- **Demo UI** at `/`: paste a message and watch the order stream in
- **53-case eval suite** and a CI gate that fails a PR if accuracy drops

## Why it's built this way

| Decision | Reason |
|---|---|
| **Structured outputs** (Pydantic schema → `messages.parse`) | The model has to return JSON that matches the schema, so there's no brittle text parsing. |
| **The LLM is never trusted with ids or prices** | Every product id is checked against the catalog, and prices always come from the catalog. Unknown items go to `unmatched`, and repeated products are merged into one line. |
| **"Ask, don't guess"** | A wrong order costs a bakery more than one extra message. Vague quantities or dates produce `needs_clarification`. |
| **Versioned prompts** (`prompts/v1.md`, `v2.md`) | Every response and eval result records the prompt version, so a change is measurable and reversible. |
| **Today's date in the user turn, catalog in the system prompt** | The system prompt stays byte-identical across requests, which prompt caching needs. Relative dates still resolve correctly. |
| **Model and effort set by env vars** | Opus, Sonnet and Haiku at different effort levels can be compared on the same evals. |
| **Server-side refusal fallback** | On Opus and Sonnet, a safety decline is retried on a fallback model within the same call. |

## Architecture

```
  WhatsApp ──► /webhooks/twilio ─┐
  Demo UI  ──► /orders/parse[/stream] ─┤
  Backlog  ──► /orders/batch ──────────┤
                                       ▼
                        parser.py ──► Claude (structured output: ExtractedOrder)
                            │
                            ▼
                      catalog.py  validate ids, merge lines, price, collect unmatched
                            │
                            ▼
                       store.py   SQLite inbox + cost/latency metrics ──► /orders, /stats
```

```
src/order_intake/
  api.py         FastAPI routes, error mapping (422 / 502 / 503)
  parser.py      prompt, Claude calls (sync, stream, batch), cost estimation
  catalog.py     deterministic validation and pricing
  schemas.py     Pydantic models (LLM output vs API I/O)
  store.py       SQLite order inbox and stats
  whatsapp.py    Twilio signature check, reply formatting
  prompts/       versioned system prompts
  static/        demo UI
evals/           cases.jsonl, run_evals.py, report.py
tests/           offline tests (LLM stubbed, no API key needed)
```

## Run it

Requires [uv](https://docs.astral.sh/uv/) and an Anthropic API key.

```bash
uv sync
export ANTHROPIC_API_KEY=sk-ant-...
uv run order-intake              # demo UI on http://localhost:8000, API docs on /docs
```

```bash
curl -s localhost:8000/orders/parse -H 'content-type: application/json' \
  -d '{"message": "meia dúzia de natas para amanhã"}'

# photo of an order
curl -s localhost:8000/orders/parse -H 'content-type: application/json' \
  -d "{\"image\": {\"media_type\": \"image/jpeg\", \"data\": \"$(base64 -i order.jpg)\"}}"

# batch (async, 50% cheaper)
curl -s localhost:8000/orders/batch -H 'content-type: application/json' \
  -d '{"messages": ["2 dúzias de trufas para sábado", "1 bolo de cenoura amanhã"]}'
curl -s localhost:8000/orders/batch/<batch_id>
```

| Env var | Default | |
|---|---|---|
| `ORDER_INTAKE_MODEL` | `claude-opus-5-5` | also `claude-sonnet-5-5`, `claude-haiku-5-5` |
| `ORDER_INTAKE_EFFORT` | `low` | `low` / `medium` / `high` |
| `ORDER_INTAKE_PROMPT` | `v2` | file name in `prompts/` |
| `DB_PATH` | `orders.db` | SQLite file |
| `TWILIO_AUTH_TOKEN` | – | enables the WhatsApp webhook |
| `PUBLIC_URL` | request URL | the public base URL Twilio signs (set this behind a proxy) |

### WhatsApp (Twilio sandbox)

1. Deploy the app, or expose it locally with a tunnel.
2. In the Twilio console, open the WhatsApp sandbox and set **When a message comes in** to `https://<your-host>/webhooks/twilio` (POST).
3. Set `TWILIO_AUTH_TOKEN` and `PUBLIC_URL=https://<your-host>`.

Requests without a valid `X-Twilio-Signature` are rejected with a 403.

### Deploy

```bash
docker build -t order-intake .
docker run -p 8000:8000 -e ANTHROPIC_API_KEY=... -v order-data:/data order-intake
```

This works as-is on Fly.io, Railway or Render. Mount a volume at `/data` so the SQLite inbox survives restarts.

## Test

```bash
uv run pytest        # offline, the LLM is stubbed
uv run ruff check .
```

## Evals

53 labelled messages covering dozens and half-dozens, typos, emojis, voice-note transcripts, mixed PT/EN, self-corrections ("afinal são 3 dúzias"), relative and explicit dates (including year rollover), items not on the menu, non-orders, and vague requests that should trigger a clarifying question.

```bash
uv run python evals/run_evals.py                                    # default model
uv run python evals/run_evals.py --model claude-haiku-5-5 --effort low
uv run python evals/report.py                                       # markdown table of the latest runs
```

Each case checks only what it specifies: order lines (product and quantity), the unmatched count, the delivery date, the customer name, and whether a clarifying question was asked.

**CI:** `.github/workflows/evals.yml` runs the suite on every PR that touches prompts, the parser, the schemas or the catalog, and fails below a 90% pass rate. Add `ANTHROPIC_API_KEY` as a repository secret.

### Results

<!-- Paste the output of `uv run python evals/report.py` here. -->
_Not run yet._
