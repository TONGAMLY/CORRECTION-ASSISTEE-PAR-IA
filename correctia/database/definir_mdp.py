"""Définit le mot de passe d'un compte existant avec le hachage de l'application, et le déverrouille.

Usage : python database/definir_mdp.py kevin.essomba@etu.demo.test "Etudiant@2026"
Le compte devra changer ce mot de passe à sa première connexion."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sqlalchemy import create_engine  # noqa: E402
from werkzeug.security import check_password_hash, generate_password_hash  # noqa: E402

from config import Config  # noqa: E402

if len(sys.argv) != 3:
    sys.exit(__doc__)
email, mdp = sys.argv[1].strip().lower(), sys.argv[2]
h = generate_password_hash(mdp)
assert check_password_hash(h, mdp)
with create_engine(Config.SQLALCHEMY_DATABASE_URI).connect() as c:
    r = c.exec_driver_sql("UPDATE utilisateur SET mot_de_passe_hash = %s, actif = 1, echecs_connexion = 0, verrouille_jusqua = NULL, "
                          "doit_changer_mdp = 1 WHERE email = %s", (h, email))
    c.commit()
    print("Mot de passe défini." if r.rowcount else f"Aucun compte « {email} » : appliquez d'abord database/etudiants_copies_test.sql.")
