"""Publisher sales storage: replace-by-range imports and range reads as domain models."""

from datetime import UTC, date, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from openads.core.models import (
    BookFormat,
    Money,
    OrderLine,
    PagesReadLine,
    RoyaltyLine,
    SalesImport,
    SalesImportResult,
)
from openads.data.models import OrderLineRow, PagesReadRow, RoyaltyLineRow, SalesImportRow
from openads.data.repositories.actions import as_utc


def _money(amount, currency: str) -> Money | None:
    return None if amount is None else Money(amount=amount, currency=currency)


class SalesRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def already_imported(self, sha256: str) -> SalesImportRow | None:
        return self.session.scalar(select(SalesImportRow).where(SalesImportRow.file_sha256 == sha256).limit(1))

    def replace(self, data: SalesImport) -> SalesImportResult:
        """Delete this source's rows in the file's date range, then insert the file's rows. One transaction."""
        s, src, start, end = self.session, data.source, data.start_date, data.end_date
        log = SalesImportRow(
            source=src, file_name=data.file_name, file_sha256=data.file_sha256, start_date=start, end_date=end,
            imported_at=datetime.now(UTC), royalty_lines=len(data.royalties), order_lines=len(data.orders),
            pages_read_lines=len(data.pages_read),
        )
        s.add(log)
        s.flush()  # assigns log.id
        s.execute(delete(RoyaltyLineRow).where(RoyaltyLineRow.source == src,
                                               RoyaltyLineRow.royalty_date.between(start, end)))
        s.execute(delete(OrderLineRow).where(OrderLineRow.source == src, OrderLineRow.day.between(start, end)))
        s.execute(delete(PagesReadRow).where(PagesReadRow.source == src, PagesReadRow.day.between(start, end)))
        s.add_all(
            RoyaltyLineRow(
                source=src, import_id=log.id, royalty_date=r.royalty_date, order_date=r.order_date, title=r.title,
                author=r.author, asin=r.asin, isbn=r.isbn, marketplace=r.marketplace, country_code=r.country_code,
                format=r.format.value, royalty_rate=r.royalty_rate, transaction_type=r.transaction_type,
                units_sold=r.units_sold, units_refunded=r.units_refunded, net_units=r.net_units,
                currency=r.royalty.currency, list_price=r.list_price.amount if r.list_price else None,
                offer_price=r.offer_price.amount if r.offer_price else None,
                unit_cost=r.unit_cost.amount if r.unit_cost else None, royalty=r.royalty.amount,
            )
            for r in data.royalties
        )
        s.add_all(
            OrderLineRow(
                source=src, import_id=log.id, day=o.date, title=o.title, author=o.author, asin=o.asin,
                marketplace=o.marketplace, country_code=o.country_code, format=o.format.value if o.format else None,
                paid_units=o.paid_units, free_units=o.free_units,
            )
            for o in data.orders
        )
        s.add_all(
            PagesReadRow(
                source=src, import_id=log.id, day=p.date, title=p.title, author=p.author, asin=p.asin,
                marketplace=p.marketplace, country_code=p.country_code, pages_read=p.pages_read,
                pages_listened=p.pages_listened,
            )
            for p in data.pages_read
        )
        return SalesImportResult(
            file_name=data.file_name, source=src, start_date=start, end_date=end,
            royalty_lines=len(data.royalties), order_lines=len(data.orders), pages_read_lines=len(data.pages_read),
            imported_at=log.imported_at,
        )

    def royalties(self, start: date, end: date) -> list[RoyaltyLine]:
        rows = self.session.scalars(select(RoyaltyLineRow).where(RoyaltyLineRow.royalty_date.between(start, end)))
        return [
            RoyaltyLine(
                royalty_date=r.royalty_date, order_date=r.order_date, title=r.title, author=r.author, asin=r.asin,
                isbn=r.isbn, marketplace=r.marketplace, country_code=r.country_code, format=BookFormat(r.format),
                royalty_rate=r.royalty_rate, transaction_type=r.transaction_type, units_sold=r.units_sold,
                units_refunded=r.units_refunded, net_units=r.net_units,
                list_price=_money(r.list_price, r.currency), offer_price=_money(r.offer_price, r.currency),
                unit_cost=_money(r.unit_cost, r.currency), royalty=Money(amount=r.royalty, currency=r.currency),
            )
            for r in rows
        ]

    def orders(self, start: date, end: date) -> list[OrderLine]:
        rows = self.session.scalars(select(OrderLineRow).where(OrderLineRow.day.between(start, end)))
        return [
            OrderLine(date=r.day, title=r.title, author=r.author, asin=r.asin, marketplace=r.marketplace,
                      country_code=r.country_code, format=BookFormat(r.format) if r.format else None,
                      paid_units=r.paid_units, free_units=r.free_units)
            for r in rows
        ]

    def pages_read(self, start: date, end: date) -> list[PagesReadLine]:
        rows = self.session.scalars(select(PagesReadRow).where(PagesReadRow.day.between(start, end)))
        return [
            PagesReadLine(date=r.day, title=r.title, author=r.author, asin=r.asin, marketplace=r.marketplace,
                          country_code=r.country_code, pages_read=r.pages_read, pages_listened=r.pages_listened)
            for r in rows
        ]

    def latest_day(self) -> date | None:
        """Most recent day with any order or royalty: 'today' as far as the imported data knows."""
        days = [self.session.scalar(select(func.max(OrderLineRow.day))),
                self.session.scalar(select(func.max(RoyaltyLineRow.royalty_date)))]
        days = [d for d in days if d]
        return max(days) if days else None

    def last_import(self) -> datetime | None:
        value = self.session.scalar(select(func.max(SalesImportRow.imported_at)))
        return as_utc(value) if value else None
