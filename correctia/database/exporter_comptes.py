"""Exporte les comptes, matières, affectations et types d'examen de VOTRE base dans un fichier SQL à partager.

Usage :  python database/exporter_comptes.py            -> écrit database/comptes_partage.sql
Chez un camarade (après schema.sql et les migrations) :
         python database/appliquer_sql.py database/comptes_partage.sql

Le fichier contient adresses e-mail et mots de passe CHIFFRÉS : ne le publiez pas sur GitHub, envoyez-le en privé.
Il est idempotent : le rejouer met à jour les lignes existantes (clés : e-mail, code de cours, libellé du type).
"""
import sys
from pathlib import Path


def lit(v):
    """Valeur SQL (NULL, nombre ou chaîne échappée). Le « ; » devient CHAR(59) pour ne pas couper l'instruction."""
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, int):
        return str(v)
    s = str(v).replace("\\", "\\\\").replace("'", "''").replace("\r", "\\r").replace("\n", "\\n").replace("\0", "\\0")
    return "CONCAT(" + ", CHAR(59), ".join(f"'{p}'" for p in s.split(";")) + ")" if ";" in s else f"'{s}'"


def build(base, utilisateurs, cours, affectations, types):
    """utilisateurs : (nom, prenom, email, hash, role, matricule, actif, doit_changer_mdp) ;
    cours : (code, intitule, annee) ; affectations : (code_cours, email) ; types : (libelle, description, actif)."""
    out = [f"-- Comptes partagés — généré par database/exporter_comptes.py (contient des mots de passe chiffrés : ne pas publier)",
           f"USE {base};", ""]
    for nom, prenom, email, h, role, mat, actif, chg in utilisateurs:
        out.append("INSERT INTO utilisateur (nom, prenom, email, mot_de_passe_hash, `role`, matricule, actif, doit_changer_mdp) VALUES "
                   f"({lit(nom)}, {lit(prenom)}, {lit(email)}, {lit(h)}, {lit(role)}, {lit(mat)}, {lit(actif)}, {lit(chg)}) "
                   "ON DUPLICATE KEY UPDATE nom = VALUES(nom), prenom = VALUES(prenom), mot_de_passe_hash = VALUES(mot_de_passe_hash), "
                   "`role` = VALUES(`role`), matricule = VALUES(matricule), actif = VALUES(actif), doit_changer_mdp = VALUES(doit_changer_mdp);")
    out.append("")
    for code, intitule, annee in cours:
        out.append(f"INSERT INTO cours (code, intitule, annee_academique) VALUES ({lit(code)}, {lit(intitule)}, {lit(annee)}) "
                   "ON DUPLICATE KEY UPDATE intitule = VALUES(intitule), annee_academique = VALUES(annee_academique);")
    out.append("")
    for libelle, description, actif in types:
        out.append(f"INSERT INTO type_examen (libelle, description, actif) VALUES ({lit(libelle)}, {lit(description)}, {lit(actif)}) "
                   "ON DUPLICATE KEY UPDATE description = VALUES(description), actif = VALUES(actif);")
    out.append("")
    for code, email in affectations:
        out.append("INSERT IGNORE INTO affectation (cours_id, utilisateur_id) SELECT c.id, u.id FROM cours c JOIN utilisateur u "
                   f"ON u.email = {lit(email)} WHERE c.code = {lit(code)};")
    return "\n".join(out) + "\n"


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from sqlalchemy import create_engine
    from config import Config

    engine = create_engine(Config.SQLALCHEMY_DATABASE_URI)
    q = engine.connect().exec_driver_sql
    utilisateurs = q("SELECT nom, prenom, email, mot_de_passe_hash, `role`, matricule, actif, doit_changer_mdp FROM utilisateur ORDER BY id").all()
    cours = q("SELECT code, intitule, annee_academique FROM cours ORDER BY id").all()
    affectations = q("SELECT c.code, u.email FROM affectation a JOIN cours c ON c.id = a.cours_id "
                     "JOIN utilisateur u ON u.id = a.utilisateur_id ORDER BY a.id").all()
    types = q("SELECT libelle, description, actif FROM type_examen ORDER BY id").all()
    cible = Path(__file__).resolve().parent / "comptes_partage.sql"
    cible.write_text(build(engine.url.database, utilisateurs, cours, affectations, types), encoding="utf-8")
    print(f"{cible} : {len(utilisateurs)} compte(s), {len(cours)} matière(s), {len(affectations)} affectation(s), {len(types)} type(s).")


if __name__ == "__main__":
    main()
