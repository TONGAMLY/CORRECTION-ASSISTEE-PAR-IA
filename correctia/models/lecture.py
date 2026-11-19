"""Pages lues et réponses découpées par question : SQL uniquement."""
from sqlalchemy import delete, select

from db import get_session
from models.copie import PageCopie
from models.correction import Question, ReponseEtudiant, delete_grades


def reset_copy(copie_id):
    """Efface lecture précédente (réponses puis pages) avant une relecture."""
    s = get_session()
    delete_grades(copie_id)
    s.execute(delete(ReponseEtudiant).where(ReponseEtudiant.copie_id == copie_id))
    s.execute(delete(PageCopie).where(PageCopie.copie_id == copie_id))
    s.flush()


def add_reponse(copie_id, question_id, page_id, zone, texte, confiance, statut_ocr):
    x, y, w, h = zone if zone else (None, None, None, None)
    r = ReponseEtudiant(copie_id=copie_id, question_id=question_id, page_id=page_id, zone_x=x, zone_y=y, zone_largeur=w,
                        zone_hauteur=h, texte_ocr_original=texte, confiance_ocr=confiance, statut_ocr=statut_ocr)
    get_session().add(r)
    get_session().flush()
    return r


def reponses_with_questions(copie_id):
    """[(ReponseEtudiant, Question)] dans l'ordre des questions."""
    stmt = (select(ReponseEtudiant, Question).join(Question, Question.id == ReponseEtudiant.question_id)
            .where(ReponseEtudiant.copie_id == copie_id).order_by(Question.numero))
    return get_session().execute(stmt).all()


def get_reponse(copie_id, question_id):
    return get_session().scalar(select(ReponseEtudiant).where(ReponseEtudiant.copie_id == copie_id,
                                                              ReponseEtudiant.question_id == question_id))
