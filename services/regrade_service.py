"""Demandes de recorrection reçues par l'enseignant. Aucun SQL ici."""
from sqlalchemy.exc import SQLAlchemyError

import db
from models import copie, correction
from models.base import maintenant
from services import dates, journal_service


def _question_label(q):
    """« Exercice 2 · question 3 » (ou « Question 3 » pour une question hors exercice)."""
    from services import question_service
    e = db.get_session().get(correction.Exercice, q.exercice_id) if q.exercice_id else None
    return question_service.label(e.numero if e else None, q.reference or q.numero)


def _row(r, anonyme_ids):
    d, c, ex, q, etu = r
    return {"id": d.id, "statut": d.statut, "copie": c.identifiant_anonyme, "q": q.numero if q else None, "examen": ex.titre, "examen_id": ex.id,
            "question": _question_label(q) if q else "Copie entière",
            "etudiant": "Masqué" if ex.anonyme else f"{etu.nom} {etu.prenom}",
            "motif": d.motif, "reponse": d.reponse_enseignant or "", "date": dates.relative(d.date_demande),
            "traitee": dates.relative(d.date_traitement) if d.date_traitement else ""}


def list_for_teacher(teacher_id):
    """{en_attente, acceptees, refusees} : listes de dicts."""
    rows = [_row(r, None) for r in correction.regrade_rows(teacher_id)]
    return {"en_attente": [r for r in rows if r["statut"] == "EN_ATTENTE"],
            "acceptees": [r for r in rows if r["statut"] == "ACCEPTEE"],
            "refusees": [r for r in rows if r["statut"] == "REFUSEE"]}


def decide(teacher_id, demande_id, accept, reponse=""):
    """Accepte (la copie repasse « en recorrection ») ou refuse (réponse obligatoire). -> (ok, message)"""
    d = correction.regrade_for_teacher(demande_id, teacher_id)
    if d is None:
        return False, "Demande introuvable."
    if d.statut != "EN_ATTENTE":
        return False, "Cette demande est déjà traitée."
    reponse = (reponse or "").strip()
    if not accept and len(reponse) < 5:
        return False, "Un refus doit être justifié : expliquez votre décision à l'étudiant."
    try:
        d.statut = "ACCEPTEE" if accept else "REFUSEE"
        d.reponse_enseignant = reponse or None
        d.traite_par_id = teacher_id
        d.date_traitement = maintenant()
        if accept:
            c = copie.get_copie(d.copie_id)
            if c.statut in ("VALIDE", "PUBLIE"):
                c.statut = "EN_RECORRECTION"
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        return False, "Enregistrement impossible."
    journal_service.log(teacher_id, "RECORRECTION_ACCEPTEE" if accept else "RECORRECTION_REFUSEE", "demande_recorrection", d.id)
    return True, "Demande acceptée : la copie repasse en recorrection." if accept else "Demande refusée, l'étudiant sera informé de votre réponse."
