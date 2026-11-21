"""Travaux de fond (correction IA, rédaction des corrigés, publication) : SQL uniquement. Voir services/travail_service.py.

Le suivi est en base (et non dans un dictionnaire du processus) : il survit au redémarrage, il est le même quel que soit le worker qui
répond, et un travail interrompu peut être repris à partir de `done`."""
import json
from datetime import datetime

from sqlalchemy import ForeignKey, String, Text, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from db import get_session
from models.base import Base, maintenant

ACTIFS = ("running",)


class TravailIA(Base):
    __tablename__ = "travail_ia"

    id: Mapped[int] = mapped_column(primary_key=True)
    genre: Mapped[str] = mapped_column(String(20))                 # correction | corriges | publication
    examen_id: Mapped[int] = mapped_column(ForeignKey("examen.id"))
    auteur_id: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    cle_active: Mapped[str | None] = mapped_column(String(40), unique=True)   # « genre:examen » tant que le travail tourne, NULL ensuite : un seul actif
    etat: Mapped[str] = mapped_column(String(12), default="running")          # running | done | stopped
    total: Mapped[int] = mapped_column(default=0)
    done: Mapped[int] = mapped_column(default=0)
    erreurs: Mapped[int] = mapped_column(default=0)
    ok: Mapped[int | None] = mapped_column()                       # publication : réussite
    message: Mapped[str] = mapped_column(Text, default="")
    elements: Mapped[str | None] = mapped_column(Text)             # JSON : identifiants à traiter dans l'ordre (NULL = travail d'un seul bloc)
    proprietaire: Mapped[str] = mapped_column(String(40), default="")   # processus qui exécute le travail
    date_debut: Mapped[datetime] = mapped_column(default=maintenant)
    date_maj: Mapped[datetime] = mapped_column(default=maintenant)


def get(travail_id):
    return get_session().get(TravailIA, travail_id)


def creer(genre, examen_id, elements, total, proprietaire, auteur_id=None):
    """Crée le travail, ou renvoie None si un travail du même genre tourne déjà pour cet examen (clé unique)."""
    s = get_session()
    t = TravailIA(genre=genre, examen_id=examen_id, auteur_id=auteur_id, cle_active=f"{genre}:{examen_id}", total=total,
                  elements=None if elements is None else json.dumps(list(elements)), proprietaire=proprietaire)
    try:
        with s.begin_nested():
            s.add(t)
            s.flush()
    except IntegrityError:
        return None
    return t


def dernier(genre, examen_id):
    # populate_existing : un autre processus (ou thread, session distincte) a pu modifier la ligne depuis qu'elle est en mémoire
    return get_session().scalar(select(TravailIA).where(TravailIA.genre == genre, TravailIA.examen_id == examen_id)
                                .order_by(TravailIA.id.desc()).execution_options(populate_existing=True))


def en_cours(examen_id=None):
    stmt = select(TravailIA).where(TravailIA.etat == "running")
    if examen_id is not None:
        stmt = stmt.where(TravailIA.examen_id == examen_id)
    return list(get_session().scalars(stmt.order_by(TravailIA.id).execution_options(populate_existing=True)))


def elements_de(t):
    return None if t.elements is None else json.loads(t.elements)


def progression(travail_id, done, erreurs, message=None):
    t = get_session().get(TravailIA, travail_id)
    t.done, t.erreurs, t.date_maj = done, erreurs, maintenant()
    if message:
        t.message = message[:2000]
    get_session().flush()


def terminer(travail_id, etat, message="", ok=None):
    t = get_session().get(TravailIA, travail_id)
    t.etat, t.cle_active, t.date_maj = etat, None, maintenant()
    if message:
        t.message = message[:2000]
    if ok is not None:
        t.ok = 1 if ok else 0
    get_session().flush()


def adopter(travail_id, proprietaire, vu_a):
    """Prend la main sur un travail dont le propriétaire a disparu. Atomique : un seul processus gagne (compare-and-set sur date_maj)."""
    r = get_session().execute(update(TravailIA).where(TravailIA.id == travail_id, TravailIA.etat == "running", TravailIA.date_maj == vu_a)
                              .values(proprietaire=proprietaire, date_maj=maintenant()))
    get_session().flush()
    return r.rowcount == 1


def appartient(travail_id, proprietaire):
    t = get_session().get(TravailIA, travail_id)
    get_session().refresh(t)
    return t.etat == "running" and t.proprietaire == proprietaire
