from datetime import datetime, timezone

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


def maintenant():
    """Date/heure UTC sans fuseau (format stocké en base)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)
