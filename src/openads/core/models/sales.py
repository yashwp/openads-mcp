"""Sales domain: what a publishing platform reports about books sold, independent of ads.

Ad platforms only see sales their ads caused. These models hold every sale
(organic and from ads) with its royalty, imported from the publisher's own
reports. Provider-neutral: KDP is the first source.
"""

from datetime import date, datetime
from enum import StrEnum

from pydantic import BaseModel

from openads.core.models.common import Money


class BookFormat(StrEnum):
    EBOOK = "ebook"
    PAPERBACK = "paperback"
    HARDCOVER = "hardcover"


class RoyaltyLine(BaseModel):
    """One royalty line: units of one book in one marketplace, credited on royalty_date."""

    royalty_date: date
    #: When the customer ordered. Print royalties are credited when the order ships.
    order_date: date | None = None
    title: str
    author: str
    asin: str | None = None
    isbn: str | None = None
    marketplace: str  # as the platform names it, e.g. "Amazon.co.uk"
    country_code: str | None = None  # US, UK, CA, AU ... matches ad account aliases
    format: BookFormat
    royalty_rate: str | None = None  # "60%", "70%"
    transaction_type: str | None = None
    units_sold: int
    units_refunded: int
    net_units: int
    list_price: Money | None = None
    offer_price: Money | None = None
    unit_cost: Money | None = None  # printing or delivery cost per unit
    royalty: Money


class OrderLine(BaseModel):
    """Orders placed or processed for one book in one marketplace on one day."""

    date: date
    title: str
    author: str
    asin: str
    marketplace: str
    country_code: str | None = None
    format: BookFormat | None = None
    paid_units: int
    free_units: int


class PagesReadLine(BaseModel):
    """Kindle Unlimited pages read and listened for one book in one marketplace on one day."""

    date: date
    title: str
    author: str
    asin: str
    marketplace: str
    country_code: str | None = None
    pages_read: int
    pages_listened: int


class SalesImport(BaseModel):
    """Everything parsed from one report file. Replaces stored data for start_date..end_date."""

    source: str  # e.g. "kdp"
    file_name: str
    file_sha256: str
    start_date: date
    end_date: date
    royalties: list[RoyaltyLine]
    orders: list[OrderLine]
    pages_read: list[PagesReadLine]


class SalesImportResult(BaseModel):
    file_name: str
    source: str
    start_date: date
    end_date: date
    royalty_lines: int
    order_lines: int
    pages_read_lines: int
    skipped: bool = False  # identical file already imported
    imported_at: datetime | None = None
