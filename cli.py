"""Commandes Flask : `flask --app app creer-admin` (premier compte administrateur), `flask --app app evaluer-ia JEU.json` (évaluation de la correction IA)."""
import json
from pathlib import Path

import click
from flask import current_app

from services import auth_service, evaluation_ia, ia_llm, purge_service, travail_service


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


    @app.cli.command("evaluer-ia")
    @click.argument("jeu", type=click.Path(exists=True, dir_okay=False))
    @click.option("--sortie", default=None, help="Dossier du rapport JSON (défaut : evaluation/resultats).")
    @click.option("--limite", type=int, default=None, help="Ne rejouer que les N premières réponses (essai rapide).")
    @click.option("--tolerance", type=float, default=0.5, show_default=True, help="Écart toléré, en points, pour le taux d'accord.")
    @click.option("--comparer", "ancien", type=click.Path(exists=True, dir_okay=False), default=None, help="Rapport précédent à comparer.")
    def evaluer_ia(jeu, sortie, limite, tolerance, ancien):
        """Rejoue la correction IA sur un jeu de réponses notées par un enseignant et mesure l'accord (écart moyen, corrélation)."""
        if not ia_llm.disponible():
            click.echo("Aucune clé IA : renseignez GROQ_API_KEY (ou GEMINI_API_KEY) dans .env.")
            raise SystemExit(1)
        try:
            donnees = evaluation_ia.charger_jeu(jeu)
        except ValueError as e:
            click.echo(f"Jeu invalide : {e}")
            raise SystemExit(1)
        nature = donnees.get("meta", {}).get("nature")
        if nature != "synthetique":
            click.echo("Attention : le texte de ces réponses va être envoyé au service d'IA (Groq ou Gemini). Il doit être anonymisé.")
        click.echo(f"Rejeu de {min(limite or len(donnees['reponses']), len(donnees['reponses']))} réponse(s) avec le moteur « {ia_llm.engine()} »…")
        lignes, interrompu = evaluation_ia.rejouer(
            donnees, limite, lambda i, n, l: click.echo(f"  [{i}/{n}] {l['id']} : " + ("échec" if l["ia"] is None else f"{sum(l['ia']):g} / {l['max']:g}")))
        rapport = evaluation_ia.construire_rapport(donnees, lignes, interrompu, tolerance, ia_llm.engine())
        click.echo("\n" + evaluation_ia.texte_rapport(rapport))
        if ancien:
            click.echo("\nComparaison avec le rapport précédent :\n" + evaluation_ia.comparer(json.loads(Path(ancien).read_text(encoding="utf-8")), rapport))
        chemin = evaluation_ia.enregistrer_rapport(rapport, sortie or Path(current_app.root_path) / "evaluation" / "resultats")
        click.echo(f"\nRapport enregistré : {chemin}")
        if interrompu:
            raise SystemExit(2)

    @app.cli.command("purger-copies")
    @click.option("--mois", type=int, default=None, help="Durée de conservation en mois (défaut : réglage de l'administrateur).")
    @click.option("--simuler", is_flag=True, help="Compte ce qui serait supprimé, sans rien supprimer.")
    @click.option("--inclure-non-publiees", is_flag=True, help="Purge aussi les copies d'examens non publiés (par défaut : examens publiés seulement).")
    @click.option("--oui", is_flag=True, help="Ne pas demander de confirmation (tâche planifiée).")
    def purger_copies(mois, simuler, inclure_non_publiees, oui):
        """Supprime les copies (base et fichiers de uploads/) plus anciennes que la durée de conservation. À planifier."""
        if not simuler and not oui:
            click.confirm("Supprimer DÉFINITIVEMENT les copies échues (base et fichiers) ?", abort=True)
        b = purge_service.purger(mois, simuler, inclure_non_publiees)
        click.echo(f"{'[simulation] ' if simuler else ''}Copies antérieures au {b['seuil']:%d/%m/%Y} ({b['mois']} mois) : "
                   f"{b['copies']} copie(s), {b['fichiers']} fichier(s) {'à supprimer' if simuler else 'supprimé(s)'}.")
        for e in b["erreurs"]:
            click.echo(f"  ✗ {e}")
        for f in b["fichiers_non_supprimes"]:
            click.echo(f"  ✗ fichier non supprimé : {f}")
        if b["erreurs"] or b["fichiers_non_supprimes"]:
            raise SystemExit(1)

    @app.cli.command("reprendre-travaux")
    def reprendre_travaux():
        """Relance les travaux IA (correction, corrigés, publication) interrompus par un arrêt du serveur."""
        n = travail_service.reprendre_orphelins(tout=True)
        click.echo(f"{n} travail(aux) repris.")
