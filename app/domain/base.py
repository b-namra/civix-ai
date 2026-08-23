"""Declarative base shared by every SQLAlchemy ORM model in the domain.

Kept inside the ``domain`` package so that the domain layer has no dependency on
the ``infrastructure`` layer. The infrastructure merely imports this ``Base`` to
bind the async engine and to run metadata-aware operations such as
``create_all`` and Alembic autogeneration.
"""

from __future__ import annotations

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Common declarative base for all Civix ORM models."""
