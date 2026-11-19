"""Table `type_examen` (Devoir, Partiel, TP...) : SQL uniquement."""
from datetime import datetime

from sqlalchemy import ForeignKey, String, Text, select
from sqlalchemy.orm import Mapped, mapped_column

from db import get_session
from models.base import Base, maintenant


class TypeExamen(Base):
    __tablename__ = "type_examen"

    id: Mapped[int] = mapped_column(primary_key=True)
    libelle: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    actif: Mapped[bool] = mapped_column(default=True)
    # Sessions que ce type accepte : 'AUCUNE' (CC, TP…) | 'NORMALE' | 'RATTRAPAGE' | 'NORMALE,RATTRAPAGE' (au choix)
    sessions: Mapped[str] = mapped_column(String(30), default="NORMALE,RATTRAPAGE")
    cree_par_id: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    date_creation: Mapped[datetime] = mapped_column(default=maintenant)


def list_active():
    return list(get_session().scalars(select(TypeExamen).where(TypeExamen.actif.is_(True)).order_by(TypeExamen.libelle)))


def get(type_id):
    return get_session().get(TypeExamen, type_id)


def list_all():
    return list(get_session().scalars(select(TypeExamen).order_by(TypeExamen.libelle)))


def get_by_label(libelle):
    return get_session().scalar(select(TypeExamen).where(TypeExamen.libelle == libelle))


def create(libelle, description, actif, cree_par_id, sessions="NORMALE,RATTRAPAGE"):
    t = TypeExamen(libelle=libelle, description=description, actif=actif, cree_par_id=cree_par_id, sessions=sessions)
    get_session().add(t)
    get_session().flush()
    return t
