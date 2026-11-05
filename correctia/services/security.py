"""Mots de passe : hachage et règle de validité. N'accède pas à la base.

Ne jamais journaliser ni afficher un mot de passe ou un hash."""
from flask import current_app
from werkzeug.security import check_password_hash, generate_password_hash


def hacher(mot_de_passe):
    return generate_password_hash(mot_de_passe)


def verifier(hash_stocke, mot_de_passe):
    return check_password_hash(hash_stocke, mot_de_passe or "")


# Hash factice : comparé quand l'e-mail est inconnu, pour que le temps de réponse ne révèle pas l'existence du compte.
HASH_FACTICE = generate_password_hash("mot-de-passe-factice-sans-valeur")


def valider_mot_de_passe(mot_de_passe):
    """Renvoie None si le mot de passe est valide, sinon un message d'erreur en français."""
    mini = current_app.config.get("PASSWORD_MIN_LENGTH", 8)
    if not mot_de_passe or len(mot_de_passe) < mini:
        return f"Le mot de passe doit contenir au moins {mini} caractères."
    return None
