import logging
from datetime import datetime
from functools import lru_cache
from typing import Annotated
from zoneinfo import ZoneInfo

import anthropic
from fastapi import Depends, FastAPI, HTTPException

from order_intake.catalog import load_catalog
from order_intake.parser import OrderParser, ParseError
from order_intake.schemas import ParsedOrder, ParseRequest

log = logging.getLogger("order_intake")
TIMEZONE = ZoneInfo("Europe/Lisbon")

app = FastAPI(title="Order Intake AI", version="0.1.0")


@lru_cache
def get_parser() -> OrderParser:
    return OrderParser(load_catalog())


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/orders/parse")
def parse_order(
    req: ParseRequest, parser: Annotated[OrderParser, Depends(get_parser)]
) -> ParsedOrder:
    today = datetime.now(TIMEZONE).date()
    try:
        order = parser.parse(req.message, today=today)
    except ParseError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except anthropic.RateLimitError as e:
        raise HTTPException(status_code=503, detail="Upstream rate limit, retry shortly.") from e
    except anthropic.APIError as e:
        log.exception("LLM call failed")
        raise HTTPException(status_code=502, detail="Upstream model error.") from e

    if order.usage:
        log.info("parsed order: lines=%d usage=%s", len(order.lines), order.usage.model_dump())
    return order
