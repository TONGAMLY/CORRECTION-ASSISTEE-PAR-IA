"""Point d'entrée : `flask --app app run --debug` ou `python app.py`."""
from flask import Flask, flash, redirect, render_template, request, session, url_for

import cli
import csrf
import db
from config import Config
from controllers import admin, auth, enseignant, etudiant
from services import constants, repository, settings_service

# Menu latéral par rôle : (libellé, endpoint, autres endpoints actifs, clé de badge) ; endpoint None = titre de section
NAV = {
    "administrateur": [
        ("Tableau de bord", "admin.dashboard"),
        ("GESTION", None),
        ("Utilisateurs", "admin.users"),
        ("Matières et types", "admin.subjects"),
        ("SYSTÈME", None),
        ("Paramètres", "admin.settings"),
        ("Journal d'activité", "admin.journal"),
        ("Mon profil", "auth.profile"),
    ],
    "enseignant": [
        ("Tableau de bord", "enseignant.dashboard"),
        ("Mes matières", "enseignant.subjects"),
        ("Mes examens", "enseignant.exams", ("enseignant.exam", "enseignant.exam_form", "enseignant.import_subject", "enseignant.identify")),
        ("Importer des copies", "enseignant.import_copies"),
        ("Copies à valider", "enseignant.to_validate", ("enseignant.copy",), "to_validate"),
        ("Recorrections", "enseignant.recorrections", (), "recorrections"),
        ("Publication", "enseignant.publication"),
        ("Rapports et statistiques", "enseignant.reports"),
        ("Historique", "enseignant.history"),
    ],
    "etudiant": [
        ("Mes résultats", "etudiant.results", ("etudiant.detail",)),
        ("Mes recorrections", "etudiant.regrades", (), "regrades"),
        ("Mon profil", "auth.profile"),
    ],
}


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)
    if app.config["APP_ENV"] == "production" and app.config["SECRET_KEY"] in ("", "dev-change-me"):
        raise RuntimeError("SECRET_KEY obligatoire en production (fichier .env).")
    db.init_app(app)
    csrf.init_app(app)

    @app.before_request
    def force_password_change():
        """Tant que le mot de passe temporaire n'est pas changé : profil et déconnexion uniquement."""
        user = session.get("user")
        if user and user.get("doit_changer_mdp") and request.endpoint not in ("auth.profile", "auth.change_password", "auth.logout", "static"):
            if request.method == "GET":
                flash("Pour continuer, changez votre mot de passe temporaire.", "warning")
            return redirect(url_for("auth.profile"))
    @app.before_request
    def refresh_settings():
        """Réglages de l'administrateur (table `parametre`) : relus au plus toutes les 30 s, pour tous les processus."""
        if request.endpoint != "static":
            settings_service.refresh_if_needed()

    cli.register(app)
    for bp in (auth.bp, admin.bp, enseignant.bp, etudiant.bp):
        app.register_blueprint(bp)

    app.jinja_env.globals.update(STATUS=constants.STATUS, ROLES=constants.ROLES)
    # Nombre à la française : 4.5 -> « 4,5 », 10.0 -> « 10 »
    app.jinja_env.filters["fr"] = lambda v: f"{v:g}".replace(".", ",") if isinstance(v, (int, float)) else v

    @app.context_processor
    def inject_layout():
        user = session.get("user")
        return {"user": user, "nav": NAV.get(user["role"], []) if user else [], "badges": repository.get_badges(user) if user else {}}

    @app.errorhandler(400)
    def bad_request(_):
        return render_template("errors/error.html", code=400,
                               msg="Session expirée ou formulaire invalide. Rechargez la page et réessayez."), 400

    @app.errorhandler(403)
    def forbidden(_):
        return render_template("errors/error.html", code=403, msg="Vous n'avez pas accès à cette page."), 403

    @app.errorhandler(404)
    def not_found(_):
        return render_template("errors/error.html", code=404, msg="Page introuvable."), 404

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=True)
