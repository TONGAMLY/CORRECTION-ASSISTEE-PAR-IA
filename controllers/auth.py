from flask import Blueprint, flash, redirect, render_template, request, session, url_for

from controllers._guards import login_required
from services import auth_service, journal_service, ratelimit_service, repository, user_service

bp = Blueprint("auth", __name__)
HOME = {"administrateur": "admin.dashboard", "enseignant": "enseignant.dashboard", "etudiant": "etudiant.results"}


def _safe_next(target):
    """N'accepte qu'un chemin interne (« /... »), jamais « //site » ni une URL complète : évite la redirection ouverte."""
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return None


@bp.get("/")
def index():
    user = session.get("user")
    return redirect(url_for(HOME[user["role"]] if user else "auth.login"))


@bp.route("/connexion", methods=["GET", "POST"])
def login():
    """F1. La vérification se fait dans repository.authenticate() ; le jeton CSRF est contrôlé avant (csrf.py)."""
    user = session.get("user")
    if user and request.method == "GET":
        return redirect(url_for(HOME[user["role"]]))
    error, email = False, ""
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        ip = ratelimit_service.ip_client()
        attente = ratelimit_service.attente_minutes(ip)
        if attente:                                  # trop d'échecs depuis cette adresse : refusé AVANT de toucher au compte (aucun verrouillage possible)
            return render_template("auth/login.html", error=False, email=email, limite=attente), 429
        found = repository.authenticate(email, request.form.get("password", ""))
        if not found and ratelimit_service.enregistrer(ip):
            journal_service.log(None, "CONNEXION_LIMITEE", "utilisateur", apres=f"adresse {ip} bloquée après trop d'échecs")
        if found:
            remember = bool(request.form.get("remember"))
            session.clear()  # nouvelle session : évite la fixation de session
            session["user"] = found
            session.permanent = remember  # cochée : cookie de 7 jours ; sinon il disparaît à la fermeture du navigateur
            return redirect(_safe_next(request.args.get("next")) or url_for(HOME[found["role"]]))
        error = True
    return render_template("auth/login.html", error=error, email=email, limite=0)


@bp.route("/mot-de-passe-oublie", methods=["GET", "POST"])
def forgot():
    """Pas d'envoi d'e-mail : la demande est tracée et l'administrateur remet un mot de passe temporaire.
    Réponse identique que le compte existe ou non."""
    sent = request.method == "POST"
    if sent:
        ip = ratelimit_service.ip_client()
        if ratelimit_service.attente_minutes(ip, "reset"):
            return render_template("auth/forgot.html", sent=False, limite=True), 429
        ratelimit_service.enregistrer(ip, "reset")
        user_service.request_reset(request.form.get("email"))
    return render_template("auth/forgot.html", sent=sent)


@bp.get("/deconnexion")
def logout():
    session.clear()
    return redirect(url_for("auth.login"))


@bp.get("/profil")
@login_required
def profile():
    u = session["user"]
    info = auth_service.profile_info(u["id"]) or {  # compte introuvable en base : on affiche ce que la session contient
        "nom": u.get("famille", u.get("nom", "")), "prenom": u.get("prenom", ""), "email": u.get("email", ""), "role": u["role"],
        "matricule": u.get("rattachement", ""), "matieres": "", "doit_changer": False}
    return render_template("auth/profile.html", info=info, forced=bool(session["user"].get("doit_changer_mdp")))


@bp.post("/mot-de-passe")
@login_required
def change_password():
    """Commun aux 3 rôles ; lève l'obligation de changement (mot de passe temporaire) en cas de succès."""
    nouveau = request.form.get("nouveau", "")
    if nouveau != request.form.get("confirmation", ""):
        flash("La confirmation ne correspond pas au nouveau mot de passe.", "danger")
    else:
        ok, msg = auth_service.change_password(session["user"]["id"], request.form.get("ancien", ""), nouveau)
        flash(msg, "success" if ok else "danger")
        if ok:
            session["user"] = {**session["user"], "doit_changer_mdp": False}
            return redirect(url_for("auth.index"))
    return redirect(url_for("auth.profile"))
