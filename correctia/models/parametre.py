"""Table `parametre` (clé / valeur) : SQL uniquement. Les valeurs par défaut et la validation sont dans services/settings_service.py."""
from datetime import datetime

from sqlalchemy import ForeignKey, String, Text, select
from sqlalchemy.orm import Mapped, mapped_column

from db import get_session
from models.base import Base, maintenant


class Parametre(Base):
    __tablename__ = "parametre"

    cle: Mapped[str] = mapped_column(String(100), primary_key=True)
    valeur: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    date_modification: Mapped[datetime] = mapped_column(default=maintenant)
    modifie_par_id: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))


def all_values():
    """{cle: valeur (texte)}"""
    return {p.cle: p.valeur for p in get_session().scalars(select(Parametre))}


def set_value(cle, valeur, user_id=None):
    """Insère ou met à jour (flush sans commit). Renvoie l'ancienne valeur (ou None)."""
    session = get_session()
    p = session.get(Parametre, cle)
    ancienne = p.valeur if p else None
    if p is None:
        session.add(Parametre(cle=cle, valeur=str(valeur), modifie_par_id=user_id))
    else:
        p.valeur, p.date_modification, p.modifie_par_id = str(valeur), maintenant(), user_id
    session.flush()
    return ancienne
