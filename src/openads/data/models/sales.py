"""Publisher sales tables: imported royalty lines, orders and pages read, plus an import log.

An import replaces every row of its source for its date range, so
re-downloading a period (estimates firm up over time) never double counts.
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, Index, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from openads.data.models.base import Base


class SalesImportRow(Base):
    __tablename__ = "sales_imports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(32))
    file_name: Mapped[str] = mapped_column(String(255))
    file_sha256: Mapped[str] = mapped_column(String(64), index=True)
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    royalty_lines: Mapped[int] = mapped_column(Integer)
    order_lines: Mapped[int] = mapped_column(Integer)
    pages_read_lines: Mapped[int] = mapped_column(Integer)


class RoyaltyLineRow(Base):
    __tablename__ = "royalty_lines"
    __table_args__ = (Index("ix_royalty_lines_lookup", "source", "royalty_date"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(32))
    import_id: Mapped[int] = mapped_column(Integer)
    royalty_date: Mapped[date] = mapped_column(Date)
    order_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    title: Mapped[str] = mapped_column(String(500))
    author: Mapped[str] = mapped_column(String(255))
    asin: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    isbn: Mapped[str | None] = mapped_column(String(20), nullable=True)
    marketplace: Mapped[str] = mapped_column(String(32))
    country_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    format: Mapped[str] = mapped_column(String(16))
    royalty_rate: Mapped[str | None] = mapped_column(String(16), nullable=True)
    transaction_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    units_sold: Mapped[int] = mapped_column(Integer)
    units_refunded: Mapped[int] = mapped_column(Integer)
    net_units: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3))
    list_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    offer_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    unit_cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    royalty: Mapped[Decimal] = mapped_column(Numeric(14, 4))


class OrderLineRow(Base):
    __tablename__ = "order_lines"
    __table_args__ = (Index("ix_order_lines_lookup", "source", "day"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(32))
    import_id: Mapped[int] = mapped_column(Integer)
    day: Mapped[date] = mapped_column(Date)
    title: Mapped[str] = mapped_column(String(500))
    author: Mapped[str] = mapped_column(String(255))
    asin: Mapped[str] = mapped_column(String(16), index=True)
    marketplace: Mapped[str] = mapped_column(String(32))
    country_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    format: Mapped[str | None] = mapped_column(String(16), nullable=True)
    paid_units: Mapped[int] = mapped_column(Integer)
    free_units: Mapped[int] = mapped_column(Integer)


class PagesReadRow(Base):
    __tablename__ = "pages_read_lines"
    __table_args__ = (Index("ix_pages_read_lines_lookup", "source", "day"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(32))
    import_id: Mapped[int] = mapped_column(Integer)
    day: Mapped[date] = mapped_column(Date)
    title: Mapped[str] = mapped_column(String(500))
    author: Mapped[str] = mapped_column(String(255))
    asin: Mapped[str] = mapped_column(String(16), index=True)
    marketplace: Mapped[str] = mapped_column(String(32))
    country_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    pages_read: Mapped[int] = mapped_column(Integer)
    pages_listened: Mapped[int] = mapped_column(Integer)
