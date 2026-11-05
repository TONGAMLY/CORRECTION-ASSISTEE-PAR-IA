"""Applique un fichier .sql simple (sans DELIMITER) avec la connexion du .env.

Usage : python database/appliquer_sql.py database/migrations/002_auth.sql
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sqlalchemy import create_engine  # noqa: E402

from config import Config  # noqa: E402

if len(sys.argv) != 2:
    sys.exit(__doc__)
texte = "\n".join(l for l in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines() if not l.strip().startswith("--"))
engine = create_engine(Config.SQLALCHEMY_DATABASE_URI)
with engine.connect() as cnx:  # une seule connexion : les variables @s survivent entre les instructions
    for instruction in (s.strip() for s in texte.split(";")):
        if instruction:
            cnx.exec_driver_sql(instruction)
    cnx.commit()
    cols = [r[0] for r in cnx.exec_driver_sql("SHOW COLUMNS FROM utilisateur")]
print("Colonnes de utilisateur :", ", ".join(cols))
