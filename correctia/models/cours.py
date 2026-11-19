"""Tables `cours` (matières) et `affectation` (enseignant <-> cours) : SQL uniquement."""
from sqlalchemy import ForeignKey, String, UniqueConstraint, select
from sqlalchemy.orm import Mapped, mapped_column

from db import get_session
from models.base import Base


class Cours(Base):
    __tablename__ = "cours"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(50), unique=True)
    intitule: Mapped[str] = mapped_column(String(255))
    annee_academique: Mapped[str | None] = mapped_column(String(20))


class Affectation(Base):
    __tablename__ = "affectation"
    __table_args__ = (UniqueConstraint("cours_id", "utilisateur_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    cours_id: Mapped[int] = mapped_column(ForeignKey("cours.id"))
    utilisateur_id: Mapped[int] = mapped_column(ForeignKey("utilisateur.id"))


def get(cours_id):
    return get_session().get(Cours, cours_id)


def list_all():
    return list(get_session().scalars(select(Cours).order_by(Cours.code)))


def list_for_user(user_id):
    stmt = (select(Cours).join(Affectation, Affectation.cours_id == Cours.id)
            .where(Affectation.utilisateur_id == user_id).order_by(Cours.code))
    return list(get_session().scalars(stmt))


def is_assigned(user_id, cours_id):
    stmt = select(Affectation.id).where(Affectation.utilisateur_id == user_id, Affectation.cours_id == cours_id)
    return get_session().scalar(stmt) is not None


def assign(user_id, cours_id):
    """Affecte l'utilisateur au cours (sans doublon). Flush sans commit."""
    if not is_assigned(user_id, cours_id):
        get_session().add(Affectation(cours_id=cours_id, utilisateur_id=user_id))
        get_session().flush()


def codes_by_user():
    """{utilisateur_id: [code, ...]}"""
    out = {}
    stmt = select(Affectation.utilisateur_id, Cours.code).join(Cours, Cours.id == Affectation.cours_id).order_by(Cours.code)
    for uid, code in get_session().execute(stmt):
        out.setdefault(uid, []).append(code)
    return out


def get_by_code(code):
    return get_session().scalar(select(Cours).where(Cours.code == code))


def create(code, intitule, annee):
    c = Cours(code=code, intitule=intitule, annee_academique=annee)
    get_session().add(c)
    get_session().flush()
    return c


def update(c, code, intitule, annee):
    c.code, c.intitule, c.annee_academique = code, intitule, annee
    get_session().flush()


def unassign(user_id, cours_id):
    stmt = select(Affectation).where(Affectation.utilisateur_id == user_id, Affectation.cours_id == cours_id)
    row = get_session().scalar(stmt)
    if row:
        get_session().delete(row)
        get_session().flush()


def user_ids(cours_id):
    return list(get_session().scalars(select(Affectation.utilisateur_id).where(Affectation.cours_id == cours_id)))
