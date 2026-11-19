"""Table `examen` : SQL uniquement. `chemin_epreuve` = chemin RELATIF (dans UPLOAD_DIR) du PDF de l'épreuve."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import ForeignKey, Numeric, String, Text, select
from sqlalchemy.orm import Mapped, mapped_column

from db import get_session
from models.base import Base, maintenant
from models.cours import Cours
from models.type_examen import TypeExamen


class Examen(Base):
    __tablename__ = "examen"

    id: Mapped[int] = mapped_column(primary_key=True)
    cours_id: Mapped[int] = mapped_column(ForeignKey("cours.id"))
    enseignant_id: Mapped[int] = mapped_column(ForeignKey("utilisateur.id"))
    type_examen_id: Mapped[int] = mapped_column(ForeignKey("type_examen.id"))
    titre: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)
    chemin_epreuve: Mapped[str | None] = mapped_column(String(500))
    date_examen: Mapped[datetime | None] = mapped_column()
    statut: Mapped[str] = mapped_column(String(20), default="BROUILLON")
    anonyme: Mapped[bool] = mapped_column(default=False)
    type_session: Mapped[str | None] = mapped_column(String(20), default="NORMALE")  # None = type d'examen sans session (CC…)
    note_sur: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=20)
    date_creation: Mapped[datetime] = mapped_column(default=maintenant)
    date_publication: Mapped[datetime | None] = mapped_column()


def create(**champs):
    """Ajoute l'examen (flush sans commit : le service décide de valider)."""
    ex = Examen(**champs)
    session = get_session()
    session.add(ex)
    session.flush()
    return ex


def _base_query():
    return (select(Examen, TypeExamen.libelle, Cours.code, Cours.intitule)
            .join(TypeExamen, TypeExamen.id == Examen.type_examen_id)
            .join(Cours, Cours.id == Examen.cours_id))


def list_by_teacher(teacher_id):
    """[(Examen, libellé du type, code du cours, intitulé du cours)], récents d'abord."""
    stmt = _base_query().where(Examen.enseignant_id == teacher_id).order_by(Examen.date_creation.desc(), Examen.id.desc())
    return get_session().execute(stmt).all()


def get_for_teacher(exam_id, teacher_id):
    """Même forme qu'une ligne de list_by_teacher, ou None (aussi si l'examen appartient à un autre enseignant)."""
    stmt = _base_query().where(Examen.id == exam_id, Examen.enseignant_id == teacher_id)
    return get_session().execute(stmt).first()


def get_owned(exam_id, teacher_id):
    """L'entité Examen (modifiable) si elle appartient à cet enseignant, sinon None."""
    ex = get_session().get(Examen, exam_id)
    return ex if ex and ex.enseignant_id == teacher_id else None


def count_by_status():
    """{statut: nombre} pour tous les examens."""
    from sqlalchemy import func
    return dict(get_session().execute(select(Examen.statut, func.count(Examen.id)).group_by(Examen.statut)).all())
