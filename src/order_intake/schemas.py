from datetime import date

from pydantic import BaseModel, Field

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
    input_tokens: int
    output_tokens: int
    cache_read_input_tokens: int
    cache_creation_input_tokens: int
    cost_usd: float | None


class ParsedOrder(BaseModel):
    customer_name: str | None
    delivery_date: date | None
    notes: str | None
    lines: list[OrderLine]
    unmatched: list[str] = Field(description="Requested items that are not on the menu.")
    total_cents: int
    usage: Usage | None = None


class ParseRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
