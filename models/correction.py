"""Questions, barème, réponses, notes, recorrections, rapports : SQL uniquement.

Les valeurs (statuts, notes) sont produites par les modules OCR/IA et par la validation de l'enseignant ;
ce fichier ne contient que ce qu'il faut pour les lire et pour appliquer les décisions de l'enseignant."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import ForeignKey, Numeric, String, Text, case, delete, func, select
from sqlalchemy.orm import Mapped, mapped_column

from db import get_session
from models.base import Base, maintenant
from models.copie import Copie
from models.examen import Examen


class Exercice(Base):
    """Un exercice (ou une partie) de l'épreuve : regroupe ses questions et leur énoncé commun (contexte, données)."""
    __tablename__ = "exercice"

    id: Mapped[int] = mapped_column(primary_key=True)
    examen_id: Mapped[int] = mapped_column(ForeignKey("examen.id"))
    numero: Mapped[int] = mapped_column()                      # ordre dans l'épreuve (1, 2, 3…)
    titre: Mapped[str] = mapped_column(String(255), default="")
    consigne: Mapped[str | None] = mapped_column(Text)         # énoncé commun aux questions de l'exercice
    points: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))   # barème annoncé sur le sujet (contrôle de cohérence)


class Question(Base):
    __tablename__ = "question"

    id: Mapped[int] = mapped_column(primary_key=True)
    examen_id: Mapped[int] = mapped_column(ForeignKey("examen.id"))
    exercice_id: Mapped[int | None] = mapped_column(ForeignKey("exercice.id"))
    numero: Mapped[int] = mapped_column()                      # rang dans tout l'examen (clé interne, 1..n)
    reference: Mapped[str | None] = mapped_column(String(20))  # numéro imprimé dans l'exercice : « 1 », « 2.a », « 1.2 »
    enonce: Mapped[str] = mapped_column(Text)
    type: Mapped[str] = mapped_column(String(20))
    origine: Mapped[str] = mapped_column(String(20), default="MANUELLE")
    a_verifier: Mapped[bool] = mapped_column(default=False)


class CritereBareme(Base):
    __tablename__ = "critere_bareme"

    id: Mapped[int] = mapped_column(primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("question.id"))
    libelle: Mapped[str] = mapped_column(Text)
    points: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    ordre: Mapped[int] = mapped_column(default=1)


class CorrigeReference(Base):
    __tablename__ = "corrige_reference"

    id: Mapped[int] = mapped_column(primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("question.id", ondelete="CASCADE"), unique=True)
    reponse_attendue: Mapped[str | None] = mapped_column(Text)
    elements_cles: Mapped[str | None] = mapped_column(Text)
    consignes_ia: Mapped[str | None] = mapped_column(Text)
    variantes_acceptees: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(20), default="ENSEIGNANT")


class ReponseEtudiant(Base):
    __tablename__ = "reponse_etudiant"

    id: Mapped[int] = mapped_column(primary_key=True)
    copie_id: Mapped[int] = mapped_column(ForeignKey("copie.id"))
    question_id: Mapped[int] = mapped_column(ForeignKey("question.id"))
    page_id: Mapped[int | None] = mapped_column(ForeignKey("page_copie.id", ondelete="SET NULL"))
    # zone de la réponse sur la page, en millièmes de la largeur/hauteur (indépendant de la résolution)
    zone_x: Mapped[int | None] = mapped_column()
    zone_y: Mapped[int | None] = mapped_column()
    zone_largeur: Mapped[int | None] = mapped_column()
    zone_hauteur: Mapped[int | None] = mapped_column()
    texte_ocr_original: Mapped[str] = mapped_column(Text, default="")
    texte_corrige: Mapped[str | None] = mapped_column(Text)
    confiance_ocr: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    statut_ocr: Mapped[str] = mapped_column(String(20), default="LU")
    statut_correction: Mapped[str] = mapped_column(String(20), default="NON_CORRIGEE")
    source_note: Mapped[str | None] = mapped_column(String(20))
    motif_rejet: Mapped[str | None] = mapped_column(Text)
    valide_par_id: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    date_validation: Mapped[datetime | None] = mapped_column()


class EvaluationIA(Base):
    """Un appel à l'IA pour noter une réponse (jusqu'à 3 tentatives)."""
    __tablename__ = "evaluation_ia"

    id: Mapped[int] = mapped_column(primary_key=True)
    reponse_id: Mapped[int] = mapped_column(ForeignKey("reponse_etudiant.id", ondelete="CASCADE"))
    tentative: Mapped[int] = mapped_column(default=1)
    prompt: Mapped[str] = mapped_column(Text)
    reponse_brute: Mapped[str | None] = mapped_column(Text)
    justification: Mapped[str | None] = mapped_column(Text)
    modele: Mapped[str] = mapped_column(String(100))
    version_prompt: Mapped[str] = mapped_column(String(50))
    json_valide: Mapped[int] = mapped_column(default=0)
    erreur: Mapped[str | None] = mapped_column(Text)
    date_evaluation: Mapped[datetime] = mapped_column(default=maintenant)


class NoteCritere(Base):
    __tablename__ = "note_critere"

    id: Mapped[int] = mapped_column(primary_key=True)
    reponse_id: Mapped[int] = mapped_column(ForeignKey("reponse_etudiant.id"))
    critere_id: Mapped[int] = mapped_column(ForeignKey("critere_bareme.id"))
    points_proposes: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    points_finaux: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    evaluation_id: Mapped[int | None] = mapped_column(ForeignKey("evaluation_ia.id", ondelete="SET NULL"))
    commentaire_ia: Mapped[str | None] = mapped_column(Text)
    commentaire_enseignant: Mapped[str | None] = mapped_column(Text)


class VersionNote(Base):
    """Historique des modifications d'une note par l'enseignant."""
    __tablename__ = "version_note"

    id: Mapped[int] = mapped_column(primary_key=True)
    note_critere_id: Mapped[int] = mapped_column(ForeignKey("note_critere.id", ondelete="CASCADE"))
    ancienne_valeur: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    nouvelle_valeur: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    modifie_par_id: Mapped[int] = mapped_column(ForeignKey("utilisateur.id"))
    motif: Mapped[str | None] = mapped_column(Text)
    date_modification: Mapped[datetime] = mapped_column(default=maintenant)


class DemandeRecorrection(Base):
    __tablename__ = "demande_recorrection"

    id: Mapped[int] = mapped_column(primary_key=True)
    copie_id: Mapped[int] = mapped_column(ForeignKey("copie.id"))
    reponse_id: Mapped[int | None] = mapped_column(ForeignKey("reponse_etudiant.id"))
    etudiant_id: Mapped[int] = mapped_column(ForeignKey("utilisateur.id"))
    motif: Mapped[str] = mapped_column(Text)
    statut: Mapped[str] = mapped_column(String(20), default="EN_ATTENTE")
    reponse_enseignant: Mapped[str | None] = mapped_column(Text)
    traite_par_id: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    date_demande: Mapped[datetime] = mapped_column(default=maintenant)
    date_traitement: Mapped[datetime | None] = mapped_column()


class RapportCorrection(Base):
    __tablename__ = "rapport_correction"

    id: Mapped[int] = mapped_column(primary_key=True)
    examen_id: Mapped[int] = mapped_column(ForeignKey("examen.id"))
    copie_id: Mapped[int | None] = mapped_column(ForeignKey("copie.id"))
    genere_par_id: Mapped[int] = mapped_column(ForeignKey("utilisateur.id"))
    format: Mapped[str] = mapped_column(String(10))
    commentaire_synthese: Mapped[str | None] = mapped_column(Text)
    chemin_fichier: Mapped[str | None] = mapped_column(String(500))
    date_generation: Mapped[datetime] = mapped_column(default=maintenant)


def _num(v):
    return float(v) if v is not None else None


def bareme_total(exam_id):
    stmt = (select(func.sum(CritereBareme.points)).join(Question, Question.id == CritereBareme.question_id)
            .where(Question.examen_id == exam_id))
    return _num(get_session().scalar(stmt)) or 0.0


def question_stats(exam_id):
    """(nb de questions, nb de questions avec au moins un critère)"""
    n = get_session().scalar(select(func.count(Question.id)).where(Question.examen_id == exam_id)) or 0
    stmt = (select(func.count(func.distinct(CritereBareme.question_id))).join(Question, Question.id == CritereBareme.question_id)
            .where(Question.examen_id == exam_id))
    return n, get_session().scalar(stmt) or 0


def copy_stats(exam_id):
    """{copie_id: {n, valid, revoir, verif, ia, fin}} : réponses et notes agrégées par copie."""
    s = get_session()
    rep = select(ReponseEtudiant.copie_id.label("cid"),
                 func.count(ReponseEtudiant.id).label("n"),
                 func.sum(case((ReponseEtudiant.statut_correction == "VALIDEE", 1), else_=0)).label("valid"),
                 func.sum(case((ReponseEtudiant.statut_correction == "A_REVOIR", 1), else_=0)).label("revoir"),
                 func.sum(case((ReponseEtudiant.statut_ocr == "A_VERIFIER", 1), else_=0)).label("verif"))
    rep = rep.join(Copie, Copie.id == ReponseEtudiant.copie_id).where(Copie.examen_id == exam_id).group_by(ReponseEtudiant.copie_id)
    out = {r.cid: {"n": r.n, "valid": int(r.valid or 0), "revoir": int(r.revoir or 0), "verif": int(r.verif or 0), "ia": None, "fin": None}
           for r in s.execute(rep)}
    notes = (select(ReponseEtudiant.copie_id, func.sum(NoteCritere.points_proposes), func.sum(NoteCritere.points_finaux))
             .join(NoteCritere, NoteCritere.reponse_id == ReponseEtudiant.id).join(Copie, Copie.id == ReponseEtudiant.copie_id)
             .where(Copie.examen_id == exam_id).group_by(ReponseEtudiant.copie_id))
    for cid, ia, fin in s.execute(notes):
        out.setdefault(cid, {"n": 0, "valid": 0, "revoir": 0, "verif": 0})
        out[cid]["ia"], out[cid]["fin"] = _num(ia), _num(fin)
    return out


def quality_stats(exam_id):
    """Indicateurs de qualité de la lecture et de l'IA sur les réponses de l'examen."""
    s = get_session()
    base = select(ReponseEtudiant).join(Copie, Copie.id == ReponseEtudiant.copie_id).where(Copie.examen_id == exam_id).subquery()
    r = base.c
    row = s.execute(select(
        func.count(r.id),
        func.sum(case((r.statut_ocr == "LU", 1), else_=0)),
        func.sum(case((r.statut_ocr == "A_VERIFIER", 1), else_=0)),
        func.sum(case((r.statut_correction == "A_REVOIR", 1), else_=0)),
        func.sum(case(((r.statut_ocr == "CORRIGE") | (r.source_note == "ENSEIGNANT"), 1), else_=0)),
        func.avg(r.confiance_ocr),
        func.sum(case((r.statut_correction == "VALIDEE", 1), else_=0)))).one()
    ecart = s.execute(select(func.avg(func.abs(NoteCritere.points_proposes - NoteCritere.points_finaux)))
                      .join(ReponseEtudiant, ReponseEtudiant.id == NoteCritere.reponse_id)
                      .join(Copie, Copie.id == ReponseEtudiant.copie_id)
                      .where(Copie.examen_id == exam_id, NoteCritere.points_proposes.is_not(None), NoteCritere.points_finaux.is_not(None))).scalar()
    return {"n": row[0] or 0, "lues": int(row[1] or 0), "a_verifier": int(row[2] or 0), "a_revoir": int(row[3] or 0),
            "manuelles": int(row[4] or 0), "confiance": _num(row[5]), "validees": int(row[6] or 0), "ecart": _num(ecart)}


def to_validate_count(teacher_id):
    """Copies d'un enseignant qui attendent sa validation (corrigées par l'IA, pas encore validées)."""
    stmt = (select(func.count(Copie.id)).join(Examen, Examen.id == Copie.examen_id)
            .where(Examen.enseignant_id == teacher_id, Copie.statut == "CORRIGE"))
    return get_session().scalar(stmt) or 0


def pending_regrades_count_teacher(teacher_id):
    stmt = (select(func.count(DemandeRecorrection.id)).join(Copie, Copie.id == DemandeRecorrection.copie_id)
            .join(Examen, Examen.id == Copie.examen_id)
            .where(Examen.enseignant_id == teacher_id, DemandeRecorrection.statut == "EN_ATTENTE"))
    return get_session().scalar(stmt) or 0


def pending_regrades_count_student(student_id):
    stmt = select(func.count(DemandeRecorrection.id)).where(DemandeRecorrection.etudiant_id == student_id,
                                                           DemandeRecorrection.statut == "EN_ATTENTE")
    return get_session().scalar(stmt) or 0


def regrade_rows(teacher_id):
    """[(demande, copie, examen, question|None, étudiant)] des examens de l'enseignant, récentes d'abord."""
    from models.utilisateur import Utilisateur
    stmt = (select(DemandeRecorrection, Copie, Examen, Question, Utilisateur)
            .join(Copie, Copie.id == DemandeRecorrection.copie_id).join(Examen, Examen.id == Copie.examen_id)
            .join(ReponseEtudiant, ReponseEtudiant.id == DemandeRecorrection.reponse_id, isouter=True)
            .join(Question, Question.id == ReponseEtudiant.question_id, isouter=True)
            .join(Utilisateur, Utilisateur.id == DemandeRecorrection.etudiant_id)
            .where(Examen.enseignant_id == teacher_id).order_by(DemandeRecorrection.date_demande.desc()))
    return get_session().execute(stmt).all()


def regrade_for_teacher(demande_id, teacher_id):
    stmt = (select(DemandeRecorrection).join(Copie, Copie.id == DemandeRecorrection.copie_id)
            .join(Examen, Examen.id == Copie.examen_id)
            .where(DemandeRecorrection.id == demande_id, Examen.enseignant_id == teacher_id))
    return get_session().scalar(stmt)


def pending_regrades_for_exam(exam_id):
    stmt = (select(func.count(DemandeRecorrection.id)).join(Copie, Copie.id == DemandeRecorrection.copie_id)
            .where(Copie.examen_id == exam_id, DemandeRecorrection.statut == "EN_ATTENTE"))
    return get_session().scalar(stmt) or 0


def delete_grades(copie_id):
    """Efface les notes et évaluations IA des réponses d'une copie (avant de supprimer ses réponses)."""
    s = get_session()
    reponses = select(ReponseEtudiant.id).where(ReponseEtudiant.copie_id == copie_id)
    notes = select(NoteCritere.id).where(NoteCritere.reponse_id.in_(reponses))
    s.execute(delete(VersionNote).where(VersionNote.note_critere_id.in_(notes)))
    s.execute(delete(NoteCritere).where(NoteCritere.reponse_id.in_(reponses)))
    s.execute(delete(EvaluationIA).where(EvaluationIA.reponse_id.in_(reponses)))


def rapports_de_copie(copie_id):
    """Chemins des rapports PDF/Excel générés pour cette copie (à supprimer du disque avec elle)."""
    return [p for p in get_session().scalars(select(RapportCorrection.chemin_fichier).where(RapportCorrection.copie_id == copie_id)) if p]


def delete_copie_data(copie_id):
    """Supprime UNE copie et ce qui en dépend (recorrections, notes, réponses, pages, correspondance anonyme)."""
    from models.copie import CorrespondanceAnonyme, PageCopie
    s = get_session()
    reponses = select(ReponseEtudiant.id).where(ReponseEtudiant.copie_id == copie_id)
    s.execute(delete(DemandeRecorrection).where(DemandeRecorrection.copie_id == copie_id))
    s.execute(delete(RapportCorrection).where(RapportCorrection.copie_id == copie_id))
    notes = select(NoteCritere.id).where(NoteCritere.reponse_id.in_(reponses))
    s.execute(delete(VersionNote).where(VersionNote.note_critere_id.in_(notes)))
    s.execute(delete(NoteCritere).where(NoteCritere.reponse_id.in_(reponses)))
    s.execute(delete(EvaluationIA).where(EvaluationIA.reponse_id.in_(reponses)))
    s.execute(delete(ReponseEtudiant).where(ReponseEtudiant.copie_id == copie_id))
    s.execute(delete(PageCopie).where(PageCopie.copie_id == copie_id))
    s.execute(delete(CorrespondanceAnonyme).where(CorrespondanceAnonyme.copie_id == copie_id))
    s.execute(delete(Copie).where(Copie.id == copie_id))


def delete_exam_data(exam_id):
    """Supprime TOUT ce qui dépend de l'examen, dans l'ordre imposé par les clés étrangères.
    Les réponses, notes et pages des copies partent avec elles (ON DELETE CASCADE côté MySQL)."""
    from models.copie import LotImport
    from models.travail import TravailIA
    s = get_session()
    s.execute(delete(TravailIA).where(TravailIA.examen_id == exam_id))
    copies = select(Copie.id).where(Copie.examen_id == exam_id)
    reponses = select(ReponseEtudiant.id).where(ReponseEtudiant.copie_id.in_(copies))
    s.execute(delete(DemandeRecorrection).where(DemandeRecorrection.copie_id.in_(copies)))
    s.execute(delete(RapportCorrection).where(RapportCorrection.examen_id == exam_id))
    notes = select(NoteCritere.id).where(NoteCritere.reponse_id.in_(reponses))
    s.execute(delete(VersionNote).where(VersionNote.note_critere_id.in_(notes)))
    s.execute(delete(NoteCritere).where(NoteCritere.reponse_id.in_(reponses)))
    s.execute(delete(EvaluationIA).where(EvaluationIA.reponse_id.in_(reponses)))
    s.execute(delete(ReponseEtudiant).where(ReponseEtudiant.copie_id.in_(copies)))
    from models.copie import CorrespondanceAnonyme, PageCopie
    s.execute(delete(PageCopie).where(PageCopie.copie_id.in_(copies)))
    s.execute(delete(CorrespondanceAnonyme).where(CorrespondanceAnonyme.copie_id.in_(copies)))
    s.execute(delete(Copie).where(Copie.examen_id == exam_id))
    s.execute(delete(LotImport).where(LotImport.examen_id == exam_id))
    crit = select(Question.id).where(Question.examen_id == exam_id)
    s.execute(delete(CritereBareme).where(CritereBareme.question_id.in_(crit)))
    s.execute(delete(CorrigeReference).where(CorrigeReference.question_id.in_(crit)))
    s.execute(delete(Question).where(Question.examen_id == exam_id))
    s.execute(delete(Exercice).where(Exercice.examen_id == exam_id))
    s.execute(delete(Examen).where(Examen.id == exam_id))
