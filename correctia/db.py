"""Connexion SQLAlchemy : un moteur pour l'application, une session par requête (stockée dans flask.g).

Règle de dépendance : controllers -> services -> models -> db.
La base MySQL est créée par database/schema.sql (+ migrations). SQLAlchemy ne crée les tables
que pour SQLite (tests), car create_all ne crée ni les triggers ni les vues.
"""
from flask import g
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

_engine = None
_Session = None


def init_app(app):
    global _engine, _Session
    uri = app.config["SQLALCHEMY_DATABASE_URI"]
    _engine = create_engine(uri, pool_pre_ping=True)
    if uri.startswith("sqlite"):
        @event.listens_for(_engine, "connect")
        def _foreign_keys(dbapi_conn, _record):  # sinon SQLite ignore les clés étrangères
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys = ON")
            cur.close()
    _Session = sessionmaker(bind=_engine, expire_on_commit=False)
    app.teardown_appcontext(_close_session)
    init_db()


def get_session():
    """Session SQLAlchemy de la requête en cours."""
    if "db_session" not in g:
        g.db_session = _Session()
    return g.db_session


def commit():
    get_session().commit()


def rollback():
    get_session().rollback()


def _close_session(_exc=None):
    session = g.pop("db_session", None)
    if session is not None:
        session.close()


def init_db():
    """SQLite (tests) : crée les tables. MySQL : rien à faire ici, exécuter database/schema.sql. Renvoie True si créé."""
    if _engine.dialect.name != "sqlite":
        return False
    from models.base import Base
    import models  # noqa: F401  (enregistre toutes les tables dans Base.metadata)
    Base.metadata.create_all(_engine)
    return True
