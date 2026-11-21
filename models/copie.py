"""Tables `lot_import`, `copie`, `correspondance_anonyme` : SQL uniquement."""
from datetime import datetime

from decimal import Decimal

from sqlalchemy import ForeignKey, Numeric, String, Text, UniqueConstraint, case, func, select
from sqlalchemy.orm import Mapped, mapped_column

from db import get_session
from models.base import Base, maintenant
from models.examen import Examen


class LotImport(Base):
    __tablename__ = "lot_import"

    id: Mapped[int] = mapped_column(primary_key=True)
    examen_id: Mapped[int] = mapped_column(ForeignKey("examen.id"))
    importe_par_id: Mapped[int] = mapped_column(ForeignKey("utilisateur.id"))
    statut: Mapped[str] = mapped_column(String(20), default="EN_COURS")
    nb_copies: Mapped[int] = mapped_column(default=0)
    nb_traitees: Mapped[int] = mapped_column(default=0)
    nb_erreurs: Mapped[int] = mapped_column(default=0)
    etape: Mapped[str | None] = mapped_column(String(100))
    resume: Mapped[str | None] = mapped_column(Text)
    date_import: Mapped[datetime] = mapped_column(default=maintenant)
    date_fin: Mapped[datetime | None] = mapped_column()


class Copie(Base):
    __tablename__ = "copie"
    __table_args__ = (UniqueConstraint("examen_id", "etudiant_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    examen_id: Mapped[int] = mapped_column(ForeignKey("examen.id"))
    lot_id: Mapped[int] = mapped_column(ForeignKey("lot_import.id"))
    etudiant_id: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    mode_identification: Mapped[str | None] = mapped_column(String(20))
    identifiant_anonyme: Mapped[str | None] = mapped_column(String(50), unique=True)
    chemin_fichier: Mapped[str] = mapped_column(String(500), unique=True)
    nom_fichier_origine: Mapped[str | None] = mapped_column(String(500))  # jamais affiché (anonymat)
    type_fichier: Mapped[str] = mapped_column(String(10))
    statut: Mapped[str] = mapped_column(String(20), default="IMPORTE")
    message_erreur: Mapped[str | None] = mapped_column(Text)
    date_import: Mapped[datetime] = mapped_column(default=maintenant)
    date_publication: Mapped[datetime | None] = mapped_column()


class PageCopie(Base):
    """Une page d'une copie. `image_masquee_chemin` : version montrée à l'enseignant si l'examen est anonyme."""
    __tablename__ = "page_copie"
    __table_args__ = (UniqueConstraint("copie_id", "numero"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    copie_id: Mapped[int] = mapped_column(ForeignKey("copie.id", ondelete="CASCADE"))
    numero: Mapped[int] = mapped_column()
    image_chemin: Mapped[str] = mapped_column(String(500))
    image_masquee_chemin: Mapped[str | None] = mapped_column(String(500))
    texte_brut: Mapped[str | None] = mapped_column(Text)
    confiance_moyenne: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))


class CorrespondanceAnonyme(Base):
    """Table sensible : lien « copie anonyme -> étudiant » d'un examen anonyme."""
    __tablename__ = "correspondance_anonyme"

    id: Mapped[int] = mapped_column(primary_key=True)
    copie_id: Mapped[int] = mapped_column(ForeignKey("copie.id"), unique=True)
    etudiant_id: Mapped[int] = mapped_column(ForeignKey("utilisateur.id"))
    date_creation: Mapped[datetime] = mapped_column(default=maintenant)


def create_lot(examen_id, user_id):
    lot = LotImport(examen_id=examen_id, importe_par_id=user_id)
    get_session().add(lot)
    get_session().flush()
    return lot


def create_copie(**champs):
    c = Copie(**champs)
    get_session().add(c)
    get_session().flush()
    return c


def get_lot(lot_id):
    return get_session().get(LotImport, lot_id)


def get_copie(copie_id):
    return get_session().get(Copie, copie_id)


def code_exists(code):
    return get_session().scalar(select(Copie.id).where(Copie.identifiant_anonyme == code)) is not None


def by_code(code, teacher_id):
    """Copie d'un examen de CET enseignant (sinon None) : empêche de lire la copie d'un collègue."""
    stmt = (select(Copie).join(Examen, Examen.id == Copie.examen_id)
            .where(Copie.identifiant_anonyme == code, Examen.enseignant_id == teacher_id))
    return get_session().scalar(stmt)


def list_by_exam(exam_id):
    return list(get_session().scalars(select(Copie).where(Copie.examen_id == exam_id).order_by(Copie.id)))


def exam_totals(teacher_id):
    """{examen_id: (nb_copies, nb_validées_ou_publiées)}"""
    done = func.sum(case((Copie.statut.in_(("VALIDE", "PUBLIE")), 1), else_=0))
    stmt = (select(Copie.examen_id, func.count(Copie.id), done).join(Examen, Examen.id == Copie.examen_id)
            .where(Examen.enseignant_id == teacher_id).group_by(Copie.examen_id))
    return {r[0]: (r[1], int(r[2] or 0)) for r in get_session().execute(stmt)}


def correspondance(copie_id):
    return get_session().scalar(select(CorrespondanceAnonyme).where(CorrespondanceAnonyme.copie_id == copie_id))


def add_correspondance(copie_id, etudiant_id):
    row = correspondance(copie_id)
    if row:
        row.etudiant_id = etudiant_id
    else:
        get_session().add(CorrespondanceAnonyme(copie_id=copie_id, etudiant_id=etudiant_id))
    get_session().flush()


def identified_student_ids(exam_id):
    """Étudiants déjà associés à une copie de l'examen (directement ou via la correspondance anonyme)."""
    direct = select(Copie.etudiant_id).where(Copie.examen_id == exam_id, Copie.etudiant_id.is_not(None))
    via = (select(CorrespondanceAnonyme.etudiant_id).join(Copie, Copie.id == CorrespondanceAnonyme.copie_id)
           .where(Copie.examen_id == exam_id))
    return set(get_session().scalars(direct)) | set(get_session().scalars(via))


def status_counts(teacher_id):
    """{examen_id: {statut: nombre}} pour tous les examens de l'enseignant."""
    stmt = (select(Copie.examen_id, Copie.statut, func.count(Copie.id)).join(Examen, Examen.id == Copie.examen_id)
            .where(Examen.enseignant_id == teacher_id).group_by(Copie.examen_id, Copie.statut))
    out = {}
    for ex_id, st, n in get_session().execute(stmt):
        out.setdefault(ex_id, {})[st] = n
    return out


def files_of_exam(exam_id):
    """Tous les fichiers de l'examen : copies déposées + images de pages générées (originales et masquées)."""
    s = get_session()
    out = list(s.scalars(select(Copie.chemin_fichier).where(Copie.examen_id == exam_id)))
    pages = s.execute(select(PageCopie.image_chemin, PageCopie.image_masquee_chemin).join(Copie, Copie.id == PageCopie.copie_id)
                      .where(Copie.examen_id == exam_id)).all()
    for img, masquee in pages:
        out += [x for x in (img, masquee) if x]
    return list(dict.fromkeys(out))


def update_lot(lot, **champs):
    for k, v in champs.items():
        setattr(lot, k, v)
    get_session().flush()


def pages_of(copie_id):
    return list(get_session().scalars(select(PageCopie).where(PageCopie.copie_id == copie_id).order_by(PageCopie.numero)))


def get_page(copie_id, numero):
    return get_session().scalar(select(PageCopie).where(PageCopie.copie_id == copie_id, PageCopie.numero == numero))


def add_page(copie_id, numero, image_chemin, masquee, texte, confiance):
    p = PageCopie(copie_id=copie_id, numero=numero, image_chemin=image_chemin, image_masquee_chemin=masquee,
                  texte_brut=texte, confiance_moyenne=confiance)
    get_session().add(p)
    get_session().flush()
    return p


def codes_of_exam(exam_id):
    return list(get_session().scalars(select(Copie.identifiant_anonyme).where(Copie.examen_id == exam_id).order_by(Copie.id)))


def pending_ids(exam_id):
    """Copies à (re)lire : importées ou en erreur."""
    return list(get_session().scalars(select(Copie.id).where(Copie.examen_id == exam_id, Copie.statut.in_(("IMPORTE", "ERREUR")))))


def files_of_copie(copie_id):
    """Fichier déposé + images de pages (originales et masquées) d'une copie."""
    s = get_session()
    c = s.get(Copie, copie_id)
    out = [c.chemin_fichier] if c else []
    for p in pages_of(copie_id):
        out += [x for x in (p.image_chemin, p.image_masquee_chemin) if x]
    return list(dict.fromkeys(out))


def count_by_status():
    """{statut: nombre} pour toutes les copies."""
    return dict(get_session().execute(select(Copie.statut, func.count(Copie.id)).group_by(Copie.statut)).all())


def a_purger(avant, publiees_seulement=True):
    """Copies dont la date de référence (publication, sinon import) est antérieure à `avant`. Par défaut seulement celles d'un examen PUBLIÉ :
    une copie d'un examen en cours de correction ne doit jamais disparaître parce qu'elle est ancienne."""
    ref = func.coalesce(Copie.date_publication, Copie.date_import)
    stmt = select(Copie).join(Examen, Examen.id == Copie.examen_id).where(ref < avant)
    if publiees_seulement:
        stmt = stmt.where(Examen.statut == "PUBLIE")
    return list(get_session().scalars(stmt.order_by(Copie.id)))
