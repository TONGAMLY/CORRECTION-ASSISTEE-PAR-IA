"""Diagnostic de connexion : python database/diagnostic_connexion.py [email] [mot_de_passe]"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sqlalchemy import create_engine  # noqa: E402
from werkzeug.security import check_password_hash  # noqa: E402

from config import Config  # noqa: E402

email = (sys.argv[1] if len(sys.argv) > 1 else "admin@correctia.cm").strip().lower()
pwd = sys.argv[2] if len(sys.argv) > 2 else "Correctia@2026"
with create_engine(Config.SQLALCHEMY_DATABASE_URI).connect() as c:
    print("Base :", c.exec_driver_sql("SELECT DATABASE()").scalar())
    rows = c.exec_driver_sql("SELECT id, email, `role`, actif, echecs_connexion, verrouille_jusqua, LEFT(mot_de_passe_hash, 22) FROM utilisateur").fetchall()
    print("Utilisateurs (%d) :" % len(rows))
    for r in rows:
        print("  ", tuple(r))
    u = c.exec_driver_sql("SELECT mot_de_passe_hash FROM utilisateur WHERE email = %s", (email,)).fetchone()
    print("\nCompte", email, "->", "INTROUVABLE" if u is None else "trouvé")
    if u:
        print("Mot de passe '%s' valide :" % pwd, check_password_hash(u[0], pwd))
    print("\n5 derniers événements du journal :")
    for r in c.exec_driver_sql("SELECT date_action, action, valeur_apres FROM journal_activite ORDER BY id DESC LIMIT 5"):
        print("  ", tuple(r))
