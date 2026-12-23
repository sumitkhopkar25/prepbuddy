"""Database models and session management."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.db.base import Base

__all__ = ["Base"]


def __getattr__(name: str):
    if name == "Base":
        from app.db.base import Base

        return Base
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
