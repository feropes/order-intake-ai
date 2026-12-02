import os
from datetime import date

import anthropic

from order_intake.catalog import build_order
from order_intake.schemas import ExtractedOrder, ParsedOrder, Product, Usage

MODEL = os.getenv("ORDER_INTAKE_MODEL", "claude-opus-5-5")

# USD per million tokens.
# shortcut: only the default model is priced, add rows when you benchmark others.
PRICING = {
    "claude-opus-5-5": {"input": 4.00, "output": 20.00, "cache_read": 0.20, "cache_write": 5.00},
}

INSTRUCTIONS = """\
You extract orders for a Portuguese bakery from customer messages (WhatsApp, email).
Messages may be in Portuguese or English, informal, with typos.

Rules:
- Map each requested item to a product id from the catalog below. Use aliases and common sense.
- If an item is not in the catalog, keep it with product_id null. Never invent ids.
- Convert quantities to units: "dúzia" / "dozen" = 12, "meia dúzia" = 6. A cake counts as 1.
- Resolve relative dates ("sábado", "amanhã", "next Friday") using today's date given by the user.
  Always pick the next future occurrence. If no date is mentioned, use null.
- Put allergies, decoration requests and delivery details in notes.

Catalog:
"""


class ParseError(Exception):
    """The model could not produce a usable order."""


def render_system(catalog: dict[str, Product]) -> str:
    # Deterministic order keeps the prompt byte-identical, which prompt caching needs.
    rows = [
        f"- {p.id}: {p.name} (aliases: {', '.join(p.aliases) or '-'})"
        for p in sorted(catalog.values(), key=lambda p: p.id)
    ]
    return INSTRUCTIONS + "\n".join(rows)


def estimate_cost(model: str, usage: anthropic.types.beta.BetaUsage) -> float | None:
    price = PRICING.get(model)
    if price is None:
        return None
    total = (
        usage.input_tokens * price["input"]
        + usage.output_tokens * price["output"]
        + (usage.cache_read_input_tokens or 0) * price["cache_read"]
        + (usage.cache_creation_input_tokens or 0) * price["cache_write"]
    )
    return round(total / 1_000_000, 6)


class OrderParser:
    def __init__(self, catalog: dict[str, Product], client: anthropic.Anthropic | None = None):
        self.catalog = catalog
        self.system = render_system(catalog)
        self.client = client or anthropic.Anthropic()

    def parse(self, message: str, today: date) -> ParsedOrder:
        prompt = f"Today is {today:%A, %Y-%m-%d}.\n\n<message>\n{message}\n</message>"
        response = self.client.beta.messages.parse(
            model=MODEL,
            max_tokens=4096,
            system=self.system,
            # Today's date goes in the user turn, not the system prompt, so the cached prefix
            # stays identical across days.
            messages=[{"role": "user", "content": prompt}],
            output_format=ExtractedOrder,
            output_config={"effort": "low"},  # extraction doesn't need deep reasoning
            cache_control={"type": "ephemeral"},
            # On a safety refusal, the API retries on a fallback model in the same call.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        if response.stop_reason == "refusal":
            raise ParseError("The model declined to process this message.")
        if response.stop_reason == "max_tokens" or response.parsed_output is None:
            raise ParseError("The model did not return a complete order.")

        order = build_order(response.parsed_output, self.catalog)
        u = response.usage
        order.usage = Usage(
            input_tokens=u.input_tokens,
            output_tokens=u.output_tokens,
            cache_read_input_tokens=u.cache_read_input_tokens or 0,
            cache_creation_input_tokens=u.cache_creation_input_tokens or 0,
            cost_usd=estimate_cost(response.model, u),
        )
        return order
