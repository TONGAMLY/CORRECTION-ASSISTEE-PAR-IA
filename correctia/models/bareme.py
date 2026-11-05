"""Questions et critères du barème d'un examen : SQL uniquement."""
from sqlalchemy import delete, func, select, update

from db import get_session
from models.copie import Copie
from models.correction import CorrigeReference, CritereBareme, Exercice, Question, ReponseEtudiant


def list_questions(exam_id):
    return list(get_session().scalars(select(Question).where(Question.examen_id == exam_id).order_by(Question.numero)))


def list_exercices(exam_id):
    return list(get_session().scalars(select(Exercice).where(Exercice.examen_id == exam_id).order_by(Exercice.numero, Exercice.id)))


def get_exercice(exam_id, exercice_id):
    e = get_session().get(Exercice, exercice_id)
    return e if e and e.examen_id == exam_id else None


def add_exercice(exam_id, titre, consigne=None, points=None):
    numero = (get_session().scalar(select(func.max(Exercice.numero)).where(Exercice.examen_id == exam_id)) or 0) + 1
    e = Exercice(examen_id=exam_id, numero=numero, titre=titre, consigne=consigne or None, points=points)
    get_session().add(e)
    get_session().flush()
    return e


def delete_exercice(e):
    """Supprime l'exercice et toutes ses questions (barème et corrigé compris)."""
    s = get_session()
    ids = select(Question.id).where(Question.exercice_id == e.id)
    s.execute(delete(CritereBareme).where(CritereBareme.question_id.in_(ids)))
    s.execute(delete(CorrigeReference).where(CorrigeReference.question_id.in_(ids)))
    s.execute(delete(Question).where(Question.exercice_id == e.id))
    s.delete(e)
    s.flush()


def questions_of(exercice_id):
    return list(get_session().scalars(select(Question).where(Question.exercice_id == exercice_id).order_by(Question.numero)))


def criteres_by_question(exam_id):
    stmt = (select(CritereBareme).join(Question, Question.id == CritereBareme.question_id)
            .where(Question.examen_id == exam_id).order_by(CritereBareme.question_id, CritereBareme.ordre, CritereBareme.id))
    out = {}
    for c in get_session().scalars(stmt):
        out.setdefault(c.question_id, []).append(c)
    return out


def get_question(exam_id, question_id):
    q = get_session().get(Question, question_id)
    return q if q and q.examen_id == exam_id else None


def get_critere(question_id, critere_id):
    c = get_session().get(CritereBareme, critere_id)
    return c if c and c.question_id == question_id else None


def next_numero(exam_id):
    return (get_session().scalar(select(func.max(Question.numero)).where(Question.examen_id == exam_id)) or 0) + 1


def add_question(exam_id, numero, enonce, type_q, origine="MANUELLE", a_verifier=False, exercice_id=None, reference=None):
    q = Question(examen_id=exam_id, exercice_id=exercice_id, numero=numero, reference=reference, enonce=enonce, type=type_q,
                 origine=origine, a_verifier=a_verifier)
    get_session().add(q)
    get_session().flush()
    return q


def add_critere(question_id, libelle, points):
    ordre = (get_session().scalar(select(func.max(CritereBareme.ordre)).where(CritereBareme.question_id == question_id)) or 0) + 1
    c = CritereBareme(question_id=question_id, libelle=libelle, points=points, ordre=ordre)
    get_session().add(c)
    get_session().flush()
    return c


def delete_critere(c):
    get_session().delete(c)
    get_session().flush()


def delete_question(q):
    s = get_session()
    s.execute(delete(CritereBareme).where(CritereBareme.question_id == q.id))
    s.execute(delete(CorrigeReference).where(CorrigeReference.question_id == q.id))
    s.delete(q)
    s.flush()


def delete_all(exam_id):
    s = get_session()
    ids = select(Question.id).where(Question.examen_id == exam_id)
    s.execute(delete(CritereBareme).where(CritereBareme.question_id.in_(ids)))
    s.execute(delete(CorrigeReference).where(CorrigeReference.question_id.in_(ids)))
    s.execute(delete(Question).where(Question.examen_id == exam_id))
    s.execute(delete(Exercice).where(Exercice.examen_id == exam_id))
    s.flush()


def renumber(exam_id):
    """Exercices 1..k puis questions 1..n sans trous, dans l'ordre (exercice, rang). Deux passes : la contrainte
    UNIQUE (examen_id, numero) interdit les doublons, même temporaires."""
    s = get_session()
    for i, e in enumerate(list_exercices(exam_id), 1):
        e.numero = i
    rang = {e.id: e.numero for e in list_exercices(exam_id)}
    qs = sorted(list_questions(exam_id), key=lambda q: (rang.get(q.exercice_id, 10 ** 6), q.numero, q.id))
    if all(q.numero == i for i, q in enumerate(qs, 1)):
        s.flush()
        return
    for q in qs:
        q.numero += 1_000_000
    s.flush()
    for i, q in enumerate(qs, 1):
        q.numero = i
    s.flush()


def has_responses(exam_id):
    stmt = (select(func.count(ReponseEtudiant.id)).join(Copie, Copie.id == ReponseEtudiant.copie_id)
            .where(Copie.examen_id == exam_id))
    return (get_session().scalar(stmt) or 0) > 0


def corriges_by_question(exam_id):
    stmt = (select(CorrigeReference).join(Question, Question.id == CorrigeReference.question_id).where(Question.examen_id == exam_id))
    return {c.question_id: c for c in get_session().scalars(stmt)}


def save_corrige(question_id, attendu, cles, consignes):
    """Crée, met à jour ou supprime (si les trois champs sont vides) le corrigé saisi par l'enseignant."""
    s = get_session()
    row = s.scalar(select(CorrigeReference).where(CorrigeReference.question_id == question_id))
    if not (attendu or cles or consignes):
        if row:
            s.delete(row)
    elif row:
        row.reponse_attendue, row.elements_cles, row.consignes_ia, row.source = attendu, cles, consignes, "ENSEIGNANT"
    else:
        s.add(CorrigeReference(question_id=question_id, reponse_attendue=attendu, elements_cles=cles,
                               consignes_ia=consignes, source="ENSEIGNANT"))
    s.flush()
