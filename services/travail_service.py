"""Travaux de fond (correction IA, corrigés, publication) : exécution et suivi PERSISTANTS.

Avant : un thread par travail et un dictionnaire dans le processus, donc tout était perdu au redémarrage et deux workers voyaient des états
différents. Maintenant l'état est dans la table `travail_ia` (voir models/travail.py) :
  - le même suivi pour tous les workers ;
  - un seul travail actif par (genre, examen) (clé unique) ;
  - un travail interrompu (redémarrage, plantage) est REPRIS à partir de l'élément suivant celui qui a été terminé :
    au démarrage de l'application, par la commande `flask --app app reprendre-travaux`, ou quand quelqu'un consulte son suivi
    et que le propriétaire n'a rien écrit depuis TRAVAIL_PERIME_S secondes.
Les traitements doivent être idempotents (l'élément en cours lors d'une coupure est refait) : grade_response et _propose le sont.
Si un travail change de propriétaire, l'ancien processus s'arrête à l'élément suivant : jamais deux exécuteurs en même temps."""
import logging
import threading
import uuid
from datetime import timedelta

from flask import current_app

import db
from models import travail
from models.base import maintenant
from services.ocr_service import OcrError

log = logging.getLogger(__name__)
PROCESSUS = uuid.uuid4().hex[:16]            # identité de CE processus (un par worker)
_traitements = {}                            # genre -> fonction(élément, examen_id) -> (ok, message)   |   fonction(travail, avance) pour un bloc


def enregistrer(genre, fonction, par_element=True):
    """Déclare le traitement d'un genre de travail. `par_element` : fonction(élément, examen_id) -> (ok, message), appelée pour chaque élément ;
    sinon fonction(travail, avance) -> (ok, message) pour un travail d'un seul bloc (avance() signale un pas de progression)."""
    _traitements[genre] = (fonction, par_element)


def _perime_s():
    return int(current_app.config.get("TRAVAIL_PERIME_S", 600))


def demarrer(genre, examen_id, elements=None, total=None, auteur_id=None):
    """Crée le travail et le lance. Renvoie False si un travail de ce genre tourne déjà pour l'examen."""
    reprendre_orphelins(examen_id=examen_id)                   # un travail abandonné ne doit pas bloquer le suivant pour toujours
    t = travail.creer(genre, examen_id, elements, len(elements) if elements is not None else (total or 0), PROCESSUS, auteur_id)
    if t is None:
        db.rollback()
        return False
    db.commit()
    _lancer(t.id)
    return True


def _lancer(travail_id):
    app = current_app._get_current_object()
    if app.config["OCR_ASYNC"]:
        threading.Thread(target=_executer, args=(app, travail_id), daemon=True, name=f"travail-{travail_id}").start()
    else:
        _executer(app, travail_id)


def _executer(app, travail_id):
    with app.app_context():
        t = travail.get(travail_id)
        fonction, par_element = _traitements[t.genre]
        done, erreurs, message, etat, ok_final = t.done, t.erreurs, "", "done", None
        try:
            if not par_element:
                done = 0                                                     # un travail d'un seul bloc repart du début (idempotent)

                def avance():
                    nonlocal done
                    done += 1
                    travail.progression(travail_id, done, erreurs)
                    db.commit()
                ok_final, message = fonction(t, avance)
                erreurs = 0 if ok_final else 1
            else:
                for element in (travail.elements_de(t) or [])[t.done:]:
                    if not travail.appartient(travail_id, PROCESSUS):       # un autre processus a repris le travail : on s'arrête
                        return
                    try:
                        ok, msg = fonction(element, t.examen_id)
                    except OcrError as e:                                    # clé, quota, réseau : inutile de continuer
                        db.rollback()
                        message, etat = str(e), "stopped"
                        break
                    except Exception:                                        # noqa: BLE001 — un élément en échec ne bloque pas les autres
                        log.exception("Travail %s : élément %s", t.genre, element)
                        db.rollback()
                        ok, msg = False, "Erreur interne."
                    done += 1
                    erreurs += 0 if ok else 1
                    travail.progression(travail_id, done, erreurs, None if ok else msg)
                    db.commit()
        except Exception:                                                    # noqa: BLE001
            log.exception("Travail %s (examen %s)", t.genre, t.examen_id)
            db.rollback()
            etat, message, ok_final = "stopped", "Travail interrompu (voir les journaux du serveur).", False
        travail.terminer(travail_id, etat, message, ok_final)
        db.commit()


def statut(genre, examen_id):
    """{"etat": running|done|stopped, "total", "done", "erreurs", "message", "ok"} du dernier travail de ce genre, ou None. Reprend au passage
    un travail dont le propriétaire a disparu."""
    t = travail.dernier(genre, examen_id)
    if t is not None and t.etat == "running" and t.proprietaire != PROCESSUS and _abandonne(t):
        if reprendre_orphelins(examen_id=examen_id):
            t = travail.dernier(genre, examen_id)
    if t is None:
        return None
    return {"etat": t.etat, "total": t.total, "done": t.done, "erreurs": t.erreurs, "message": t.message or "",
            "ok": None if t.ok is None else bool(t.ok)}


def _abandonne(t):
    return t.date_maj < maintenant() - timedelta(seconds=_perime_s())


def reprendre_orphelins(examen_id=None, tout=False):
    """Reprend les travaux « running » d'un autre processus. `tout` (démarrage, commande) : sans attendre le délai d'inactivité ; sinon
    seulement ceux dont le propriétaire n'a rien écrit depuis TRAVAIL_PERIME_S secondes. Renvoie le nombre de travaux repris."""
    n = 0
    for t in travail.en_cours(examen_id):
        if t.proprietaire == PROCESSUS or t.genre not in _traitements or not (tout or _abandonne(t)):
            continue
        if travail.adopter(t.id, PROCESSUS, t.date_maj):
            db.commit()
            log.info("Reprise du travail %s (%s, examen %s) à l'élément %s/%s", t.id, t.genre, t.examen_id, t.done, t.total)
            _lancer(t.id)
            n += 1
        else:
            db.rollback()
    return n
