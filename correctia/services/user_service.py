"""Lecture des utilisateurs pour l'administration. Aucun SQL ici."""
import secrets

from sqlalchemy.exc import IntegrityError

import db
from models import cours, journal, utilisateur
from services import dates, journal_service, security
from services.auth_service import ROLE_BASE_VERS_APP


def list_users():
    codes, derniere, demandes = cours.codes_by_user(), journal.last_logins(), journal.pending_reset_requests()
    out = []
    for u in utilisateur.list_all():
        if u.role == "ETUDIANT":
            rattachement = u.matricule or ""
        elif u.role == "ENSEIGNANT":
            rattachement = ", ".join(codes.get(u.id, []))
        else:
            rattachement = "—"
        d = derniere.get(u.id)
        out.append({"id": u.id, "nom": f"{u.nom} {u.prenom}", "email": u.email, "role": ROLE_BASE_VERS_APP[u.role],
                    "rattachement": rattachement, "last": dates.relative(d), "actif": bool(u.actif),
                    "nom_seul": u.nom, "prenom": u.prenom, "matricule": u.matricule or "", "reinit": u.id in demandes})
    return out


def course_choices():
    return [{"id": c.id, "code": c.code, "nom": c.intitule} for c in cours.list_all()]


def update_user(auteur_id, user_id, form):
    """Modifie identité, e-mail, matricule (étudiant) et statut. Le rôle ne change pas. Renvoie (ok, message)."""
    u = utilisateur.get_by_id(user_id)
    if u is None:
        return False, "Utilisateur introuvable."
    nom, prenom = (form.get("nom") or "").strip(), (form.get("prenom") or "").strip()
    email, matricule = (form.get("email") or "").strip().lower(), (form.get("matricule") or "").strip() or None
    if not nom or not prenom or "@" not in email:
        return False, "Nom, prénom et e-mail valides sont obligatoires."
    if u.role == "ETUDIANT" and not matricule:
        return False, "Le matricule est obligatoire pour un étudiant."
    if u.role != "ETUDIANT":
        matricule = None
    actif = bool(form.get("actif"))
    if not actif and u.actif:
        if u.id == auteur_id:
            return False, "Vous ne pouvez pas désactiver votre propre compte."
        if u.role == "ADMIN" and utilisateur.count_active_admins() <= 1:
            return False, "Il doit rester au moins un administrateur actif."
    avant = f"{u.nom} {u.prenom} <{u.email}> {u.matricule or ''} {'actif' if u.actif else 'désactivé'}".strip()
    try:
        utilisateur.update_profile(u, nom, prenom, email, matricule)
        utilisateur.set_actif(u, actif)
        db.commit()
    except IntegrityError:
        db.rollback()
        return False, "Cet e-mail ou ce matricule est déjà utilisé."
    journal_service.log(auteur_id, "UTILISATEUR_MODIFIE", "utilisateur", u.id, avant=avant,
                        apres=f"{nom} {prenom} <{email}> {matricule or ''} {'actif' if actif else 'désactivé'}".strip())
    return True, "Utilisateur modifié."


def reset_password(auteur_id, user_id):
    """Génère un mot de passe temporaire (à communiquer en main propre). Renvoie (ok, message, mot_de_passe_ou_None)."""
    u = utilisateur.get_by_id(user_id)
    if u is None:
        return False, "Utilisateur introuvable.", None
    temporaire = secrets.token_urlsafe(9)
    utilisateur.set_temp_password(u, security.hacher(temporaire))
    db.commit()
    journal_service.log(auteur_id, "MDP_REINITIALISE", "utilisateur", u.id)  # jamais le mot de passe
    return True, f"Mot de passe temporaire de {u.prenom} {u.nom} : {temporaire} (à changer à la première connexion).", temporaire


def request_reset(email):
    """Demande « mot de passe oublié » : tracée dans le journal pour l'administrateur. Ne révèle jamais si le compte existe."""
    u = utilisateur.get_by_email((email or "").strip().lower())
    if u is not None and u.actif and u.id not in journal.pending_reset_requests():
        journal_service.log(u.id, "MDP_OUBLIE_DEMANDE", "utilisateur", u.id)
