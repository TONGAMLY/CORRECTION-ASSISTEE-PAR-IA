"""Commandes Flask : `flask --app app creer-admin` (premier compte administrateur)."""
import click

from services import auth_service


def register(app):
    @app.cli.command("creer-admin")
    @click.option("--email", prompt=True)
    @click.option("--nom", prompt=True)
    @click.option("--prenom", prompt=True)
    @click.password_option()
    def creer_admin(email, nom, prenom, password):
        """Crée un compte administrateur (aucun mot de passe par défaut)."""
        ok, msg = auth_service.create_user(nom, prenom, email, "administrateur", password)
        click.echo(msg)
        if not ok:
            raise SystemExit(1)
