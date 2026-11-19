"""Traçabilité (cahier des charges) : une seule porte d'entrée pour écrire dans le journal d'activité."""
from datetime import timedelta

import db
from models import journal
from models.base import maintenant
from services import dates


def log(auteur_id, action, entite, entite_id=None, avant=None, apres=None):
    """Enregistre et valide immédiatement. Ne jamais passer de mot de passe ni de hash dans ces champs."""
    journal.insert(auteur_id, action, entite, entite_id, avant, apres)
    db.commit()


def _objet(entite, entite_id):
    return f"{entite} #{entite_id}" if entite_id else entite


def entries(texte=None, auteur_id=None, jours=None, limite=500):
    """Contrat de la page Journal : [{date, auteur, action, objet, avant, apres}], récent d'abord."""
    depuis = maintenant() - timedelta(days=jours) if jours else None
    out = []
    for e, nom, prenom in journal.search((texte or "").strip() or None, auteur_id, depuis, limite):
        out.append({"date": dates.full(e.date_action), "auteur": f"{prenom} {nom}" if nom else "Système", "action": e.action,
                    "objet": _objet(e.entite, e.entite_id), "avant": e.valeur_avant or "", "apres": e.valeur_apres or ""})
    return out


def authors():
    return [{"id": i, "nom": f"{p} {n}"} for i, n, p in journal.authors()]
