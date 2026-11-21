"""Contrôles avant publication et publication des résultats. Aucun SQL ici.

Le rattachement copie -> étudiant se fait ICI, à la publication (et plus pendant la lecture ou la correction) : le nom + prénom
(ou le matricule) de l'en-tête de chaque copie sont comparés aux comptes étudiants (aucune inscription à une matière n'est requise). Examen anonyme : le lien est
d'abord écrit dans la table de correspondance, puis la désanonymisation a lieu dans la même opération."""
import logging

from flask import current_app
from sqlalchemy.exc import SQLAlchemyError

import db
from models import copie, correction, examen
from models.base import maintenant
from services import copy_service, exam_service, journal_service, lecture_service, travail_service

log = logging.getLogger(__name__)
_motifs = {}                  # code de copie -> raison du dernier échec de rattachement (affichée à l'enseignant)

MOTIFS = {"IMPORTE": "Importée, pas encore lue", "OCR_TERMINE": "Lecture OCR terminée, pas encore corrigée",
          "CORRIGE": "Corrigée par l'IA, à valider", "ERREUR": "Erreur de traitement", "EN_RECORRECTION": "En recorrection"}


def _pending(ex, rows):
    """Copies pas encore rattachées à un étudiant."""
    return [c for c in rows if not c.etudiant_id and not (ex.anonyme and copie.correspondance(c.id))]


def job(exam_id):
    """Suivi du rattachement + publication en arrière-plan : {"etat": "running"|"termine", "total", "done", "ok", "message"} ou None.
    Lu en base (services/travail_service.py) : identique pour tous les workers, conservé au redémarrage."""
    j = travail_service.statut("publication", exam_id)
    if j is None:
        return None
    return {"etat": "running" if j["etat"] == "running" else "termine", "total": j["total"], "done": j["done"],
            "ok": j["ok"] if j["etat"] != "stopped" else False, "message": j["message"]}


def _analyse(ex, teacher_id):
    rows = copie.list_by_exam(ex.id)
    non_validees = [c for c in rows if c.statut not in ("VALIDE", "PUBLIE")]
    non_identifiees = _pending(ex, rows)
    recorr = correction.pending_regrades_for_exam(ex.id)
    erreurs = [c for c in rows if c.statut == "ERREUR"]
    nq, nq_bareme = correction.question_stats(ex.id)
    checks = [("Au moins une copie importée", bool(rows), True),
              (f"Copies déjà rattachées à un étudiant : {len(rows) - len(non_identifiees)} / {len(rows)} "
               "(les autres le seront à la publication, d'après le nom + prénom de l'en-tête)", not non_identifiees, False),
              ("Aucune copie en erreur", not erreurs, True),
              ("Toutes les notes sont validées par l'enseignant", bool(rows) and not non_validees, True),
              ("Aucune demande de recorrection en attente", recorr == 0, True),
              ("Le barème est défini pour chaque question", nq > 0 and nq == nq_bareme, False)]
    blocked = [(c.identifiant_anonyme, MOTIFS.get(c.statut, c.statut), c.statut) for c in non_validees]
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
    j = job(ex.id)
    return {"exam": exam, "ready": ready and ex.statut != "PUBLIE" and not (j and j["etat"] == "running"),
            "publie": ex.statut == "PUBLIE", "checks": checks, "job": j,
            "blocked": blocked,
            "resume": [("Copies", len(rows)), ("Validées", sum(1 for c in rows if c.statut in ("VALIDE", "PUBLIE"))),
                       ("Moyenne", f"{copy_service.fmt(moy)} / {copy_service.fmt(float(ex.note_sur))}" if moy is not None else "—"),
                       ("Examen anonyme", "Oui" if ex.anonyme else "Non")],
            "choices": [{"id": e["id"], "titre": e["titre"]} for e in candidats]}


def _identify_all(ex, rows, progress=None):
    """Rattache chaque copie non identifiée à l'étudiant dont le nom + prénom (ou matricule) figure en en-tête.
    -> (nb_rattachées, restantes, message_erreur_de_lecture | None). Les motifs d'échec par copie vont dans `_motifs`."""
    n_ok, derniere = 0, None
    _motifs.clear()
    for c in _pending(ex, rows):
        try:
            ok, msg = lecture_service.identify_copy(c.id)
            db.commit()
        except SQLAlchemyError:
            db.rollback()
            ok, msg = False, "Enregistrement impossible."
        except Exception:                       # noqa: BLE001 — une copie illisible ne doit pas arrêter les autres
            log.exception("Identification de la copie %s", c.id)
            db.rollback()
            ok, msg = False, "Identification impossible."
        n_ok += 1 if ok else 0
        if not ok:
            _motifs[c.identifiant_anonyme] = msg
        if progress:
            progress()
        if not ok and msg.startswith("Lecture de l'en-tête impossible"):
            derniere = msg                      # réseau, quota ou clé : inutile d'insister sur les copies suivantes
            break
    return n_ok, _pending(ex, copie.list_by_exam(ex.id)), derniere


def _refus(restantes, erreur):
    codes = ", ".join(c.identifiant_anonyme for c in restantes[:8]) + ("…" if len(restantes) > 8 else "")
    msg = (f"Publication impossible : {len(restantes)} copie(s) n'ont pas pu être rattachées à un étudiant ({codes}). "
           "Identifiez-les depuis « Identifier les copies » (matricule), puis relancez la publication.")
    raisons = []
    for c in restantes[:6]:
        r = _motifs.get(c.identifiant_anonyme)
        if r:
            raisons.append(f"{c.identifiant_anonyme} : {r}")
    detail = (" Détail : " + " | ".join(raisons)) if raisons else ""
    return False, msg + detail + (f" {erreur}" if erreur else "")


def _publish_now(teacher_id, exam_id, progress=None):
    """Contrôles, rattachement des copies, désanonymisation puis publication. -> (ok, message)"""
    ex = examen.get_owned(exam_id, teacher_id)
    if ex is None:
        return False, "Examen introuvable."
    if ex.statut == "PUBLIE":
        return False, "Ces résultats sont déjà publiés."
    rows, checks, _ = _analyse(ex, teacher_id)
    if not all(ok for _, ok, bloquant in checks if bloquant):
        return False, "Publication impossible : au moins un contrôle bloquant n'est pas satisfait."
    n_auto, restantes, erreur = _identify_all(ex, rows, progress)
    if restantes:
        if n_auto:
            journal_service.log(teacher_id, "COPIES_IDENTIFIEES_PUBLICATION", "examen", ex.id, apres=f"{n_auto} copie(s)")
        return _refus(restantes, erreur)
    try:
        now = maintenant()
        rows = copie.list_by_exam(ex.id)
        for c in rows:
            if ex.anonyme and not c.etudiant_id:
                c.etudiant_id = copie.correspondance(c.id).etudiant_id  # désanonymisation à la publication
            c.statut, c.date_publication = "PUBLIE", now
        ex.statut, ex.date_publication = "PUBLIE", now
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        return False, "Publication impossible, rien n'a été modifié."
    if n_auto:
        journal_service.log(teacher_id, "COPIES_IDENTIFIEES_PUBLICATION", "examen", ex.id, apres=f"{n_auto} copie(s)")
    journal_service.log(teacher_id, "RESULTATS_PUBLIES", "examen", ex.id, apres=f"{len(rows)} copie(s)")
    return True, f"Résultats publiés ({len(rows)} copies" + (f", dont {n_auto} rattachée(s) d'après l'en-tête" if n_auto else "") + ")."


def _travail(t, avance):
    """Corps du travail de fond (voir travail_service) : -> (ok, message). Repris à zéro après une coupure : _publish_now recalcule ce qui reste."""
    try:
        return _publish_now(t.auteur_id, t.examen_id, avance)
    except Exception:                      # noqa: BLE001
        log.exception("Publication de l'examen %s", t.examen_id)
        db.rollback()
        return False, "Publication interrompue (voir les journaux du serveur)."


travail_service.enregistrer("publication", _travail, par_element=False)


def start_publish(teacher_id, exam_id):
    """Publie. S'il reste des copies à rattacher (lecture de l'en-tête = appels OCR/IA, parfois longs), le travail se fait en
    arrière-plan et la page de publication affiche l'avancement. -> (ok, message)"""
    ex = examen.get_owned(exam_id, teacher_id)
    if ex is None:
        return False, "Examen introuvable."
    j = job(exam_id)
    if j and j["etat"] == "running":
        return False, "Une publication est déjà en cours pour cet examen."
    pending = _pending(ex, copie.list_by_exam(exam_id))
    if not pending or not current_app.config["OCR_ASYNC"]:
        return _publish_now(teacher_id, exam_id)
    rows, checks, _ = _analyse(ex, teacher_id)       # on refuse tout de suite si une autre condition bloque
    if ex.statut == "PUBLIE" or not all(ok for _, ok, bloquant in checks if bloquant):
        return _publish_now(teacher_id, exam_id)
    if not travail_service.demarrer("publication", exam_id, total=len(pending), auteur_id=teacher_id):
        return False, "Une publication est déjà en cours pour cet examen."
    return True, (f"Rattachement de {len(pending)} copie(s) aux étudiants en cours (nom + prénom de l'en-tête), "
                  "puis publication : la page se met à jour toute seule.")


def publish(teacher_id, exam_id):
    """Version synchrone (tests, scripts). -> (ok, message)"""
    return _publish_now(teacher_id, exam_id)
