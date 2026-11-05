"""Protection CSRF : jeton aléatoire par session, exigé sur toute requête qui modifie des données.

Dans un formulaire : <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
En JavaScript (fetch) : en-tête X-CSRFToken (valeur dans <meta name="csrf-token">)."""
import hmac
import secrets

from flask import abort, request, session

SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def init_app(app):
    app.jinja_env.globals["csrf_token"] = token

    @app.before_request
    def protect():
        if not app.config.get("CSRF_ENABLED", True) or request.method in SAFE_METHODS:
            return
        sent = request.form.get("csrf_token") or request.headers.get("X-CSRFToken", "")
        expected = session.get("csrf", "")
        if not expected or not hmac.compare_digest(sent, expected):
            abort(400)
