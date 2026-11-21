"""Base MySQL TEMPORAIRE pour lancer la suite de tests sur le moteur de production (P5.4).

Usage :  TEST_MYSQL_URL="mysql+pymysql://root:MOT_DE_PASSE@localhost:3306/" python -m pytest tests -q
(PowerShell :  $env:TEST_MYSQL_URL="mysql+pymysql://root:...@localhost:3306/" ; python -m pytest tests -q)
Une base `aicia_test_<hex>` est créée à partir de database/schema.sql (tables, contraintes ET déclencheurs), puis supprimée à la fin.
Le compte indiqué doit avoir le droit CREATE/DROP DATABASE. Sans TEST_MYSQL_URL, les tests utilisent SQLite comme avant."""
import atexit
import re
import uuid
from pathlib import Path

SCHEMA = Path(__file__).resolve().parent.parent / "database" / "schema.sql"


def decouper(sql):
    """Instructions d'un script MySQL, en comprenant `DELIMITER` (déclencheurs) et en ignorant les commentaires `--`."""
    delim, courant, out = ";", [], []
    for ligne in sql.splitlines():
        if ligne.strip().upper().startswith("DELIMITER"):
            delim = ligne.split(None, 1)[1].strip()
            continue
        if ligne.strip().startswith("--"):
            continue
        courant.append(ligne)
        if ligne.rstrip().endswith(delim):
            instr = "\n".join(courant).rstrip()
            out.append(instr[: -len(delim)].strip())
            courant = []
    if "\n".join(courant).strip():
        out.append("\n".join(courant).strip())
    return [i for i in out if i]


def creer_base_temporaire(url_admin):
    """Crée la base temporaire ; renvoie son URL SQLAlchemy. La suppression est programmée à la sortie du processus."""
    from sqlalchemy import create_engine
    nom = "aicia_test_" + uuid.uuid4().hex[:10]
    racine = url_admin.rstrip("/").split("?")[0]
    admin = create_engine(racine + "/", isolation_level="AUTOCOMMIT")
    script = re.sub(r"\bcorrection_ia\b", nom, SCHEMA.read_text(encoding="utf-8"))
    with admin.connect() as cnx:
        for instr in decouper(script):
            cnx.exec_driver_sql(instr.replace("%", "%%"))

    def supprimer():
        with admin.connect() as cnx:
            cnx.exec_driver_sql(f"DROP DATABASE IF EXISTS `{nom}`")
    atexit.register(supprimer)
    return f"{racine}/{nom}?charset=utf8mb4"
