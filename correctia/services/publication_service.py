"""Contrôles avant publication et publication des résultats. Aucun SQL ici."""
from sqlalchemy.exc import SQLAlchemyError

import db
from models import copie, correction, examen
from models.base import maintenant
from services import copy_service, exam_service, journal_service

MOTIFS = {"IMPORTE": "Importée, pas encore lue", "OCR_TERMINE": "Lecture OCR terminée, pas encore corrigée",
          "CORRIGE": "Corrigée par l'IA, à valider", "ERREUR": "Erreur de traitement", "EN_RECORRECTION": "En recorrection"}


def _analyse(ex, teacher_id):
    rows = copie.list_by_exam(ex.id)
    non_validees = [c for c in rows if c.statut not in ("VALIDE", "PUBLIE")]
    non_identifiees = [c for c in rows if not c.etudiant_id and not (ex.anonyme and copie.correspondance(c.id))]
    recorr = correction.pending_regrades_for_exam(ex.id)
    erreurs = [c for c in rows if c.statut == "ERREUR"]
    nq, nq_bareme = correction.question_stats(ex.id)
    checks = [("Au moins une copie importée", bool(rows), True),
              ("Toutes les copies sont identifiées", bool(rows) and not non_identifiees, True),
              ("Aucune copie en erreur", not erreurs, True),
              ("Toutes les notes sont validées par l'enseignant", bool(rows) and not non_validees, True),
              ("Aucune demande de recorrection en attente", recorr == 0, True),
              ("Le barème est défini pour chaque question", nq > 0 and nq == nq_bareme, False)]
    blocked = [(c.identifiant_anonyme, MOTIFS.get(c.statut, c.statut), c.statut) for c in non_validees]
    blocked += [(c.identifiant_anonyme, "Étudiant non identifié", "IMPORTE") for c in non_identifiees if c not in non_validees]
    return rows, checks, blocked


def get(teacher_id, exam_id=None):
    exams = exam_service.list_exams(teacher_id)
    candidats = [e for e in exams if e["statut"] != "BROUILLON" or e["copies"]]
    exam = next((e for e in candidats if e["id"] == exam_id), candidats[0] if candidats else None)
    if exam is None:
        return None
    ex = examen.get_owned(exam["id"], teacher_id)
    rows, checks, blocked = _analyse(ex, teacher_id)
    stats = correction.copy_stats(ex.id)
    bareme = correction.bareme_total(ex.id)
    finals = [copy_service._scaled(stats[c.id]["fin"], bareme, float(ex.note_sur)) for c in rows
              if c.id in stats and stats[c.id]["fin"] is not None]
    moy = sum(finals) / len(finals) if finals else None
    ready = all(ok for _, ok, bloquant in checks if bloquant)
    return {"exam": exam, "ready": ready and ex.statut != "PUBLIE", "publie": ex.statut == "PUBLIE", "checks": checks,
            "blocked": blocked,
            "resume": [("Copies", len(rows)), ("Validées", sum(1 for c in rows if c.statut in ("VALIDE", "PUBLIE"))),
                       ("Moyenne", f"{copy_service.fmt(moy)} / {copy_service.fmt(float(ex.note_sur))}" if moy is not None else "—"),
                       ("Examen anonyme", "Oui" if ex.anonyme else "Non")],
            "choices": [{"id": e["id"], "titre": e["titre"]} for e in candidats]}


def publish(teacher_id, exam_id):
    """Publie : copies VALIDE -> PUBLIE, désanonymisation, examen PUBLIE. -> (ok, message)"""
    ex = examen.get_owned(exam_id, teacher_id)
    if ex is None:
        return False, "Examen introuvable."
    if ex.statut == "PUBLIE":
        return False, "Ces résultats sont déjà publiés."
    rows, checks, _ = _analyse(ex, teacher_id)
    if not all(ok for _, ok, bloquant in checks if bloquant):
        return False, "Publication impossible : au moins un contrôle bloquant n'est pas satisfait."
    try:
        now = maintenant()
        for c in rows:
            if ex.anonyme and not c.etudiant_id:
                c.etudiant_id = copie.correspondance(c.id).etudiant_id  # désanonymisation à la publication
            c.statut, c.date_publication = "PUBLIE", now
        ex.statut, ex.date_publication = "PUBLIE", now
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        return False, "Publication impossible, rien n'a été modifié."
    journal_service.log(teacher_id, "RESULTATS_PUBLIES", "examen", ex.id, apres=f"{len(rows)} copie(s)")
    return True, f"Résultats publiés ({len(rows)} copies)."
