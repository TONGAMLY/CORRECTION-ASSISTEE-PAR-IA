from flask import abort, current_app, flash, get_flashed_messages, jsonify, redirect, render_template, request, send_from_directory, session, url_for

from controllers._guards import role_blueprint
from services import copy_service, ia_service, lecture_service, epreuve_service, exam_service, question_service, publication_service, regrade_service, report_service, repository as repo

bp = role_blueprint("enseignant", "/enseignant", "enseignant")


def me():
    return session["user"]["id"]


@bp.get("/")
def dashboard():
    return render_template("enseignant/dashboard.html", **repo.get_teacher_dashboard(me()))


@bp.get("/examens")
def exams():
    return render_template("enseignant/exams.html", exams=repo.list_exams(me()))


@bp.route("/examens/nouveau", methods=["GET", "POST"])
def exam_form():
    """Création d'un examen (brouillon) avec, en option, le PDF de l'épreuve (chemin stocké en base)."""
    form = {"matiere": request.args.get("matiere", ""), "session": "NORMALE", "note_sur": "20"}
    if request.method == "POST":
        form = request.form
        ok, res = exam_service.create_exam(me(), request.form, request.files.get("epreuve"))
        if ok:
            flash("Examen créé en brouillon.", "success")
            if request.form.get("action") == "continuer":
                a_epreuve = (repo.get_exam(res, me()) or {}).get("chemin_epreuve")
                if a_epreuve:  # épreuve déposée : on enchaîne sur la détection des questions
                    return redirect(url_for("enseignant.import_subject", exam_id=res))
                return redirect(url_for("enseignant.exam", exam_id=res, onglet="questions"))
            return redirect(url_for("enseignant.exams"))
        flash(res, "danger")
    return render_template("enseignant/exam_form.html", subjects=repo.list_assignable_subjects(me()),
                           types=repo.list_active_exam_types(), form=form)


@bp.get("/examens/<int:exam_id>")
def exam(exam_id):
    ex = repo.get_exam(exam_id, me()) or abort(404)
    questions = repo.list_questions(exam_id)
    groups = question_service.structure(exam_id)
    n, eid = request.args.get("q", type=int), request.args.get("ex", type=int)
    sel_ex = next((g for g in groups if g["id"] == eid), None) if eid else None     # on édite un exercice, pas une question
    q = None if sel_ex else next((x for x in questions if x["n"] == n), questions[0] if questions else None)
    cur = sel_ex or (next((g for g in groups if q and g["id"] == q["exercice_id"]), None))
    return render_template("enseignant/exam.html", exam=ex, questions=questions, groups=groups, q=q, cur=cur, sel_ex=sel_ex,
                           copies=copy_service.copies_of_exam(exam_id, me()), tab=request.args.get("onglet", "questions"),
                           total=sum(x["pts"] for x in questions),
                           ready=question_service.completeness(exam_id, ex["note_sur"]), ia=ia_service.status(exam_id))


@bp.post("/examens/<int:exam_id>/informations")
def exam_update(exam_id):
    repo.get_exam(exam_id, me()) or abort(404)
    _flash(exam_service.update_exam(me(), exam_id, request.form))
    return redirect(url_for("enseignant.exam", exam_id=exam_id, onglet="infos"))


@bp.get("/examens/<int:exam_id>/importer-epreuve")
def import_subject(exam_id):
    ex = repo.get_exam(exam_id, me()) or abort(404)
    detected = epreuve_service.analysis(me(), exam_id, refresh=bool(request.args.get("relire")))
    return render_template("enseignant/import_subject.html", exam=ex, detected=detected)


@bp.post("/examens/<int:exam_id>/importer-epreuve")
def import_subject_post(exam_id):
    repo.get_exam(exam_id, me()) or abort(404)
    ok, msg = epreuve_service.deposit(me(), exam_id, request.files.get("epreuve"))
    flash(msg, "success" if ok else "danger")
    return redirect(url_for("enseignant.import_subject", exam_id=exam_id))


@bp.post("/examens/<int:exam_id>/importer-epreuve/valider")
def import_subject_validate(exam_id):
    repo.get_exam(exam_id, me()) or abort(404)
    ok, msg = epreuve_service.import_questions(me(), exam_id, request.form)
    flash(msg, "success" if ok else "danger")
    if ok:
        return redirect(url_for("enseignant.exam", exam_id=exam_id, onglet="questions"))
    return redirect(url_for("enseignant.import_subject", exam_id=exam_id))


def _back(exam_id, q=None):
    return redirect(url_for("enseignant.exam", exam_id=exam_id, onglet="questions", q=q))


@bp.post("/examens/<int:exam_id>/questions")
def question_add(exam_id):
    repo.get_exam(exam_id, me()) or abort(404)
    ok, res = question_service.create_blank(me(), exam_id, request.form.get("exercice_id", type=int))
    if not ok:
        flash(res, "danger")
    return _back(exam_id, res if ok else None)


@bp.post("/examens/<int:exam_id>/exercices")
def exercice_add(exam_id):
    repo.get_exam(exam_id, me()) or abort(404)
    ok, res = question_service.create_exercice(me(), exam_id, request.form.get("titre"))
    if not ok:
        flash(res, "danger")
        return _back(exam_id)
    return redirect(url_for("enseignant.exam", exam_id=exam_id, onglet="questions", ex=res))


@bp.post("/examens/<int:exam_id>/exercices/<int:eid>")
def exercice_save(exam_id, eid):
    repo.get_exam(exam_id, me()) or abort(404)
    ok, msg = question_service.save_exercice(me(), exam_id, eid, request.form)
    flash(msg, "success" if ok else "danger")
    return redirect(url_for("enseignant.exam", exam_id=exam_id, onglet="questions", ex=eid))


@bp.post("/examens/<int:exam_id>/exercices/<int:eid>/supprimer")
def exercice_delete(exam_id, eid):
    repo.get_exam(exam_id, me()) or abort(404)
    ok, msg = question_service.delete_exercice(me(), exam_id, eid)
    flash(msg, "success" if ok else "danger")
    return _back(exam_id) if ok else redirect(url_for("enseignant.exam", exam_id=exam_id, onglet="questions", ex=eid))


@bp.post("/examens/<int:exam_id>/questions/<int:qid>")
def question_save(exam_id, qid):
    repo.get_exam(exam_id, me()) or abort(404)
    ok, msg = question_service.save(me(), exam_id, qid, request.form)
    flash(msg, "success" if ok else "danger")
    moved = next((x["n"] for x in repo.list_questions(exam_id) if x["id"] == qid), None)   # le rang change si la question change d'exercice
    return redirect(url_for("enseignant.exam", exam_id=exam_id, onglet="questions", q=moved or request.form.get("n", type=int)))


@bp.post("/examens/<int:exam_id>/questions/<int:qid>/supprimer")
def question_delete(exam_id, qid):
    repo.get_exam(exam_id, me()) or abort(404)
    ok, msg = question_service.delete(me(), exam_id, qid)
    flash(msg, "success" if ok else "danger")
    return _back(exam_id)


@bp.post("/examens/<int:exam_id>/questions/<int:qid>/criteres")
def critere_add(exam_id, qid):
    repo.get_exam(exam_id, me()) or abort(404)
    ok, msg = question_service.add_critere(me(), exam_id, qid, request.form.get("libelle"), request.form.get("points"))
    flash(msg, "success" if ok else "danger")
    return _back(exam_id, request.form.get("n", type=int))


@bp.post("/examens/<int:exam_id>/questions/<int:qid>/criteres/<int:cid>")
def critere_update(exam_id, qid, cid):
    repo.get_exam(exam_id, me()) or abort(404)
    ok, msg = question_service.update_critere(me(), exam_id, qid, cid, request.form.get("libelle"), request.form.get("points"))
    flash(msg, "success" if ok else "danger")
    return _back(exam_id, request.form.get("n", type=int))


@bp.post("/examens/<int:exam_id>/questions/<int:qid>/criteres/<int:cid>/supprimer")
def critere_delete(exam_id, qid, cid):
    repo.get_exam(exam_id, me()) or abort(404)
    ok, msg = question_service.delete_critere(me(), exam_id, qid, cid)
    flash(msg, "success" if ok else "danger")
    return _back(exam_id, request.form.get("n", type=int))


@bp.get("/importer")
def import_copies():
    exams = [e for e in exam_service.list_exams(me()) if not e["publie"]]
    for e in exams:
        e["pret"] = question_service.completeness(e["id"], e["note_sur"])["complet"]
    return render_template("enseignant/import_copies.html", exams=exams,
                           lot=request.args.get("lot", type=int), selected=request.args.get("examen", type=int))


@bp.post("/importer")
def import_copies_post():
    exam_id = request.form.get("examen", type=int)
    ok, res = copy_service.import_copies(me(), exam_id, request.files.getlist("fichiers"))
    if not ok:
        flash(res, "danger")
        return redirect(url_for("enseignant.import_copies", examen=exam_id))
    msg = f"{res['ok']} copie(s) importée(s)."
    if res["erreurs"]:
        msg += f" {res['erreurs']} fichier(s) refusé(s) : {', '.join(res['raisons'])}."
    flash(msg, "success" if not res["erreurs"] else "warning")
    return redirect(url_for("enseignant.import_copies", examen=exam_id, lot=res["lot"]))


@bp.get("/lots/<int:lot>/statut")
def batch_status(lot):
    """Contrat JSON du suivi d'un lot (A6) : voir repository.get_batch_status."""
    st = copy_service.batch_status(lot, me()) or abort(404)
    return jsonify(lot=lot, **st)


@bp.get("/copies")
def to_validate():
    return render_template("enseignant/copies.html", **copy_service.overview(me(), request.args.get("examen", type=int)))


@bp.get("/examens/<int:exam_id>/identification")
def identify(exam_id):
    data = copy_service.students_for(exam_id, me()) or abort(404)
    return render_template("enseignant/identify.html", exam=repo.get_exam(exam_id, me()), **data)


@bp.post("/examens/<int:exam_id>/identification")
def identify_post(exam_id):
    if request.form.get("mode") == "csv":
        pairs, err = copy_service.parse_pairs_csv(request.files.get("csv"))
        mode = "CSV"
        if err:
            flash(err, "danger")
            return redirect(url_for("enseignant.identify", exam_id=exam_id))
    else:
        pairs, mode = list(zip(request.form.getlist("code"), request.form.getlist("matricule"))), "MANUEL"
        pairs = [(c, m) for c, m in pairs if c.strip() and m.strip()]
    ok, erreurs = copy_service.identify(me(), exam_id, pairs, mode)
    if ok:
        flash(f"{ok} copie(s) identifiée(s).", "success")
    for e in erreurs[:10]:
        flash(e, "warning")
    if len(erreurs) > 10:
        flash(f"… et {len(erreurs) - 10} autre(s) erreur(s).", "warning")
    return redirect(url_for("enseignant.identify", exam_id=exam_id))


@bp.get("/examens/<int:exam_id>/copies")
def exam_copies(exam_id):
    return redirect(url_for("enseignant.exam", exam_id=exam_id, onglet="copies"))


@bp.get("/copies/<code>")
def copy(code):
    c = copy_service.get_copy(code, me()) or abort(404)
    if not c["questions"]:
        flash("Cette copie n'a pas encore été lue (OCR).", "info")
        return redirect(url_for("enseignant.exam", exam_id=c["exam_id"], onglet="copies"))
    n = request.args.get("q", type=int)
    q = next((x for x in c["questions"] if x["n"] == n), c["questions"][0])
    page = request.args.get("p", type=int) or q["page"] or 1
    return render_template("enseignant/copy.html", c=c, code=code, q=q, page=min(max(page, 1), max(c["pages"], 1)))


@bp.get("/copies/<code>/pages/<int:numero>")
def copy_page(code, numero):
    """Image d'une page. Passe par le serveur (contrôle de propriétaire, masquage si examen anonyme)."""
    rel = copy_service.page_image(code, numero, me()) or abort(404)
    resp = send_from_directory(current_app.config["UPLOAD_DIR"], rel, max_age=0)
    resp.headers["Cache-Control"] = "private, no-store"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


@bp.post("/copies/<code>/reponses/<int:question_id>")
def copy_save_text(code, question_id):
    ok, msg = copy_service.save_text(me(), code, question_id, request.form.get("texte"))
    flash(msg, "success" if ok else "danger")
    return redirect(url_for("enseignant.copy", code=code, q=request.form.get("n", type=int)))


@bp.post("/copies/<code>/reponses/<int:question_id>/zone")
def copy_save_zone(code, question_id):
    """Zone de la réponse tracée à la main sur la page (millièmes de la page) ; action=effacer la supprime, recaler la resserre sur l'encre."""
    action = request.form.get("action", "enregistrer")
    zone = None
    if action != "effacer":
        try:
            zone = tuple(float(request.form[k].replace(",", ".")) for k in ("x", "y", "w", "h"))
        except (KeyError, ValueError):
            flash("Zone invalide : tracez un rectangle sur la page de la copie.", "danger")
            return redirect(url_for("enseignant.copy", code=code, q=request.form.get("n", type=int)))
    ok, msg = copy_service.save_zone(me(), code, question_id, request.form.get("page", type=int), zone, recaler=action == "recaler")
    flash(msg, "success" if ok else "danger")
    return redirect(url_for("enseignant.copy", code=code, q=request.form.get("n", type=int), p=request.form.get("page", type=int)))


@bp.post("/copies/<code>/supprimer")
def copy_delete(code):
    ok, msg, exam_id = copy_service.delete_copy(me(), code)
    flash(msg, "success" if ok else "danger")
    if exam_id is None:
        abort(404)
    return redirect(url_for("enseignant.exam", exam_id=exam_id, onglet="copies"))


def _flash(result):
    ok, msg = result
    flash(msg, "success" if ok else "danger")
    return ok


@bp.post("/examens/<int:exam_id>/correction-ia")
def ia_correct_exam(exam_id):
    repo.get_exam(exam_id, me()) or abort(404)
    _flash(ia_service.start_correction(me(), exam_id, tout=request.form.get("tout") == "1"))
    return redirect(url_for("enseignant.exam", exam_id=exam_id, onglet="copies"))


@bp.get("/examens/<int:exam_id>/correction-ia/etat")
def ia_status(exam_id):
    repo.get_exam(exam_id, me()) or abort(404)
    return jsonify(ia_service.status(exam_id))


@bp.post("/examens/<int:exam_id>/corriges-ia")
def ia_corriges(exam_id):
    repo.get_exam(exam_id, me()) or abort(404)
    _flash(ia_service.start_corriges(me(), exam_id))
    return redirect(url_for("enseignant.exam", exam_id=exam_id, onglet="questions"))


@bp.post("/examens/<int:exam_id>/questions/<int:qid>/corrige-ia")
def ia_corrige(exam_id, qid):
    q = next((x for x in repo.list_questions(exam_id) if x["id"] == qid), None) or abort(404)
    _flash(ia_service.propose_corrige(me(), exam_id, qid, remplacer=request.form.get("remplacer") == "1"))
    return redirect(url_for("enseignant.exam", exam_id=exam_id, onglet="questions", q=q["n"]))


@bp.post("/copies/<code>/correction-ia")
def ia_correct_copy(code):
    c = copy_service.get_copy(code, me()) or abort(404)
    _flash(ia_service.start_correction(me(), c["exam_id"], code=code, tout=request.form.get("tout") == "1"))
    return redirect(url_for("enseignant.copy", code=code, q=request.form.get("n", type=int)))


def _answer_action(fn, code, question_id):
    copy_service.get_copy(code, me()) or abort(404)
    _flash(fn())
    return redirect(url_for("enseignant.copy", code=code, q=request.form.get("n", type=int)))


@bp.post("/copies/<code>/reponses/<int:question_id>/ia")
def ia_grade_answer(code, question_id):
    return _answer_action(lambda: ia_service.grade_one(me(), code, question_id), code, question_id)


@bp.post("/copies/<code>/reponses/<int:question_id>/note")
def answer_save_notes(code, question_id):
    return _answer_action(lambda: ia_service.save_notes(me(), code, question_id, request.form), code, question_id)


@bp.post("/copies/<code>/reponses/<int:question_id>/valider")
def answer_validate(code, question_id):
    if any(k.startswith("pts_") for k in request.form):                 # « Enregistrer et valider » : on enregistre d'abord les points saisis
        ok, msg = ia_service.save_notes(me(), code, question_id, request.form)
        if not ok:
            flash(msg, "danger")
            return redirect(url_for("enseignant.copy", code=code, q=request.form.get("n", type=int)))
    return _answer_action(lambda: ia_service.validate(me(), code, question_id), code, question_id)


@bp.post("/copies/<code>/reponses/<int:question_id>/rouvrir")
def answer_reopen(code, question_id):
    return _answer_action(lambda: ia_service.reopen(me(), code, question_id), code, question_id)


@bp.post("/copies/<code>/terminer-recorrection")
def copy_finish_regrade(code):
    return _answer_action(lambda: ia_service.terminer_recorrection(me(), code), code, None)


@bp.post("/copies/<code>/valider-tout")
def copy_validate_all(code):
    return _answer_action(lambda: ia_service.validate_all(me(), code, forcer=request.form.get("forcer") == "1"), code, None)


@bp.post("/examens/<int:exam_id>/lecture")
def reread(exam_id):
    repo.get_exam(exam_id, me()) or abort(404)
    ok, msg, lot = lecture_service.restart(me(), exam_id)
    flash(msg, "success" if ok else "warning")
    if ok:
        return redirect(url_for("enseignant.import_copies", examen=exam_id, lot=lot))
    return redirect(url_for("enseignant.exam", exam_id=exam_id, onglet="copies"))


@bp.get("/publication")
def publication():
    """Un seul bandeau d'état : le message de la dernière action (flash) est intégré à la page au lieu d'un second bandeau."""
    msgs = get_flashed_messages(with_categories=True)
    return render_template("enseignant/publication.html", pub=publication_service.get(me(), request.args.get("examen", type=int)),
                           notice=msgs[-1] if msgs else None)


@bp.post("/publication/<int:exam_id>")
def publish(exam_id):
    ok, msg = publication_service.start_publish(me(), exam_id)
    flash(msg, "success" if ok else "danger")
    return redirect(url_for("enseignant.publication", examen=exam_id))


@bp.get("/rapports")
def reports():
    return render_template("enseignant/reports.html", r=report_service.get(me(), request.args.get("examen", type=int)))


@bp.get("/rapports.csv")
def reports_csv():
    import csv
    import io
    from flask import Response
    data = report_service.export_rows(me(), request.args.get("examen", type=int)) or abort(404)
    titre, head, rows = data
    out = io.StringIO()
    w = csv.writer(out, delimiter=";")
    w.writerow(head)
    w.writerows(rows)
    safe = "".join(ch if ch.isalnum() else "_" for ch in titre)[:40] or "examen"
    return Response("\ufeff" + out.getvalue(), mimetype="text/csv", headers={"Content-Disposition": f"attachment; filename=notes_{safe}.csv"})


@bp.get("/matieres")
def subjects():
    return render_template("enseignant/subjects.html", subjects=exam_service.my_subjects(me()))


@bp.get("/recorrections")
def recorrections():
    return render_template("enseignant/recorrections.html", **regrade_service.list_for_teacher(me()))


@bp.post("/recorrections/<int:demande_id>")
def recorrection_decide(demande_id):
    accept = request.form.get("decision") == "accepter"
    ok, msg = regrade_service.decide(me(), demande_id, accept, request.form.get("reponse", ""))
    flash(msg, "success" if ok else "danger")
    return redirect(url_for("enseignant.recorrections"))


@bp.get("/historique")
def history():
    return render_template("enseignant/history.html", exams=exam_service.history(me()))


@bp.post("/examens/<int:exam_id>/supprimer")
def exam_delete(exam_id):
    depuis = request.form.get("origine") == "historique"
    if depuis and not request.form.get("confirmer"):
        flash("Cochez la case de confirmation pour supprimer définitivement.", "danger")
        return redirect(url_for("enseignant.history"))
    ok, msg = exam_service.delete_exam(me(), exam_id, depuis_historique=depuis)
    flash(msg, "success" if ok else "danger")
    return redirect(url_for("enseignant.history" if depuis else "enseignant.exams"))
