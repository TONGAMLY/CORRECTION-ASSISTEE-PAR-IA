"""Table `utilisateur` : SQL uniquement. Les règles (verrouillage, rôles de l'application) sont dans services/auth_service.py."""
from datetime import datetime

from sqlalchemy import CheckConstraint, String, select
from sqlalchemy.orm import Mapped, mapped_column

from db import get_session
from models.base import Base, maintenant


class Utilisateur(Base):
    __tablename__ = "utilisateur"
    __table_args__ = (
        CheckConstraint("role IN ('ADMIN','ENSEIGNANT','ETUDIANT')", name="ck_utilisateur_role"),
        CheckConstraint("role <> 'ETUDIANT' OR matricule IS NOT NULL", name="ck_utilisateur_matricule"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    nom: Mapped[str] = mapped_column(String(100))
    prenom: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(255), unique=True)  # toujours en minuscules
    mot_de_passe_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20))  # 'ADMIN' | 'ENSEIGNANT' | 'ETUDIANT'
    matricule: Mapped[str | None] = mapped_column(String(50), unique=True)
    actif: Mapped[bool] = mapped_column(default=True)
    date_creation: Mapped[datetime] = mapped_column(default=maintenant)
    # Anti force brute
    echecs_connexion: Mapped[int] = mapped_column(default=0)
    verrouille_jusqua: Mapped[datetime | None] = mapped_column(default=None)
    doit_changer_mdp: Mapped[bool] = mapped_column(default=False)  # mot de passe temporaire à changer


def get_by_email(email):
    return get_session().scalar(select(Utilisateur).where(Utilisateur.email == email))


def list_all():
    return list(get_session().scalars(select(Utilisateur).order_by(Utilisateur.nom, Utilisateur.prenom)))


def get_by_matricule(matricule):
    return get_session().scalar(select(Utilisateur).where(Utilisateur.matricule == matricule))


def list_by_role(role):
    stmt = select(Utilisateur).where(Utilisateur.role == role, Utilisateur.actif.is_(True)).order_by(Utilisateur.nom, Utilisateur.prenom)
    return list(get_session().scalars(stmt))


def get_by_id(user_id):
    return get_session().get(Utilisateur, user_id)


def create(nom, prenom, email, mot_de_passe_hash, role, matricule=None, actif=True, doit_changer=False):
    """Ajoute l'utilisateur (flush sans commit : le service décide de valider)."""
    user = Utilisateur(nom=nom, prenom=prenom, email=email, mot_de_passe_hash=mot_de_passe_hash,
                       role=role, matricule=matricule, actif=actif, doit_changer_mdp=doit_changer)
    session = get_session()
    session.add(user)
    session.flush()
    return user


def update_password_hash(user, new_hash):
    user.mot_de_passe_hash = new_hash
    user.doit_changer_mdp = False


def set_actif(user, actif):
    user.actif = actif


def increment_failures(user):
    user.echecs_connexion += 1
    return user.echecs_connexion


def lock_until(user, until):
    user.verrouille_jusqua = until
    user.echecs_connexion = 0


def reset_failures(user):
    user.echecs_connexion = 0
    user.verrouille_jusqua = None


def update_profile(user, nom, prenom, email, matricule):
    user.nom, user.prenom, user.email, user.matricule = nom, prenom, email, matricule
    get_session().flush()


def set_temp_password(user, new_hash):
    """Mot de passe temporaire : à changer à la prochaine connexion ; lève un éventuel verrouillage."""
    user.mot_de_passe_hash, user.doit_changer_mdp = new_hash, True
    user.echecs_connexion, user.verrouille_jusqua = 0, None


def count_by_role():
    """{role: (total, actifs)}"""
    from sqlalchemy import case, func
    stmt = select(Utilisateur.role, func.count(Utilisateur.id), func.sum(case((Utilisateur.actif.is_(True), 1), else_=0))).group_by(Utilisateur.role)
    return {r: (n, int(a or 0)) for r, n, a in get_session().execute(stmt)}


def count_active_admins():
    from sqlalchemy import func
    return get_session().scalar(select(func.count(Utilisateur.id)).where(Utilisateur.role == "ADMIN", Utilisateur.actif.is_(True))) or 0
