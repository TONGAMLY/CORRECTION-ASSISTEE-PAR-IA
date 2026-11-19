"""Table `journal_activite` : insertion seule (déclencheurs MySQL : ni modification ni suppression)."""
from datetime import datetime

from sqlalchemy import ForeignKey, String, Text, func, or_, select
from sqlalchemy.orm import Mapped, mapped_column

from db import get_session
from models.base import Base, maintenant
from models.utilisateur import Utilisateur


class JournalActivite(Base):
    __tablename__ = "journal_activite"

    id: Mapped[int] = mapped_column(primary_key=True)
    auteur_id: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))  # vide = action du système
    action: Mapped[str] = mapped_column(String(100))        # ex. CONNEXION
    entite: Mapped[str] = mapped_column(String(100))        # ex. utilisateur
    entite_id: Mapped[int | None] = mapped_column()
    valeur_avant: Mapped[str | None] = mapped_column(Text)
    valeur_apres: Mapped[str | None] = mapped_column(Text)
    date_action: Mapped[datetime] = mapped_column(default=maintenant)


def insert(auteur_id, action, entite, entite_id=None, valeur_avant=None, valeur_apres=None):
    get_session().add(JournalActivite(auteur_id=auteur_id, action=action, entite=entite, entite_id=entite_id,
                                      valeur_avant=valeur_avant, valeur_apres=valeur_apres))


def last_logins():
    """{auteur_id: date de la dernière connexion réussie}"""
    stmt = (select(JournalActivite.auteur_id, func.max(JournalActivite.date_action))
            .where(JournalActivite.action == "CONNEXION", JournalActivite.auteur_id.is_not(None))
            .group_by(JournalActivite.auteur_id))
    return dict(get_session().execute(stmt).all())


def search(texte=None, auteur_id=None, depuis=None, limite=500):
    """[(entrée, nom_auteur ou None)], récentes d'abord. `texte` cherche dans l'action, l'objet et les valeurs."""
    stmt = (select(JournalActivite, Utilisateur.nom, Utilisateur.prenom)
            .outerjoin(Utilisateur, Utilisateur.id == JournalActivite.auteur_id)
            .order_by(JournalActivite.date_action.desc(), JournalActivite.id.desc()).limit(limite))
    if texte:
        stmt = stmt.where(or_(*(c.contains(texte, autoescape=True) for c in
                               (JournalActivite.action, JournalActivite.entite, JournalActivite.valeur_avant, JournalActivite.valeur_apres))))
    if auteur_id:
        stmt = stmt.where(JournalActivite.auteur_id == auteur_id)
    if depuis:
        stmt = stmt.where(JournalActivite.date_action >= depuis)
    return get_session().execute(stmt).all()


def authors():
    """[(id, nom, prénom)] des utilisateurs apparaissant dans le journal."""
    stmt = (select(Utilisateur.id, Utilisateur.nom, Utilisateur.prenom)
            .where(Utilisateur.id.in_(select(JournalActivite.auteur_id).where(JournalActivite.auteur_id.is_not(None))))
            .order_by(Utilisateur.nom, Utilisateur.prenom))
    return get_session().execute(stmt).all()


def pending_reset_requests():
    """{utilisateur_id: date de la demande} pour les demandes de réinitialisation pas encore traitées."""
    s = get_session()
    asked = dict(s.execute(select(JournalActivite.entite_id, func.max(JournalActivite.date_action))
                           .where(JournalActivite.action == "MDP_OUBLIE_DEMANDE").group_by(JournalActivite.entite_id)).all())
    done = dict(s.execute(select(JournalActivite.entite_id, func.max(JournalActivite.date_action))
                          .where(JournalActivite.action == "MDP_REINITIALISE").group_by(JournalActivite.entite_id)).all())
    return {uid: d for uid, d in asked.items() if uid is not None and (uid not in done or done[uid] < d)}
