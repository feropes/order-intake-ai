from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, model_validator

# --- What the model returns (kept flat: structured outputs work best with simple schemas) ---


class ExtractedItem(BaseModel):
    product_id: str | None = Field(
        description="Catalog id of the product, or null if nothing in the catalog matches."
    )
    raw_text: str = Field(description="The words the customer used for this item.")
    quantity: int = Field(description="Number of units. A dozen ('dúzia') is 12.")


class ExtractedOrder(BaseModel):
    customer_name: str | None
    items: list[ExtractedItem]
    delivery_date: date | None = Field(description="Resolved ISO date, or null if not stated.")
    notes: str | None = Field(description="Anything else relevant: allergies, decoration, etc.")
    needs_clarification: str | None = Field(
        description="One question for the customer when quantity or date is missing or vague."
    )


# --- What the API returns ---


class Product(BaseModel):
    id: str
    name: str
    aliases: list[str] = []
    unit_price_cents: int


class OrderLine(BaseModel):
    product_id: str
    name: str
    quantity: int
    unit_price_cents: int
    line_total_cents: int


class Usage(BaseModel):
    model: str
    prompt_version: str
    latency_ms: int
    input_tokens: int
    output_tokens: int
    cache_read_input_tokens: int
    cache_creation_input_tokens: int
    cost_usd: float | None


class ParsedOrder(BaseModel):
    id: int | None = None
    customer_name: str | None
    delivery_date: date | None
    notes: str | None
    needs_clarification: str | None = None
    lines: list[OrderLine]
    unmatched: list[str] = Field(description="Requested items that are not on the menu.")
    total_cents: int
    usage: Usage | None = None


IMAGE_TYPES = Literal["image/jpeg", "image/png", "image/gif", "image/webp"]


class ImageInput(BaseModel):
    media_type: IMAGE_TYPES
    data: str = Field(max_length=7_000_000, description="Base64, no data: prefix (~5 MB image).")


class ParseRequest(BaseModel):
    message: str | None = Field(default=None, min_length=1, max_length=4000)
    image: ImageInput | None = None

    @model_validator(mode="after")
    def _has_content(self) -> "ParseRequest":
        if self.message is None and self.image is None:
            raise ValueError("Send a message, an image, or both.")
        return self


class BatchRequest(BaseModel):
    messages: list[str] = Field(min_length=1, max_length=1000)
