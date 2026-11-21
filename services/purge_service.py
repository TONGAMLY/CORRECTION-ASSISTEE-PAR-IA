"""Purge réelle des copies selon la durée de conservation (réglage « Durée de conservation des copies », en mois).

Supprime, pour chaque copie échue : la copie, ses réponses, notes, évaluations IA, demandes de recorrection, rapports, pages et la
correspondance anonyme, PUIS les fichiers du dossier uploads/ (scan déposé, images de pages, rapports). Les fichiers sont supprimés après
le commit de la base : un échec disque ne peut pas laisser une base à moitié nettoyée (il est signalé et peut être rejoué).
À planifier (tâche planifiée Windows ou cron), par exemple chaque nuit :  flask --app app purger-copies --oui"""
import logging
from datetime import timedelta
from pathlib import Path

from flask import current_app
from sqlalchemy.exc import SQLAlchemyError

import db
from models import copie, correction
from models.base import maintenant
from services import journal_service, settings_service

log = logging.getLogger(__name__)
JOURS_PAR_MOIS = 30.4375


def seuil(mois, reference=None):
    """Date avant laquelle une copie est échue."""
    return (reference or maintenant()) - timedelta(days=round(mois * JOURS_PAR_MOIS))


def purger(mois=None, simuler=False, inclure_non_publiees=False, reference=None):
    """-> {"mois", "seuil", "copies", "fichiers", "fichiers_non_supprimes", "erreurs", "simulation"}. `mois` : par défaut le réglage de l'administrateur."""
    mois = int(mois if mois is not None else settings_service.get()["conservation"])
    limite = seuil(mois, reference)
    racine = Path(current_app.config["UPLOAD_DIR"])
    bilan = {"mois": mois, "seuil": limite, "copies": 0, "fichiers": 0, "fichiers_non_supprimes": [], "erreurs": [], "simulation": simuler}
    for c in copie.a_purger(limite, publiees_seulement=not inclure_non_publiees):
        cid, code = c.id, c.identifiant_anonyme
        fichiers = copie.files_of_copie(cid) + correction.rapports_de_copie(cid)
        if simuler:
            bilan["copies"] += 1
            bilan["fichiers"] += len(fichiers)
            continue
        try:
            correction.delete_copie_data(cid)
            db.commit()
        except SQLAlchemyError as e:
            db.rollback()
            bilan["erreurs"].append(f"{code} : suppression impossible ({e.__class__.__name__})")
            continue
        bilan["copies"] += 1
        for rel in fichiers:
            try:
                (racine / rel).unlink(missing_ok=True)
                bilan["fichiers"] += 1
            except OSError:
                bilan["fichiers_non_supprimes"].append(rel)
    if not simuler and bilan["copies"]:
        journal_service.log(None, "COPIES_PURGEES", "copie", avant=f"plus de {mois} mois",
                            apres=f"{bilan['copies']} copie(s), {bilan['fichiers']} fichier(s)")
    return bilan
