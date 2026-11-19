import csv
import io

from flask import Response, abort, flash, redirect, render_template, request, session, url_for

from controllers._guards import role_blueprint
from services import admin_service, auth_service, journal_service, repository as repo, settings_service, subject_service, user_service

bp = role_blueprint("admin", "/admin", "administrateur")


@bp.get("/")
def dashboard():
    return render_template("admin/dashboard.html", **admin_service.dashboard())


@bp.get("/utilisateurs")
def users():
    return render_template("admin/users.html", users=repo.list_users())


@bp.post("/utilisateurs/<int:user_id>")
def user_update(user_id):
    ok, msg = user_service.update_user(session["user"]["id"], user_id, request.form)
    flash(msg, "success" if ok else "danger")
    return redirect(url_for("admin.users"))


@bp.post("/utilisateurs/<int:user_id>/reinitialiser")
def user_reset(user_id):
    ok, msg, _ = user_service.reset_password(session["user"]["id"], user_id)
    flash(msg, "warning" if ok else "danger")
    return redirect(url_for("admin.users"))


@bp.route("/utilisateurs/nouveau", methods=["GET", "POST"])
def user_form():
    """Création d'un compte : mot de passe temporaire, matricule (étudiant), matières affectées (enseignant)."""
    form, chosen = {"role": "enseignant", "actif": "on"}, []
    if request.method == "POST":
        form = request.form
        chosen = [int(x) for x in request.form.getlist("cours_ids") if x.isdigit()]
        ok, msg = auth_service.create_user(
            request.form.get("nom"), request.form.get("prenom"), request.form.get("email"), request.form.get("role"),
            request.form.get("mot_de_passe"), matricule=request.form.get("matricule"),
            actif=bool(request.form.get("actif")), auteur_id=session["user"]["id"], cours_ids=chosen, doit_changer=True)
        if ok:
            flash(msg, "success")
            return redirect(url_for("admin.users"))
        flash(msg, "danger")
    return render_template("admin/user_form.html", courses=user_service.course_choices(), form=form, chosen=chosen)


@bp.get("/matieres")
def subjects():
    return render_template("admin/subjects.html", subjects=subject_service.list_subjects(), types=subject_service.list_types(),
                           teachers=subject_service.list_teachers(), session_modes=subject_service.SESSION_MODES)


def _subject_page(cours_id):
    years, default_year = subject_service.academic_years()
    subject = {"annee": default_year, "teacher_ids": []}
    if cours_id is not None:
        subject = subject_service.get_subject(cours_id) or abort(404)
    if request.method == "POST":
        teacher_ids = [int(x) for x in request.form.getlist("teacher_ids") if x.isdigit()]
        ok, msg = subject_service.save_subject(session["user"]["id"], cours_id, request.form, teacher_ids)
        if ok:
            flash(msg, "success")
            return redirect(url_for("admin.subjects"))
        flash(msg, "danger")
        subject = {**subject, "code": request.form.get("code", ""), "nom": request.form.get("intitule", ""),
                   "annee": request.form.get("annee", ""), "teacher_ids": teacher_ids}
    return render_template("admin/subject_form.html", subject=subject, years=years, teachers=subject_service.list_teachers(), edit=cours_id is not None)


@bp.route("/matieres/nouvelle", methods=["GET", "POST"])
def subject_new():
    return _subject_page(None)


@bp.route("/matieres/<int:cours_id>/modifier", methods=["GET", "POST"])
def subject_edit(cours_id):
    return _subject_page(cours_id)


@bp.post("/matieres/types")
def type_save():
    tid = request.form.get("id", type=int)
    ok, msg = subject_service.save_type(session["user"]["id"], tid, request.form.get("libelle"), request.form.get("description"), bool(request.form.get("actif")),
                                      request.form.get("sessions"))
    flash(msg, "success" if ok else "danger")
    return redirect(url_for("admin.subjects"))


@bp.post("/matieres/affecter")
def subject_assign():
    ok, msg = subject_service.assign_teacher(session["user"]["id"], request.form.get("enseignant", type=int), request.form.get("matiere", type=int))
    flash(msg, "success" if ok else "danger")
    return redirect(url_for("admin.subjects"))


@bp.route("/parametres", methods=["GET", "POST"])
def settings():
    if request.method == "POST":
        ok, msg = settings_service.save(session["user"]["id"], request.form)
        flash(msg, "success" if ok else "danger")
        return redirect(url_for("admin.settings"))
    return render_template("admin/settings.html", s=settings_service.get())


PERIODES = {"1": 1, "7": 7, "30": 30, "90": 90, "": None}


def _journal_filters():
    jours = request.args.get("periode", "7")
    return dict(texte=request.args.get("q"), auteur_id=request.args.get("auteur", type=int),
                jours=PERIODES.get(jours, 7)), jours


@bp.get("/journal")
def journal():
    f, jours = _journal_filters()
    return render_template("admin/journal.html", entries=journal_service.entries(**f), authors=journal_service.authors(),
                           f={"q": request.args.get("q", ""), "auteur": request.args.get("auteur", type=int), "periode": jours})


@bp.get("/journal.csv")
def journal_csv():
    f, _ = _journal_filters()
    out = io.StringIO()
    w = csv.writer(out, delimiter=";")
    w.writerow(["Date", "Auteur", "Action", "Objet", "Avant", "Après"])
    for e in journal_service.entries(**f, limite=5000):
        w.writerow([e["date"], e["auteur"], e["action"], e["objet"], e["avant"], e["apres"]])
    return Response("\ufeff" + out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=journal.csv"})
