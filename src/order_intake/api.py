import json
import logging
import os
from collections.abc import Iterator
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Annotated
from urllib.parse import parse_qsl
from zoneinfo import ZoneInfo

import anthropic
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi import Path as PathParam
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response, StreamingResponse

from order_intake import whatsapp
from order_intake.catalog import load_catalog
from order_intake.parser import OrderParser, ParseError
from order_intake.schemas import BatchRequest, ParsedOrder, ParseRequest
from order_intake.store import Store

log = logging.getLogger("order_intake")
TIMEZONE = ZoneInfo("Europe/Lisbon")
STATIC = Path(__file__).parent / "static"

app = FastAPI(title="Order Intake AI", version="0.2.0")


@lru_cache
def get_parser() -> OrderParser:
    return OrderParser(load_catalog())


@lru_cache
def get_store() -> Store:
    return Store(os.getenv("DB_PATH", "orders.db"))


ParserDep = Annotated[OrderParser, Depends(get_parser)]
StoreDep = Annotated[Store, Depends(get_store)]


def today() -> date:
    return datetime.now(TIMEZONE).date()


def http_error(e: Exception) -> HTTPException:
    if isinstance(e, ParseError):
        return HTTPException(422, str(e))
    if isinstance(e, anthropic.RateLimitError):
        return HTTPException(503, "Upstream rate limit, retry shortly.")
    log.exception("LLM call failed")
    return HTTPException(502, "Upstream model error.")


@app.get("/", include_in_schema=False)
def demo() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/orders/parse")
def parse_order(req: ParseRequest, parser: ParserDep, store: StoreDep) -> ParsedOrder:
    try:
        order = parser.parse(req.message, today=today(), image=req.image)
    except (ParseError, anthropic.APIError) as e:
        raise http_error(e) from e
    store.save(order, "api", req.message)
    return order


@app.post("/orders/parse/stream")
def parse_order_stream(req: ParseRequest, parser: ParserDep, store: StoreDep) -> StreamingResponse:
    """Server-sent events: `delta` (raw JSON text as generated), then `order` or `error`."""

    def events() -> Iterator[str]:
        try:
            for item in parser.stream(req.message, today=today(), image=req.image):
                if isinstance(item, ParsedOrder):
                    store.save(item, "api-stream", req.message)
                    yield f"event: order\ndata: {item.model_dump_json()}\n\n"
                else:
                    yield f"event: delta\ndata: {json.dumps(item)}\n\n"
        except (ParseError, anthropic.APIError) as e:
            yield f"event: error\ndata: {json.dumps(http_error(e).detail)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")


@app.post("/orders/batch", status_code=202)
def create_batch(req: BatchRequest, parser: ParserDep) -> dict:
    try:
        return {"batch_id": parser.submit_batch(req.messages, today=today())}
    except anthropic.APIError as e:
        raise http_error(e) from e


@app.get("/orders/batch/{batch_id}")
def get_batch(
    batch_id: Annotated[str, PathParam(pattern=r"^msgbatch_[A-Za-z0-9]+$")], parser: ParserDep
) -> dict:
    try:
        status, results = parser.batch_results(batch_id)
    except anthropic.NotFoundError as e:
        raise HTTPException(404, "Batch not found.") from e
    except anthropic.APIError as e:
        raise http_error(e) from e
    return {"batch_id": batch_id, "status": status, "results": results}


@app.get("/orders")
def list_orders(store: StoreDep, limit: int = 50) -> list[dict]:
    return store.list_orders(min(max(limit, 1), 200))


@app.get("/stats")
def stats(store: StoreDep) -> dict:
    return store.stats()


@app.post("/webhooks/twilio", include_in_schema=False)
async def twilio_webhook(request: Request, parser: ParserDep, store: StoreDep) -> Response:
    token = os.getenv("TWILIO_AUTH_TOKEN")
    if not token:
        raise HTTPException(503, "WhatsApp is not configured.")
    params = dict(parse_qsl((await request.body()).decode(), keep_blank_values=True))
    # Behind a proxy the scheme/host Twilio signed differ from what we see, so allow an override.
    url = os.getenv("PUBLIC_URL", str(request.base_url)).rstrip("/") + request.url.path
    if not whatsapp.valid_signature(
        token, url, params, request.headers.get("X-Twilio-Signature", "")
    ):
        raise HTTPException(403, "Invalid signature.")

    message = params.get("Body", "").strip()[:4000]
    if not message:
        reply = "Olá! Envie-nos a sua encomenda por mensagem de texto."
    else:
        try:
            order = await run_in_threadpool(parser.parse, message, today())
            store.save(order, "whatsapp", message)
            reply = whatsapp.format_reply(order)
        except (ParseError, anthropic.APIError):
            log.exception("WhatsApp order failed")
            reply = "Desculpe, não conseguimos processar a mensagem. Tente novamente em breve."
    return Response(whatsapp.twiml(reply), media_type="application/xml")
