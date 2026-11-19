"""Règles métier de l'authentification. Aucun SQL ici (voir models/utilisateur.py)."""
from datetime import timedelta

from flask import current_app
from sqlalchemy.exc import IntegrityError

import db
from models import cours, utilisateur
from models.base import maintenant
from services import journal_service, security

# Conversion faite à UN seul endroit : base de données <-> application
ROLE_BASE_VERS_APP = {"ADMIN": "administrateur", "ENSEIGNANT": "enseignant", "ETUDIANT": "etudiant"}
ROLE_APP_VERS_BASE = {v: k for k, v in ROLE_BASE_VERS_APP.items()}


def _dict_session(u):
    """Contrat du front : {id, nom, court, initials, email, role, rattachement}. Jamais de hash ici."""
    return {
        "id": u.id,
        "nom": f"{u.prenom} {u.nom}",  # nom réel affiché en haut à droite
        "prenom": u.prenom,
        "famille": u.nom,
        "court": f"{u.prenom} {u.nom[:1].upper()}.",
        "initials": (u.prenom[:1] + u.nom[:1]).upper(),
        "email": u.email,
        "role": ROLE_BASE_VERS_APP[u.role],
        "rattachement": (u.matricule or "") if u.role == "ETUDIANT" else "",
        "doit_changer_mdp": bool(u.doit_changer_mdp),
    }


def authenticate(email, password):
    """F1. Renvoie None (échec, compte désactivé ou verrouillé) ou le dict de session. Message d'échec toujours identique."""
    email = (email or "").strip().lower()
    password = password or ""
    user = utilisateur.get_by_email(email)

    if user is None:
        security.verifier(security.HASH_FACTICE, password)
        journal_service.log(None, "CONNEXION_ECHEC", "utilisateur", apres=f"e-mail inconnu : {email[:40]}")
        return None

    if not user.actif or (user.verrouille_jusqua and user.verrouille_jusqua > maintenant()):
        security.verifier(security.HASH_FACTICE, password)
        journal_service.log(user.id, "CONNEXION_REFUSEE", "utilisateur", user.id, apres="compte désactivé ou verrouillé")
        return None

    if not security.verifier(user.mot_de_passe_hash, password):
        cfg = current_app.config
        if utilisateur.increment_failures(user) >= cfg["AUTH_MAX_ECHECS"]:
            utilisateur.lock_until(user, maintenant() + timedelta(minutes=cfg["AUTH_BLOCAGE_MINUTES"]))
        db.commit()
        journal_service.log(user.id, "CONNEXION_ECHEC", "utilisateur", user.id, apres="mot de passe incorrect")
        return None

    utilisateur.reset_failures(user)
    db.commit()
    journal_service.log(user.id, "CONNEXION", "utilisateur", user.id)
    return _dict_session(user)


def get_session_user(user_id):
    """Revalidation à chaque requête (à brancher dans _guards) : None si le compte n'existe plus ou est désactivé."""
    user = utilisateur.get_by_id(user_id)
    if user is None or not user.actif:
        return None
    return _dict_session(user)


def change_password(user_id, ancien, nouveau):
    """Renvoie (ok, message)."""
    user = utilisateur.get_by_id(user_id)
    if user is None or not security.verifier(user.mot_de_passe_hash, ancien):
        return False, "L'ancien mot de passe est incorrect."
    erreur = security.valider_mot_de_passe(nouveau)
    if erreur:
        return False, erreur
    if security.verifier(user.mot_de_passe_hash, nouveau):
        return False, "Le nouveau mot de passe doit être différent de l'ancien."
    utilisateur.update_password_hash(user, security.hacher(nouveau))
    db.commit()
    journal_service.log(user.id, "MOT_DE_PASSE_CHANGE", "utilisateur", user.id)
    return True, "Mot de passe modifié."


def create_user(nom, prenom, email, role, mot_de_passe, matricule=None, actif=True, auteur_id=None, cours_ids=(), doit_changer=False):
    """`role` au format de l'application ('administrateur'...). Renvoie (ok, message)."""
    email = (email or "").strip().lower()
    if role not in ROLE_APP_VERS_BASE:
        return False, "Rôle inconnu."
    if not (nom or "").strip() or not (prenom or "").strip() or "@" not in email:
        return False, "Nom, prénom et e-mail valides sont obligatoires."
    if role == "etudiant" and not (matricule or "").strip():
        return False, "Le matricule est obligatoire pour un étudiant."
    erreur = security.valider_mot_de_passe(mot_de_passe)
    if erreur:
        return False, erreur
    try:
        user = utilisateur.create(nom.strip(), prenom.strip(), email, security.hacher(mot_de_passe),
                                  ROLE_APP_VERS_BASE[role], (matricule or "").strip() or None, actif, doit_changer)
        if role == "enseignant":  # matières affectées : il ne pourra créer des examens que pour celles-ci
            for cid in cours_ids:
                if cours.get(cid):
                    cours.assign(user.id, cid)
        db.commit()
    except IntegrityError:
        db.rollback()
        return False, "Cet e-mail ou ce matricule est déjà utilisé."
    journal_service.log(auteur_id, "UTILISATEUR_CREE", "utilisateur", user.id, apres=f"{email} ({role})")
    return True, "Utilisateur créé."


def set_actif(user_id, actif, auteur_id=None):
    """Désactive / réactive un compte (jamais de suppression)."""
    user = utilisateur.get_by_id(user_id)
    if user is None:
        return False, "Utilisateur introuvable."
    utilisateur.set_actif(user, actif)
    db.commit()
    journal_service.log(auteur_id, "UTILISATEUR_ACTIVE" if actif else "UTILISATEUR_DESACTIVE", "utilisateur", user.id)
    return True, "Compte réactivé." if actif else "Compte désactivé."


def profile_info(user_id):
    """Informations affichées sur « Mon profil » (lecture seule)."""
    u = utilisateur.get_by_id(user_id)
    if u is None:
        return None
    matieres = [c.intitule for c in cours.list_for_user(u.id)]
    return {"nom": u.nom, "prenom": u.prenom, "email": u.email, "role": ROLE_BASE_VERS_APP[u.role],
            "matricule": u.matricule or "", "doit_changer": bool(u.doit_changer_mdp),
            "matieres": ", ".join(m for m in matieres), "matieres_liste": matieres}
