"""Notes par critère, évaluations de l'IA et statuts de correction : SQL uniquement."""
from sqlalchemy import func, select

from db import get_session
from models.copie import Copie
from models.correction import (CorrigeReference, CritereBareme, EvaluationIA, NoteCritere, Question, ReponseEtudiant,
                               VersionNote)

LUES = ("OCR_TERMINE", "CORRIGE", "EN_RECORRECTION")      # copies dont la lecture est terminée et qui ne sont pas publiées/validées


def get_reponse(reponse_id):
    return get_session().get(ReponseEtudiant, reponse_id)


def get_copie(copie_id):
    return get_session().get(Copie, copie_id)


def get_question(question_id):
    return get_session().get(Question, question_id)


def answer_ids(exam_id, copie_id=None, seulement_non_corrigees=True):
    """Réponses à corriger, copie par copie puis dans l'ordre des questions. Les réponses déjà validées ne sont jamais reprises."""
    stmt = (select(ReponseEtudiant.id).join(Copie, Copie.id == ReponseEtudiant.copie_id)
            .join(Question, Question.id == ReponseEtudiant.question_id)
            .where(Copie.examen_id == exam_id, Copie.statut.in_(LUES + ("VALIDE",)),
                   ReponseEtudiant.statut_correction != "VALIDEE")
            .order_by(Copie.id, Question.numero))
    if copie_id is not None:
        stmt = stmt.where(Copie.id == copie_id)
    if seulement_non_corrigees:
        stmt = stmt.where(ReponseEtudiant.statut_correction == "NON_CORRIGEE")
    return list(get_session().scalars(stmt))


def criteres_of(question_id):
    return list(get_session().scalars(select(CritereBareme).where(CritereBareme.question_id == question_id)
                                      .order_by(CritereBareme.ordre, CritereBareme.id)))


def corrige_of(question_id):
    return get_session().scalar(select(CorrigeReference).where(CorrigeReference.question_id == question_id))


def notes_of(reponse_id):
    """{critere_id: NoteCritere}"""
    return {n.critere_id: n for n in get_session().scalars(select(NoteCritere).where(NoteCritere.reponse_id == reponse_id))}


def corrections_validees(question_id, exclure_reponse_id=None):
    """Réponses DÉJÀ VALIDÉES par l'enseignant pour cette question : [(texte, [(critere_id, points_finaux, commentaire)])].
    Aucune donnée d'identité n'est lue ici : ni copie, ni étudiant, seulement le texte de la réponse et les notes."""
    s = get_session()
    stmt = select(ReponseEtudiant).where(ReponseEtudiant.question_id == question_id, ReponseEtudiant.statut_correction == "VALIDEE")
    if exclure_reponse_id is not None:
        stmt = stmt.where(ReponseEtudiant.id != exclure_reponse_id)
    nb_criteres = len(criteres_of(question_id))
    out = []
    for r in s.scalars(stmt.order_by(ReponseEtudiant.id)):
        texte = (r.texte_corrige if r.texte_corrige is not None else r.texte_ocr_original or "").strip()
        notes = [(n.critere_id, n.points_finaux, (n.commentaire_enseignant or n.commentaire_ia or "").strip())
                 for n in notes_of(r.id).values() if n.points_finaux is not None]
        if texte and nb_criteres and len(notes) == nb_criteres:
            out.append((texte, notes))
    return out


def clear_evaluations(reponse_id):
    """Repart de zéro pour une réponse (UNIQUE(reponse_id, tentative))."""
    from sqlalchemy import delete, update
    s = get_session()
    ids = select(EvaluationIA.id).where(EvaluationIA.reponse_id == reponse_id)
    s.execute(update(NoteCritere).where(NoteCritere.evaluation_id.in_(ids)).values(evaluation_id=None))
    s.execute(delete(EvaluationIA).where(EvaluationIA.reponse_id == reponse_id))
    s.flush()


def add_evaluation(reponse_id, tentative, prompt, brute, justification, modele, version, valide, erreur):
    e = EvaluationIA(reponse_id=reponse_id, tentative=tentative, prompt=prompt, reponse_brute=brute, justification=justification,
                     modele=modele, version_prompt=version, json_valide=1 if valide else 0, erreur=erreur)
    get_session().add(e)
    get_session().flush()
    return e


def last_evaluation(reponse_id, valide=True):
    stmt = select(EvaluationIA).where(EvaluationIA.reponse_id == reponse_id)
    if valide:
        stmt = stmt.where(EvaluationIA.json_valide == 1)
    return get_session().scalar(stmt.order_by(EvaluationIA.tentative.desc()))


def put_ia_note(reponse_id, critere_id, evaluation_id, points, commentaire):
    """Enregistre la proposition de l'IA ; les corrections de l'enseignant sont effacées (nouvelle proposition)."""
    n = notes_of(reponse_id).get(critere_id)
    if n is None:
        n = NoteCritere(reponse_id=reponse_id, critere_id=critere_id)
        get_session().add(n)
    n.evaluation_id, n.points_proposes, n.commentaire_ia = evaluation_id, points, commentaire
    n.points_finaux, n.commentaire_enseignant = None, None
    get_session().flush()
    return n


def add_version(note_id, ancienne, nouvelle, user_id, motif=None):
    get_session().add(VersionNote(note_critere_id=note_id, ancienne_valeur=ancienne, nouvelle_valeur=nouvelle,
                                  modifie_par_id=user_id, motif=motif))


def status_counts(copie_id):
    """{statut_correction: nombre} des réponses d'une copie."""
    stmt = (select(ReponseEtudiant.statut_correction, func.count(ReponseEtudiant.id))
            .where(ReponseEtudiant.copie_id == copie_id).group_by(ReponseEtudiant.statut_correction))
    return {st: n for st, n in get_session().execute(stmt)}


def reponses_of_copie(copie_id):
    return list(get_session().scalars(select(ReponseEtudiant).where(ReponseEtudiant.copie_id == copie_id)))


def questions_without_corrige(exam_id):
    """Questions de l'examen sans réponse attendue, dans l'ordre."""
    stmt = (select(Question).outerjoin(CorrigeReference, CorrigeReference.question_id == Question.id)
            .where(Question.examen_id == exam_id,
                   (CorrigeReference.id.is_(None)) | (func.coalesce(func.trim(CorrigeReference.reponse_attendue), "") == ""))
            .order_by(Question.numero))
    return list(get_session().scalars(stmt))


def save_corrige_ia(question_id, attendu, cles, consignes_si_vides):
    """Enregistre un corrigé proposé par l'IA (source « IA »). Les consignes de l'enseignant sont conservées."""
    from models.correction import CorrigeReference as C
    s = get_session()
    row = corrige_of(question_id)
    if row is None:
        row = C(question_id=question_id, consignes_ia=consignes_si_vides or None)
        s.add(row)
    row.reponse_attendue, row.elements_cles, row.source = attendu, cles, "IA"
    s.flush()
    return row
