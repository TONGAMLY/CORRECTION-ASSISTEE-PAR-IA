from flask import abort, flash, redirect, render_template, request, session, url_for

from controllers._guards import role_blueprint
from services import repository as repo, student_service

bp = role_blueprint("etudiant", "/etudiant", "etudiant")


def me():
    return session["user"]["id"]


@bp.get("/")
def results():
    return render_template("etudiant/results.html", rows=repo.list_student_results(me()))


@bp.get("/releve")
def releve():
    """Relevé de notes imprimable (Imprimer → Enregistrer au format PDF)."""
    return render_template("etudiant/releve.html", rows=repo.list_student_results(me()))


@bp.get("/examens/<int:exam_id>")
def detail(exam_id):
    row = repo.get_student_result(me(), exam_id) or abort(404)
    return render_template("etudiant/detail.html", row=row, details=repo.list_student_questions(me(), exam_id))


@bp.post("/recorrections/demander")
def regrade_create():
    exam_id = request.form.get("examen", type=int)
    ok, msg = student_service.request_regrade(me(), exam_id, request.form.get("question", type=int), request.form.get("motif"))
    flash(msg, "success" if ok else "danger")
    return redirect(url_for("etudiant.regrades") if ok else url_for("etudiant.detail", exam_id=exam_id))


@bp.get("/recorrections")
def regrades():
    return render_template("etudiant/regrades.html", items=repo.list_regrades(me()))


@bp.get("/profil")
def profile():
    return redirect(url_for("auth.profile"))
