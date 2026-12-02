import os
import time
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import anthropic
from anthropic.types.messages.batch_create_params import Request

from order_intake.catalog import build_order
from order_intake.schemas import ExtractedOrder, ImageInput, ParsedOrder, Product, Usage

MODEL = os.getenv("ORDER_INTAKE_MODEL", "claude-opus-5-5")
EFFORT = os.getenv("ORDER_INTAKE_EFFORT", "low")  # extraction doesn't need deep reasoning
PROMPT_VERSION = os.getenv("ORDER_INTAKE_PROMPT", "v2")
PROMPTS_DIR = Path(__file__).parent / "prompts"

# USD per million tokens.
# shortcut: Haiku cache rates assume the standard 0.1x read / 1.25x write ratios, verify on the
# pricing page before quoting them.
PRICING = {
    "claude-opus-5-5": {"input": 4.00, "output": 20.00, "cache_read": 0.20, "cache_write": 5.00},
    "claude-sonnet-5-5": {"input": 2.00, "output": 10.00, "cache_read": 0.10, "cache_write": 2.50},
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50, "cache_read": 0.01, "cache_write": 0.125},
}
BATCH_DISCOUNT = 0.5
# Models that accept the server-side refusal fallback (Haiku 5.5 has none).
FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5"}


class ParseError(Exception):
    """The model could not produce a usable order."""


def render_system(catalog: dict[str, Product], prompt_version: str = PROMPT_VERSION) -> str:
    instructions = (PROMPTS_DIR / f"{prompt_version}.md").read_text()
    # Deterministic order keeps the prompt byte-identical, which prompt caching needs.
    rows = [
        f"- {p.id}: {p.name} (aliases: {', '.join(p.aliases) or '-'})"
        for p in sorted(catalog.values(), key=lambda p: p.id)
    ]
    return instructions + "\n".join(rows)


def estimate_cost(model: str, usage: Any, batch: bool = False) -> float | None:
    price = PRICING.get(model)
    if price is None:
        return None
    total = (
        usage.input_tokens * price["input"]
        + usage.output_tokens * price["output"]
        + (usage.cache_read_input_tokens or 0) * price["cache_read"]
        + (usage.cache_creation_input_tokens or 0) * price["cache_write"]
    )
    return round(total / 1_000_000 * (BATCH_DISCOUNT if batch else 1), 6)


def user_content(message: str | None, today: date, image: ImageInput | None) -> list[dict]:
    # Today's date goes in the user turn, not the system prompt, so the cached prefix stays
    # identical across days.
    text = f"Today is {today:%A, %Y-%m-%d}."
    if message:
        text += f"\n\n<message>\n{message}\n</message>"
    if image:
        text += "\n\nThe order is in the attached image."
    content: list[dict] = []
    if image:
        content.append(
            {
                "type": "image",
                "source": {"type": "base64", "media_type": image.media_type, "data": image.data},
            }
        )
    content.append({"type": "text", "text": text})
    return content


class OrderParser:
    def __init__(
        self,
        catalog: dict[str, Product],
        client: anthropic.Anthropic | None = None,
        model: str = MODEL,
        effort: str = EFFORT,
        prompt_version: str = PROMPT_VERSION,
    ):
        self.catalog = catalog
        self.model = model
        self.effort = effort
        self.prompt_version = prompt_version
        self.system = render_system(catalog, prompt_version)
        self.client = client or anthropic.Anthropic()

    def _params(self, message: str | None, today: date, image: ImageInput | None) -> dict:
        params: dict[str, Any] = {
            "model": self.model,
            "max_tokens": 4096,
            "system": self.system,
            "messages": [{"role": "user", "content": user_content(message, today, image)}],
            "output_format": ExtractedOrder,
            "output_config": {"effort": self.effort},
            "cache_control": {"type": "ephemeral"},
        }
        if self.model in FALLBACK_MODELS:
            # On a safety refusal, the API retries on a fallback model in the same call.
            params |= {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
        return params

    def _finish(self, response: Any, started: float) -> ParsedOrder:
        if response.stop_reason == "refusal":
            raise ParseError("The model declined to process this message.")
        if response.stop_reason == "max_tokens" or response.parsed_output is None:
            raise ParseError("The model did not return a complete order.")
        order = build_order(response.parsed_output, self.catalog)
        order.usage = self._usage(response, started)
        return order

    def _usage(self, response: Any, started: float, batch: bool = False) -> Usage:
        u = response.usage
        return Usage(
            model=response.model,
            prompt_version=self.prompt_version,
            latency_ms=int((time.perf_counter() - started) * 1000),
            input_tokens=u.input_tokens,
            output_tokens=u.output_tokens,
            cache_read_input_tokens=u.cache_read_input_tokens or 0,
            cache_creation_input_tokens=u.cache_creation_input_tokens or 0,
            cost_usd=estimate_cost(response.model, u, batch=batch),
        )

    def parse(
        self, message: str | None, today: date, image: ImageInput | None = None
    ) -> ParsedOrder:
        started = time.perf_counter()
        response = self.client.beta.messages.parse(**self._params(message, today, image))
        return self._finish(response, started)

    def stream(
        self, message: str | None, today: date, image: ImageInput | None = None
    ) -> Iterator[str | ParsedOrder]:
        """Yield raw JSON text as it is generated, then the final validated order."""
        started = time.perf_counter()
        with self.client.beta.messages.stream(**self._params(message, today, image)) as stream:
            yield from stream.text_stream
            response = stream.get_final_message()
        yield self._finish(response, started)

    # --- Batch API: 50% cheaper, results within 24h. No fallbacks on batches. ---

    def batch_request(self, custom_id: str, message: str, today: date) -> Request:
        return Request(
            custom_id=custom_id,
            params={
                "model": self.model,
                "max_tokens": 4096,
                "system": self.system,
                "messages": [{"role": "user", "content": user_content(message, today, None)}],
                "output_config": {
                    "effort": self.effort,
                    "format": {
                        "type": "json_schema",
                        "schema": anthropic.transform_schema(ExtractedOrder.model_json_schema()),
                    },
                },
            },
        )

    def order_from_message(self, message: Any) -> ParsedOrder:
        """Build an order from a batch result's Message."""
        if message.stop_reason != "end_turn":
            raise ParseError(f"Stopped with {message.stop_reason}.")
        text = next(b.text for b in message.content if b.type == "text")
        order = build_order(ExtractedOrder.model_validate_json(text), self.catalog)
        order.usage = self._usage(message, time.perf_counter(), batch=True)
        order.usage.latency_ms = 0  # not meaningful for async batches
        return order

    def submit_batch(self, messages: list[str], today: date) -> str:
        requests = [self.batch_request(f"msg-{i}", m, today) for i, m in enumerate(messages)]
        return self.client.messages.batches.create(requests=requests).id

    def batch_results(self, batch_id: str) -> tuple[str, list[dict] | None]:
        """Return (status, results). Results are in submission order once the batch has ended."""
        status = self.client.messages.batches.retrieve(batch_id).processing_status
        if status != "ended":
            return status, None
        results = []
        for r in self.client.messages.batches.results(batch_id):
            entry: dict[str, Any] = {"index": int(r.custom_id.removeprefix("msg-"))}
            if r.result.type != "succeeded":
                entry["error"] = r.result.type
            else:
                try:
                    entry["order"] = self.order_from_message(r.result.message).model_dump(
                        mode="json"
                    )
                except (ParseError, ValueError) as e:  # pydantic ValidationError is a ValueError
                    entry["error"] = str(e)
            results.append(entry)
        # Batch results arrive in any order.
        return status, sorted(results, key=lambda e: e["index"])
