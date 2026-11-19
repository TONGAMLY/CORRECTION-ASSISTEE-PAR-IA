"""Droits par rôle, vérifiés sur chaque page (cahier des charges §8)."""
from functools import wraps

from flask import Blueprint, abort, flash, redirect, request, session, url_for


def login_required(view):
    """Pour les routes communes aux 3 rôles (ex. profil)."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user"):
            return redirect(url_for("auth.login", next=request.path if request.method == "GET" else None))
        return view(*args, **kwargs)
    return wrapped


def role_blueprint(name, prefix, role):
    """Blueprint dont toutes les routes exigent `role` (sinon login ou 403)."""
    bp = Blueprint(name, __name__, url_prefix=prefix)

    @bp.before_request
    def check_role():
        user = session.get("user")
        if not user:
            return redirect(url_for("auth.login", next=request.path if request.method == "GET" else None))
        if user["role"] != role:
            abort(403)

    @bp.post("/action/<name>")
    def action(name):
        """Point d'entrée UNIQUE des formulaires du front (voir README, tableau « Actions »).
        À remplacer par de vrais contrôleurs : un par action."""
        flash(f"Action « {name} » reçue (simulation : rien n'est enregistré).", "info")
        return redirect(request.referrer or url_for(f"{bp.name}.dashboard" if role != "etudiant" else "etudiant.results"))

    return bp
