"""Tentatives de connexion par adresse IP (limitation de débit) : SQL uniquement. Voir services/ratelimit_service.py."""
from datetime import datetime

from sqlalchemy import Index, String, delete, select
from sqlalchemy.orm import Mapped, mapped_column

from db import get_session
from models.base import Base, maintenant


class TentativeIp(Base):
    __tablename__ = "tentative_ip"
    __table_args__ = (Index("ix_tentative_ip_adresse", "adresse_ip", "genre", "date_tentative"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    adresse_ip: Mapped[str] = mapped_column(String(45))                  # IPv6 : 45 caractères au plus
    genre: Mapped[str] = mapped_column(String(20))                       # "connexion" (échecs) | "reset" (demandes de mot de passe)
    date_tentative: Mapped[datetime] = mapped_column(default=maintenant)


def add(ip, genre):
    s = get_session()
    s.add(TentativeIp(adresse_ip=ip[:45], genre=genre))
    s.flush()


def dates_depuis(ip, genre, depuis):
    """Dates des tentatives de cette adresse depuis `depuis`, de la plus ancienne à la plus récente."""
    return list(get_session().scalars(select(TentativeIp.date_tentative).where(
        TentativeIp.adresse_ip == ip[:45], TentativeIp.genre == genre, TentativeIp.date_tentative >= depuis)
        .order_by(TentativeIp.date_tentative, TentativeIp.id)))


def purger_avant(date):
    get_session().execute(delete(TentativeIp).where(TentativeIp.date_tentative < date))
