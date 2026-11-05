"""Import de l'épreuve PDF : dépôt, lecture (texte/OCR), détection des questions, création des questions. Aucun SQL ici."""
import json
from pathlib import Path

from flask import current_app
from sqlalchemy.exc import SQLAlchemyError

import db
from models import bareme, examen
from services import exam_service, journal_service, ocr_service, question_service, subject_parser


def _path(rel):
    return Path(current_app.config["UPLOAD_DIR"]) / rel


def _cache(rel):
    return _path(rel + ".analyse.json")


def cache_file(rel):
    """Chemin relatif du fichier d'analyse (pour le supprimer avec l'examen)."""
    return rel + ".analyse.json"


def deposit(teacher_id, exam_id, fichier):
    """Remplace l'épreuve de l'examen. -> (ok, message)"""
    ex = examen.get_owned(exam_id, teacher_id)
    if ex is None:
        return False, "Examen introuvable."
    if ex.statut == "PUBLIE":
        return False, "Les résultats sont publiés : l'épreuve n'est plus modifiable."
    if fichier is None or not fichier.filename:
        return False, "Choisissez le PDF de l'épreuve."
    rel, err = exam_service._save_pdf(fichier)
    if err:
        return False, err
    ancien = ex.chemin_epreuve
    ex.chemin_epreuve = rel
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        _path(rel).unlink(missing_ok=True)
        return False, "Enregistrement impossible."
    if ancien:
        _path(ancien).unlink(missing_ok=True)
        _cache(ancien).unlink(missing_ok=True)
    journal_service.log(teacher_id, "EPREUVE_DEPOSEE", "examen", exam_id)
    return True, "Épreuve enregistrée."


def analysis(teacher_id, exam_id, refresh=False):
    """Résultat de l'analyse de l'épreuve (mis en cache à côté du PDF), ou None s'il n'y a pas d'épreuve.
    {fichier, infos, source, erreur, exercices:[{n, titre, intro, points, questions:[{n, ref, enonce, type, pts, lecture}]}],
     questions: liste à plat de toutes les questions}"""
    ex = examen.get_owned(exam_id, teacher_id)
    if ex is None or not ex.chemin_epreuve:
        return None
    cache = _cache(ex.chemin_epreuve)
    if cache.exists() and not refresh:
        try:
            cached = json.loads(cache.read_text(encoding="utf-8"))
            if "exercices" in cached:                        # ancien format (liste plate de questions) : on relit le PDF
                return cached
        except (OSError, ValueError):
            pass
    pdf = _path(ex.chemin_epreuve)
    res = {"fichier": "Épreuve (PDF)", "infos": "", "source": "", "erreur": None, "exercices": [], "questions": []}
    if not pdf.exists():
        res["erreur"] = "Le fichier de l'épreuve est introuvable sur le serveur : déposez-le à nouveau."
        return res
    taille = pdf.stat().st_size / (1024 * 1024)
    try:
        pages = ocr_service.read_pdf(pdf)
    except ocr_service.OcrError as e:
        res["erreur"] = str(e)
        res["infos"] = f"{taille:.1f} Mo".replace(".", ",")
        return res  # pas de cache : l'échec peut venir d'une installation à terminer
    res["infos"] = f"{len(pages)} page(s) · {taille:.1f} Mo".replace(".", ",")
    res["source"] = "OCR" if any(p["source"] == "OCR" for p in pages) else "TEXTE"
    res["exercices"] = subject_parser.parse(pages, current_app.config["OCR_THRESHOLD"])
    res["questions"] = [q for e in res["exercices"] for q in e["questions"]]
    try:
        cache.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return res


def _pts(raw):
    """Points saisis : (valeur|None, ok)."""
    raw = (raw or "").strip()
    if raw in ("", "0"):
        return None, True
    v = question_service.parse_points(raw)
    return v, v is not None


def import_questions(teacher_id, exam_id, form):
    """Crée exercices et questions relus par l'enseignant. mode = remplacer | ajouter. -> (ok, message)

    Champs du formulaire : garder (numéros globaux cochés), debut_<n> (la question n ouvre un nouvel exercice),
    ex_titre_<n> / ex_intro_<n> / ex_pts_<n> (réglages de l'exercice qui commence à la question n),
    enonce_<n>, ref_<n>, type_<n>, pts_<n>."""
    ex = examen.get_owned(exam_id, teacher_id)
    if ex is None:
        return False, "Examen introuvable."
    if ex.statut == "PUBLIE":
        return False, "Les résultats sont publiés : les questions ne sont plus modifiables."
    res = analysis(teacher_id, exam_id)
    if not res or not res["questions"]:
        return False, "Aucune question détectée à importer."
    mode = form.get("mode", "remplacer")
    if mode == "remplacer" and bareme.has_responses(exam_id):
        return False, "Des copies ont déjà été lues : choisissez « Ajouter à la suite »."
    kept = set(form.getlist("garder")) if hasattr(form, "getlist") and "garder_present" in form else None
    groups, current, pending = [], None, None          # pending : réglages d'un début d'exercice dont la 1re question est décochée
    for q in res["questions"]:
        n = q["n"]
        meta = {"titre": (form.get(f"ex_titre_{n}") or "").strip(), "intro": (form.get(f"ex_intro_{n}") or "").strip(),
                "pts": form.get(f"ex_pts_{n}"), "present": f"ex_titre_{n}" in form}
        debut = f"debut_{n}" in form                      # case cochée : cette question ouvre un nouvel exercice
        if kept is not None and str(n) not in kept:
            if debut and meta["present"]:
                pending = meta
            continue
        enonce = (form.get(f"enonce_{n}") or "").strip()
        label = f"Question {q.get('ref') or n}"
        if not enonce or len(enonce) > question_service.MAX_ENONCE:
            return False, f"{label} : énoncé obligatoire ({question_service.MAX_ENONCE} caractères maximum)."
        pts, ok = _pts(form.get(f"pts_{n}"))
        if not ok:
            return False, f"{label} : points invalides."
        if current is None or debut or pending is not None:
            m = pending or meta
            current = {"titre": m["titre"], "intro": m["intro"], "pts": m["pts"], "questions": []}
            groups.append(current)
            pending = None
        ref = (form.get(f"ref_{n}") or q.get("ref") or "").strip()[:20]
        current["questions"].append((ref, enonce, question_service.TYPE_CODES.get(form.get(f"type_{n}", q["type"]), q["type"]),
                                     pts, q["lecture"] != "Fiable"))
    if not groups:
        return False, "Aucune question sélectionnée."
    try:
        if mode == "remplacer":
            bareme.delete_all(exam_id)
        total = 0
        for g in groups:
            e_pts, ok = _pts(g["pts"])
            if not ok:
                raise ValueError(f"Points de l'exercice « {g['titre'] or 'sans titre'} » invalides.")
            num = len(bareme.list_exercices(exam_id)) + 1
            e = bareme.add_exercice(exam_id, (g["titre"] or f"Exercice {num}")[:255], g["intro"][:question_service.MAX_ENONCE] or None, e_pts)
            for ref, enonce, type_q, pts, douteux in g["questions"]:
                q = bareme.add_question(exam_id, bareme.next_numero(exam_id), enonce, type_q, origine="IMPORT_PDF",
                                        a_verifier=douteux, exercice_id=e.id, reference=ref or None)
                if pts:
                    bareme.add_critere(q.id, "Réponse complète", pts)  # critère unique, à détailler à la main
                total += 1
        db.commit()
    except ValueError as e:
        db.rollback()
        return False, str(e)
    except SQLAlchemyError:
        db.rollback()
        return False, "Import impossible, rien n'a été modifié (migration 005 appliquée ?)."
    journal_service.log(teacher_id, "QUESTIONS_IMPORTEES", "examen", exam_id, apres=f"{len(groups)} exercice(s), {total} question(s) ({mode})")
    return True, f"{len(groups)} exercice(s) et {total} question(s) importés. Détaillez le barème si besoin."
