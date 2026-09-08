"""Declarative base, shared column types and metadata naming conventions.

Everything in this module is deliberately dialect-portable: production runs on
PostgreSQL, but the whole test suite runs against SQLite with no server. The
column types below therefore either render identically on both backends or
carry an explicit ``with_variant`` for the backend that needs something else.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, DateTime, Integer, MetaData
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.types import TypeDecorator

__all__ = [
    "NAMING_CONVENTION",
    "Base",
    "BigIntPk",
    "JSONType",
    "UtcDateTime",
    "metadata_obj",
    "utcnow",
]

#: Deterministic constraint/index names so hand-written migrations and
#: ``Base.metadata`` can never disagree (and so autogenerate stays empty).
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

metadata_obj = MetaData(naming_convention=NAMING_CONVENTION)


class UtcDateTime(TypeDecorator[datetime]):
    """Timezone-aware timestamp that is *always* UTC in Python.

    PostgreSQL round-trips ``timestamptz`` natively; SQLite stores a naive
    string. This decorator normalises both directions so callers never have to
    care which backend they are on: values go in as UTC and come back as
    timezone-aware UTC ``datetime`` objects.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


#: ``JSONB`` on PostgreSQL, plain ``JSON`` everywhere else.
JSONType: Any = JSON().with_variant(postgresql.JSONB, "postgresql")

#: SQLite only auto-increments a column declared exactly ``INTEGER``, so the
#: high-volume tables use ``BIGINT`` on PostgreSQL and ``INTEGER`` on SQLite.
BigIntPk: Any = BigInteger().with_variant(Integer, "sqlite")


class Base(DeclarativeBase):
    """Declarative base for every ORM model in the scanner."""

    metadata = metadata_obj


def utcnow() -> datetime:
    """Current time as a timezone-aware UTC ``datetime``."""
    return datetime.now(UTC)
