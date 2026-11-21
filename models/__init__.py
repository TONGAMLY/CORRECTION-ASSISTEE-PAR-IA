"""Accès aux données (SQL via SQLAlchemy). Aucune règle métier ici : une fonction = une requête.

Importer ici chaque nouveau module pour que sa table soit créée par db.init_db() (SQLite des tests).
"""
from models import copie, correction, cours, examen, journal, parametre, tentative, travail, type_examen, utilisateur  # noqa: F401
