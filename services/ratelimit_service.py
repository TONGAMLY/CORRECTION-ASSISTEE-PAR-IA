"""Limitation de débit PAR ADRESSE IP sur la connexion et la demande de mot de passe.

Pourquoi : la limite par compte (5 échecs = 5 minutes de blocage) permettait à n'importe qui de verrouiller un compte à volonté. Ici, une
adresse qui accumule trop d'échecs est refusée AVANT toute vérification de mot de passe : elle ne peut donc plus verrouiller de comptes.
Les compteurs sont en base (partagés entre les processus du serveur, conservés au redémarrage) ; les lignes de plus de 24 h sont supprimées.
Derrière un proxy inverse, régler TRUSTED_PROXY_HOPS (voir INSTALLATION.md), sinon toutes les requêtes semblent venir du proxy."""
import math
from datetime import timedelta

from flask import current_app, request

import db
from models import tentative
from models.base import maintenant

GENRES = {"connexion": ("AUTH_IP_MAX_ECHECS", "AUTH_IP_FENETRE_MIN"), "reset": ("AUTH_IP_MAX_RESETS", "AUTH_IP_FENETRE_RESET_MIN")}


def ip_client():
    return request.remote_addr or "inconnue"


def attente_minutes(ip, genre="connexion"):
    """0 si l'adresse peut tenter ; sinon le nombre de minutes (arrondi au-dessus) avant que la plus ancienne tentative sorte de la fenêtre."""
    cle_max, cle_fenetre = GENRES[genre]
    maxi, fenetre = int(current_app.config[cle_max]), timedelta(minutes=int(current_app.config[cle_fenetre]))
    if maxi <= 0:
        return 0                                           # 0 = limite désactivée
    maintenant_ = maintenant()
    dates = tentative.dates_depuis(ip, genre, maintenant_ - fenetre)
    if len(dates) < maxi:
        return 0
    liberation = dates[len(dates) - maxi] + fenetre        # la tentative dont la sortie de la fenêtre libère une place
    return max(1, math.ceil((liberation - maintenant_).total_seconds() / 60))


def enregistrer(ip, genre="connexion"):
    """Compte une tentative (un échec de connexion, ou une demande de mot de passe). Renvoie True si l'adresse vient d'atteindre la limite."""
    tentative.add(ip, genre)
    tentative.purger_avant(maintenant() - timedelta(days=1))
    db.commit()
    return attente_minutes(ip, genre) > 0
