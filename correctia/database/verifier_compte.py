"""Diagnostique la connexion d'un compte : existe-t-il, est-il actif/verrouillé, le mot de passe correspond-il, quelles matières ?

Usage : python database/verifier_compte.py kevin.essomba@etu.demo.test "Etudiant@2026"
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sqlalchemy import create_engine  # noqa: E402
from werkzeug.security import check_password_hash  # noqa: E402

from config import Config  # noqa: E402

if len(sys.argv) != 3:
    sys.exit(__doc__)
email, mdp = sys.argv[1].strip(), sys.argv[2]
with create_engine(Config.SQLALCHEMY_DATABASE_URI).connect() as c:
    u = c.exec_driver_sql("SELECT id, role, actif, echecs_connexion, verrouille_jusqua, doit_changer_mdp, mot_de_passe_hash, matricule "
                          "FROM utilisateur WHERE email = %s", (email,)).first()
    if u is None:
        sys.exit(f"Aucun compte « {email} » dans la base {Config.SQLALCHEMY_DATABASE_URI.rsplit('/', 1)[-1]} : "
                 "relancez database/etudiants_copies_test.sql (rien n'est enregistré si le script s'arrête en erreur).")
    print(f"Compte trouvé : rôle {u[1]}, actif={u[2]}, échecs de connexion={u[3]}, verrouillé jusqu'à={u[4]}, matricule={u[7]}")
    print("Mot de passe correct :", check_password_hash(u[6], mdp))
    for r in c.exec_driver_sql("SELECT co.code, co.intitule FROM affectation a JOIN cours co ON co.id = a.cours_id WHERE a.utilisateur_id = %s", (u[0],)):
        print("Matière :", r[0], "-", r[1])
