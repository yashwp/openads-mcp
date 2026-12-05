"""Declarative base shared by every table.

Portability rules for all tables, so the same code runs on SQLite, Postgres and RDS:
- Enums are stored as plain strings, not native database enum types.
- Money is Numeric (exact), never Float.
- No dialect-specific column types or SQL.
"""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Parent of every table. Base.metadata knows the full schema."""
