"""Espace étudiant : notes PUBLIÉES uniquement, détail par question, demandes de recorrection. Aucun SQL ici.
Un étudiant ne voit jamais que ses propres copies, et seulement après la publication de l'examen."""
from sqlalchemy.exc import SQLAlchemyError

import db
from models import correction, lecture, notation, resultats
from services import copy_service, dates, journal_service, question_service
from services.exam_service import SESSIONS


def _fmt_date(d):
    return f"{dates.to_local(d):%d/%m/%Y}" if d else "—"


def _row(c, ex, cours, bareme):
    note_sur = float(ex.note_sur)
    fin = correction.copy_stats(ex.id).get(c.id, {}).get("fin")
    note = copy_service._scaled(fin, bareme, note_sur)
    return {"id": ex.id, "matiere": cours.intitule, "titre": ex.titre, "session": SESSIONS.get(ex.type_session, ex.type_session),
            "date": _fmt_date(ex.date_publication), "note": note if note is not None else 0.0, "sur": note_sur,
            "note20": (note or 0.0) * 20 / note_sur if note_sur else 0.0,
            "statut": "RECORRECTION" if c.statut == "EN_RECORRECTION" else "PUBLIE"}


def list_results(student_id):
    """[{id, matiere, titre, session, date, note, sur, note20, statut (PUBLIE|RECORRECTION)}]"""
    return [_row(c, ex, cours, correction.bareme_total(ex.id)) for c, ex, cours in resultats.published_copies(student_id)]


def get_result(student_id, exam_id):
    r = resultats.published_copy(student_id, exam_id)
    return _row(r[0], r[1], r[2], correction.bareme_total(exam_id)) if r else None


def _num(x):
    return f"{x:g}".replace(".", ",")


def list_questions(student_id, exam_id):
    """[{id (question), label, type, note, max, commentaire, pending}] dans l'ordre du sujet."""
    r = resultats.published_copy(student_id, exam_id)
    if r is None:
        return []
    c, ex, _ = r
    bareme = correction.bareme_total(exam_id)
    note_sur = float(ex.note_sur)
    en_attente = resultats.pending_response_ids(c.id)
    labels = {q["id"]: q["label"] for q in question_service.list_questions(exam_id)}
    out = []
    for rep, q in lecture.reponses_with_questions(c.id):
        notes = notation.notes_of(rep.id)
        total = mx = 0.0
        lignes = []
        for cr in notation.criteres_of(q.id):
            n = notes.get(cr.id)
            pts = n.points_finaux if n is not None and n.points_finaux is not None else None
            total += float(pts or 0)
            mx += float(cr.points)
            com = (n.commentaire_enseignant or n.commentaire_ia or "").strip() if n is not None else ""
            lignes.append(f"{cr.libelle} ({_num(float(pts or 0))}/{_num(float(cr.points))})" + (f" : {com}" if com else ""))
        k = (note_sur / bareme) if bareme else 1
        out.append({"id": q.id, "label": labels.get(q.id, f"Question {q.reference or q.numero}"),
                    "type": question_service.TYPES.get(q.type, q.type), "note": round(total * k, 2), "max": round(mx * k, 2),
                    "commentaire": "\n".join(lignes), "pending": rep.id in en_attente})
    return out


def request_regrade(student_id, exam_id, question_id, motif):
    """Demande de recorrection d'une question de SA copie publiée. -> (ok, message)"""
    motif = (motif or "").strip()
    if len(motif) < 10:
        return False, "Expliquez votre demande en quelques mots (10 caractères au minimum)."
    if len(motif) > 2000:
        return False, "Motif trop long (2000 caractères maximum)."
    r = resultats.published_copy(student_id, exam_id)
    if r is None:
        return False, "Résultat introuvable."
    c = r[0]
    rep = lecture.get_reponse(c.id, question_id) if question_id else None
    if rep is None:
        return False, "Question introuvable."
    if rep.id in resultats.pending_response_ids(c.id):
        return False, "Une demande est déjà en cours pour cette question."
    try:
        d = resultats.add_regrade(c.id, rep.id, student_id, motif)
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        return False, "Enregistrement impossible."
    journal_service.log(student_id, "RECORRECTION_DEMANDEE", "demande_recorrection", d.id)
    return True, "Demande envoyée : votre enseignant vous répondra ici."


STATUTS = {"EN_ATTENTE": "En attente", "ACCEPTEE": "Acceptée", "REFUSEE": "Refusée"}


def list_regrades(student_id):
    """[{exam, q, date, motif, statut, reponse}]"""
    labels = {}
    out = []
    for d, ex, q in resultats.student_regrades(student_id):
        if q is not None and ex.id not in labels:
            labels[ex.id] = {x["id"]: x["label"] for x in question_service.list_questions(ex.id)}
        out.append({"exam": ex.titre, "q": labels.get(ex.id, {}).get(q.id, f"Question {q.reference or q.numero}") if q else "Copie entière",
                    "date": dates.relative(d.date_demande), "motif": d.motif, "statut": STATUTS.get(d.statut, d.statut),
                    "reponse": d.reponse_enseignant or ("Réponse de l'enseignant en attente." if d.statut == "EN_ATTENTE" else "")})
    return out
