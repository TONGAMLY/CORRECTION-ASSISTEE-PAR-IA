"""Requêtes de l'espace étudiant : copies publiées, réponses notées, demandes de recorrection. SQL uniquement."""
from sqlalchemy import select

from db import get_session
from models.copie import Copie
from models.correction import DemandeRecorrection, Question, ReponseEtudiant
from models.cours import Cours
from models.examen import Examen

VISIBLES = ("PUBLIE", "EN_RECORRECTION")      # une copie en recorrection reste consultable avec sa note actuelle


def _published():
    return (select(Copie, Examen, Cours).join(Examen, Examen.id == Copie.examen_id).join(Cours, Cours.id == Examen.cours_id)
            .where(Examen.statut == "PUBLIE", Copie.statut.in_(VISIBLES)))


def published_copies(student_id):
    """[(Copie, Examen, Cours)] des résultats publiés de cet étudiant, récents d'abord."""
    stmt = _published().where(Copie.etudiant_id == student_id).order_by(Examen.date_publication.desc(), Examen.id.desc())
    return get_session().execute(stmt).all()


def published_copy(student_id, exam_id):
    stmt = _published().where(Copie.etudiant_id == student_id, Examen.id == exam_id)
    return get_session().execute(stmt).first()


def pending_response_ids(copie_id):
    """Réponses de la copie qui ont déjà une demande de recorrection en attente."""
    stmt = select(DemandeRecorrection.reponse_id).where(DemandeRecorrection.copie_id == copie_id, DemandeRecorrection.statut == "EN_ATTENTE")
    return {r for r in get_session().scalars(stmt) if r is not None}


def add_regrade(copie_id, reponse_id, student_id, motif):
    d = DemandeRecorrection(copie_id=copie_id, reponse_id=reponse_id, etudiant_id=student_id, motif=motif)
    get_session().add(d)
    get_session().flush()
    return d


def student_regrades(student_id):
    """[(demande, examen, question|None)] récentes d'abord."""
    stmt = (select(DemandeRecorrection, Examen, Question).join(Copie, Copie.id == DemandeRecorrection.copie_id)
            .join(Examen, Examen.id == Copie.examen_id)
            .join(ReponseEtudiant, ReponseEtudiant.id == DemandeRecorrection.reponse_id, isouter=True)
            .join(Question, Question.id == ReponseEtudiant.question_id, isouter=True)
            .where(DemandeRecorrection.etudiant_id == student_id).order_by(DemandeRecorrection.date_demande.desc()))
    return get_session().execute(stmt).all()
