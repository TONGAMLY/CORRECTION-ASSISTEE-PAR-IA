"""Import des copies scannées, identification des étudiants, lecture des copies. Aucun SQL ici.

Anonymat : le nom d'origine du fichier n'est jamais renvoyé aux pages, et pour un examen anonyme
le nom de l'étudiant n'est jamais lu (la table `correspondance_anonyme` n'est utilisée qu'à l'écriture
et à la publication)."""
import csv
import io
import secrets
import uuid
from pathlib import Path

from flask import current_app
from sqlalchemy.exc import SQLAlchemyError

import db
from models import copie, correction, examen, utilisateur
from services import constants, ia_llm, ia_service, journal_service, lecture_service, question_service

SIGNATURES = {"PDF": (b"%PDF-",), "PNG": (b"\x89PNG\r\n\x1a\n",), "JPG": (b"\xff\xd8\xff",)}
EXT_TYPE = {"pdf": "PDF", "png": "PNG", "jpg": "JPG", "jpeg": "JPG"}
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def fmt(x, digits=1):
    """14.5 -> « 14,5 » ; 12.0 -> « 12 »"""
    if x is None:
        return "—"
    s = f"{x:.{digits}f}".rstrip("0").rstrip(".")
    return (s or "0").replace(".", ",")


def _new_code():
    while True:
        code = "A-" + "".join(secrets.choice(ALPHABET) for _ in range(6))
        if not copie.code_exists(code):
            return code


def _type_of(f):
    """Type de fichier déduit de l'extension ET de l'en-tête (jamais du seul nom). Renvoie (type, erreur)."""
    name = (f.filename or "").lower()
    ext = name.rsplit(".", 1)[-1] if "." in name else ""
    kind = EXT_TYPE.get(ext)
    if kind is None or ext not in {e.lower() for e in current_app.config["ALLOWED_EXT"]} | {"jpeg"}:
        return None, "format non accepté (PDF, PNG ou JPG)"
    head = f.stream.read(8)
    f.stream.seek(0, 2)
    size = f.stream.tell()
    f.stream.seek(0)
    if not any(head.startswith(sig) for sig in SIGNATURES[kind]):
        return None, "contenu invalide"
    if size == 0:
        return None, "fichier vide"
    if size > current_app.config["MAX_FILE_MB"] * 1024 * 1024:
        return None, f"dépasse {current_app.config['MAX_FILE_MB']} Mo"
    return kind, None


def import_copies(teacher_id, exam_id, files):
    """Enregistre les fichiers d'un lot. Renvoie (True, {lot, ok, erreurs}) ou (False, message)."""
    ex = examen.get_owned(exam_id, teacher_id)
    if ex is None:
        return False, "Examen introuvable."
    if ex.statut == "PUBLIE":
        return False, "Les résultats de cet examen sont publiés : l'import est fermé."
    etat = question_service.completeness(ex.id, ex.note_sur)
    if not etat["complet"]:
        return False, "L'examen n'est pas complet (questions, barème, corrigés) : " + etat["problemes"][0]
    files = [f for f in files if f and f.filename]
    if not files:
        return False, "Sélectionnez au moins une copie."
    if len(files) > current_app.config["MAX_BATCH"]:
        return False, f"{current_app.config['MAX_BATCH']} fichiers maximum par lot."
    root = Path(current_app.config["UPLOAD_DIR"])
    written, erreurs = [], []
    try:
        lot = copie.create_lot(ex.id, teacher_id)
        for f in files:
            kind, err = _type_of(f)
            if err:
                erreurs.append(err)
                continue
            rel = f"copies/{ex.id}/{uuid.uuid4().hex}.{kind.lower()}"  # jamais le nom d'origine
            dest = root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            f.save(dest)
            written.append(dest)
            copie.create_copie(examen_id=ex.id, lot_id=lot.id, identifiant_anonyme=_new_code(), chemin_fichier=rel,
                               nom_fichier_origine=(f.filename or "")[:500], type_fichier=kind, statut="IMPORTE")
        ok = len(written)
        ocr = current_app.config["OCR_ENABLED"] and ok > 0
        copie.update_lot(lot, nb_copies=ok, nb_traitees=0 if ocr else ok, nb_erreurs=len(erreurs),
                         statut="EN_COURS" if ocr else ("TERMINE" if ok and not erreurs else ("PARTIEL" if ok else "ECHEC")),
                         etape="Lecture OCR" if ocr else "Import terminé", resume="; ".join(sorted(set(erreurs))) or None,
                         date_fin=None if ocr else copie.maintenant())
        if ok and ex.statut == "BROUILLON":
            ex.statut = "EN_CORRECTION"
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        for p in written:
            p.unlink(missing_ok=True)
        return False, "Import impossible, aucun fichier n'a été enregistré."
    journal_service.log(teacher_id, "COPIES_IMPORTEES", "examen", ex.id, apres=f"{ok} copie(s), {len(erreurs)} refusée(s)")
    if ocr:
        lecture_service.start(lot.id, [c.id for c in copie.list_by_exam(ex.id) if c.lot_id == lot.id])
    return True, {"lot": lot.id, "ok": ok, "erreurs": len(erreurs), "raisons": sorted(set(erreurs))}


def batch_status(lot_id, teacher_id):
    """Contrat JSON du suivi de lot ; None si le lot n'est pas à cet enseignant."""
    lot = copie.get_lot(lot_id)
    if lot is None or examen.get_owned(lot.examen_id, teacher_id) is None:
        return None
    if lot.statut == "EN_COURS" and lot.id not in lecture_service.active_lots():
        lot.statut, lot.etape, lot.date_fin = "PARTIEL", "Interrompu", copie.maintenant()   # serveur relancé en cours de lecture
        lot.resume = "Lecture interrompue : relancez la lecture des copies restantes."
        db.commit()
    total = lot.nb_copies or 0
    fin = lot.statut != "EN_COURS"
    pct = 100 if fin else (int(lot.nb_traitees * 100 / total) if total else 0)
    lecture_state = "done" if fin else "running"
    return {"percent": pct, "done": lot.nb_traitees, "total": total, "statut": lot.statut, "erreurs": lot.nb_erreurs,
            "refuses": lot.resume if lot.statut != "EN_COURS" else None,
            "steps": [["Fichiers reçus et contrôlés", "done"],
                      [f"Lecture OCR et découpage par question ({lot.nb_traitees}/{total})", lecture_state],
                      ["Correction par l'IA (bientôt disponible)", "waiting"]]}


# ───────────────────────── Lecture ─────────────────────────

def _scaled(value, bareme, note_sur):
    if value is None:
        return None
    return value / bareme * note_sur if bareme else value


def _ident(c, exam_anonyme, names):
    if exam_anonyme:
        return "Masqué"
    return names.get(c.etudiant_id, "—") if c.etudiant_id else "—"


def copies_of_exam(exam_id, teacher_id):
    """Lignes du tableau des copies (contrat de `_copies_table.html`)."""
    ex = examen.get_owned(exam_id, teacher_id)
    if ex is None:
        return []
    stats = correction.copy_stats(exam_id)
    bareme = correction.bareme_total(exam_id)
    note_sur = float(ex.note_sur)
    names = {} if ex.anonyme else {u.id: f"{u.nom} {u.prenom}" for u in utilisateur.list_by_role("ETUDIANT")}
    out = []
    for c in copie.list_by_exam(exam_id):
        s = stats.get(c.id, {})
        ia, fin = _scaled(s.get("ia"), bareme, note_sur), _scaled(s.get("fin"), bareme, note_sur)
        identifie = bool(c.etudiant_id) or (ex.anonyme and copie.correspondance(c.id) is not None)
        out.append({"code": c.identifiant_anonyme, "statut": c.statut, "identifie": identifie,
                    "etudiant": _ident(c, ex.anonyme, names),
                    "reponses": (f"{s['n']}" + (f" · {s['verif']} à vérifier" if s.get("verif") else "")) if s.get("n") else "—",
                    "erreur": c.message_erreur if c.statut == "ERREUR" else None,
                    "a_reponses": bool(s.get("n")),
                    "ia": f"{fmt(ia)} / {fmt(note_sur)}" if ia is not None else "—",
                    "final": f"{fmt(fin)} / {fmt(note_sur)}" if fin is not None and c.statut in ("VALIDE", "PUBLIE") else "—"})
    return out


def overview(teacher_id, exam_id=None):
    """Page « Copies à valider ». Sans `exam_id` : toutes les copies, regroupées par examen ; sinon un seul examen."""
    from services import exam_service
    exams = [e for e in exam_service.list_exams(teacher_id) if e["copies"]]
    exam = next((e for e in exams if e["id"] == exam_id), None)
    chosen = [exam] if exam else exams
    rows = []
    for e in chosen:
        for r in copies_of_exam(e["id"], teacher_id):
            r["examen"], r["exam_id"] = e["titre"], e["id"]
            rows.append(r)
    corr = sum(1 for r in rows if r["statut"] in ("CORRIGE", "VALIDE", "PUBLIE"))
    return {"exam": exam, "exams": exams, "copies": rows, "total": len(rows), "corrigees": corr, "multi": exam is None,
            "a_identifier": sum(1 for r in rows if not r["identifie"]),
            "en_attente": sum(1 for r in rows if r["statut"] == "CORRIGE"),
            "ia_en_cours": bool(exam) and (ia_service.status(exam["id"])["correction"] or {}).get("etat") == "running"}


# ───────────────────────── Identification ─────────────────────────

def students_for(exam_id, teacher_id):
    """Copies à identifier + étudiants (actifs) pas encore associés à une copie de cet examen."""
    ex = examen.get_owned(exam_id, teacher_id)
    if ex is None:
        return None
    used = copie.identified_student_ids(exam_id)
    pool = [u for u in utilisateur.list_by_role("ETUDIANT") if u.id not in used]
    return {"copies": [r for r in copies_of_exam(exam_id, teacher_id)],
            "etudiants": [{"id": u.id, "matricule": u.matricule, "nom": f"{u.nom} {u.prenom}"} for u in pool],
            "anonyme": bool(ex.anonyme)}


def _attach(ex, c, student):
    """Associe l'étudiant à la copie (examen anonyme : table de correspondance seulement)."""
    if ex.anonyme:
        copie.add_correspondance(c.id, student.id)
        c.mode_identification = c.mode_identification or "MANUEL"
    else:
        c.etudiant_id = student.id
    db.get_session().flush()


def _try_identify(ex, code, matricule, used, mode):
    c = copie.by_code(code, ex.enseignant_id)
    if c is None or c.examen_id != ex.id:
        return f"copie « {code} » inconnue"
    if c.etudiant_id or copie.correspondance(c.id):
        return f"copie « {code} » déjà identifiée"
    s = utilisateur.get_by_matricule(matricule)
    if s is None or s.role != "ETUDIANT" or not s.actif:
        return f"matricule « {matricule} » inconnu"
    if s.id in used:
        return f"« {matricule} » a déjà une copie pour cet examen"
    _attach(ex, c, s)
    c.mode_identification = mode
    used.add(s.id)
    return None


def identify(teacher_id, exam_id, pairs, mode):
    """pairs : [(code, matricule)]. Renvoie (nb_ok, [erreurs]). Chaque paire est indépendante."""
    ex = examen.get_owned(exam_id, teacher_id)
    if ex is None:
        return 0, ["Examen introuvable."]
    if ex.statut == "PUBLIE":
        return 0, ["Résultats publiés : l'identification est fermée."]
    used = copie.identified_student_ids(exam_id)
    ok, erreurs = 0, []
    for code, matricule in pairs:
        try:
            err = _try_identify(ex, code.strip(), matricule.strip(), used, mode)
            if err:
                erreurs.append(err[0].upper() + err[1:])
            else:
                ok += 1
                db.get_session().flush()
        except SQLAlchemyError:
            db.rollback()
            erreurs.append(f"Copie « {code} » : enregistrement impossible")
            used = copie.identified_student_ids(exam_id)
    db.commit()
    if ok:
        journal_service.log(teacher_id, "COPIES_IDENTIFIEES", "examen", exam_id, apres=f"{ok} copie(s) ({mode})")
    return ok, erreurs


def parse_pairs_csv(fichier):
    """CSV « code;matricule » (en-tête facultatif, séparateur ; ou ,). Renvoie (paires, erreur)."""
    if fichier is None or not fichier.filename:
        return [], "Choisissez un fichier CSV."
    raw = fichier.stream.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        return [], "Fichier trop volumineux."
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return [], "Le CSV doit être encodé en UTF-8."
    delim = ";" if text.count(";") >= text.count(",") else ","
    pairs = []
    for row in csv.reader(io.StringIO(text), delimiter=delim):
        if len(row) >= 2 and row[0].strip() and row[1].strip() and row[0].strip().lower() not in ("code", "copie"):
            pairs.append((row[0], row[1]))
    return (pairs, None) if pairs else ([], "Aucune ligne « code;matricule » trouvée.")


# ───────────────────────── Page d'une copie ─────────────────────────

def _student_name(student_id):
    u = utilisateur.get_by_id(student_id)
    return f"{u.nom} {u.prenom}" if u else None


def get_copy(code, teacher_id):
    """Données de la page « Copie » : pages, réponses lues par question, voisines. None si inconnue/non autorisée."""
    from models import lecture
    c = copie.by_code(code, teacher_id)
    if c is None:
        return None
    ex = examen.get_owned(c.examen_id, teacher_id)
    pages = copie.pages_of(c.id)
    rows = lecture.reponses_with_questions(c.id)
    seuil = current_app.config["OCR_THRESHOLD"]
    from models import bareme
    exos = {e.id: e for e in bareme.list_exercices(ex.id)}
    qs = []
    for r, q in rows:
        conf = float(r.confiance_ocr) if r.confiance_ocr is not None else None
        e = exos.get(q.exercice_id)
        ref = q.reference or str(q.numero)
        qs.append({"id": q.id, "n": q.numero, "ref": ref, "ex_id": e.id if e else None, "ex_n": e.numero if e else None,
                   "ex_titre": e.titre if e else "", "ex_consigne": (e.consigne or "") if e else "",
                   "label": question_service.label(e.numero if e else None, ref), "type": question_service.TYPES.get(q.type, q.type), "enonce": q.enonce,
                   "pts": float(sum(x.points for x in bareme_criteres(ex.id).get(q.id, []))),
                   "ocr": r.texte_corrige if r.texte_corrige is not None else r.texte_ocr_original,
                   "original": r.texte_ocr_original, "corrige": r.statut_ocr == "CORRIGE", "conf": conf,
                   "statut": r.statut_ocr, "fiable": conf is not None and conf >= seuil and r.statut_ocr != "A_VERIFIER",
                   "page": next((p.numero for p in pages if p.id == r.page_id), None),
                   "zone": (r.zone_x, r.zone_y, r.zone_largeur, r.zone_hauteur) if r.zone_x is not None else None,
                   "corr_statut": r.statut_correction, "note": ia_service.note_view(r, q)})
    codes = copie.codes_of_exam(ex.id)
    i = codes.index(code)
    groups = []                                              # questions groupées par exercice, dans l'ordre du sujet
    for q in qs:
        if not groups or groups[-1]["id"] != q["ex_id"]:
            groups.append({"id": q["ex_id"], "n": q["ex_n"], "titre": q["ex_titre"], "questions": []})
        groups[-1]["questions"].append(q)
    for g in groups:
        g["a_verifier"] = sum(1 for q in g["questions"] if q["statut"] == "A_VERIFIER")
    notees = [q["note"] for q in qs if q["note"]]
    totaux = {"ia": sum(n["total_ia"] for n in notees), "final": sum(n["total"] for n in notees), "max": sum(q["pts"] for q in qs),
              "notees": len(notees), "validees": sum(1 for q in qs if q["corr_statut"] == "VALIDEE"), "a_revoir": sum(1 for q in qs if q["corr_statut"] == "A_REVOIR")}
    return {"anonyme": bool(ex.anonyme), "pages": len(pages), "totaux": totaux, "ia_dispo": ia_llm.disponible(),
            "verrou": constants.copie_verrouillee(c.statut, ex.statut),
            "identifiee": bool(c.etudiant_id) or copie.correspondance(c.id) is not None,
            "etudiant": None if ex.anonyme or not c.etudiant_id else _student_name(c.etudiant_id),
            "mode_ident": c.mode_identification,
            "ia_en_cours": (ia_service.status(ex.id)["correction"] or {}).get("etat") == "running", "exam_id": ex.id, "exam_titre": ex.titre, "questions": qs,
            "groupes": groups,
            "statut": c.statut, "message": c.message_erreur, "seuil": seuil,
            "prev": codes[i - 1] if i > 0 else None, "next": codes[i + 1] if i + 1 < len(codes) else None,
            "a_verifier": sum(1 for q in qs if q["statut"] == "A_VERIFIER")}


def bareme_criteres(exam_id):
    from models import bareme as _b
    return _b.criteres_by_question(exam_id)


def page_image(code, numero, teacher_id):
    """Chemin relatif de l'image à servir. Examen anonyme : UNIQUEMENT la version masquée (jamais l'original)."""
    c = copie.by_code(code, teacher_id)
    if c is None:
        return None
    ex = examen.get_owned(c.examen_id, teacher_id)
    p = copie.get_page(c.id, numero)
    if p is None:
        return None
    return p.image_masquee_chemin if ex.anonyme else p.image_chemin


def save_text(teacher_id, code, question_id, texte):
    """Corrige le texte lu (le texte original reste intact, R9). -> (ok, message)"""
    from models import lecture
    c = copie.by_code(code, teacher_id)
    if c is None:
        return False, "Copie introuvable."
    ex = examen.get_owned(c.examen_id, teacher_id)
    if constants.copie_verrouillee(c.statut, ex.statut):
        return False, "Résultats publiés : la copie n'est plus modifiable."
    r = lecture.get_reponse(c.id, question_id)
    if r is None:
        return False, "Réponse introuvable."
    texte = (texte or "").strip()
    if len(texte) > 20000:
        return False, "Texte trop long."
    actuel = (r.texte_corrige if r.texte_corrige is not None else r.texte_ocr_original).strip()
    if texte == actuel and r.statut_ocr != "A_VERIFIER":
        return True, "Aucun changement."
    if texte == r.texte_ocr_original.strip() and r.texte_corrige is None:
        r.statut_ocr = "LU"                      # lecture confirmée telle quelle
    else:
        r.texte_corrige, r.statut_ocr = texte, "CORRIGE"
    if texte != actuel and r.statut_correction in ("PROPOSEE", "AUTO"):
        r.statut_correction = "A_REVOIR"         # la note proposée portait sur l'ancien texte
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        return False, "Enregistrement impossible."
    journal_service.log(teacher_id, "TEXTE_OCR_CORRIGE", "reponse_etudiant", r.id, apres=code)
    return True, "Texte enregistré."


def _reponse_modifiable(teacher_id, code, question_id):
    """-> (copie, réponse, message d'erreur). Refuse si la copie est inconnue ou les résultats publiés."""
    from models import lecture
    c = copie.by_code(code, teacher_id)
    if c is None:
        return None, None, "Copie introuvable."
    if constants.copie_verrouillee(c.statut, examen.get_owned(c.examen_id, teacher_id).statut):
        return None, None, "Résultats publiés : la copie n'est plus modifiable."
    r = lecture.get_reponse(c.id, question_id)
    return c, r, ("" if r else "Réponse introuvable.")


def save_zone(teacher_id, code, question_id, page, zone, recaler=False):
    """Enregistre la zone de la réponse (dessinée à la main par l'enseignant) : page + (x, y, largeur, hauteur) en millièmes.
    zone=None efface la zone. `recaler` : resserre la zone sur l'écriture visible. -> (ok, message)"""
    from services import zone_fix
    c, r, err = _reponse_modifiable(teacher_id, code, question_id)
    if err:
        return False, err
    if zone is None:
        r.page_id = r.zone_x = r.zone_y = r.zone_largeur = r.zone_hauteur = None
        msg = "Zone effacée."
    else:
        p = copie.get_page(c.id, page) if page else None
        z = zone_fix.borner(zone)
        if p is None or z is None or z[2] < 10 or z[3] < 5:
            return False, "Zone invalide : tracez un rectangle sur la page de la copie."
        if recaler:
            try:
                from PIL import Image
                with Image.open(lecture_service._root() / p.image_chemin) as im:
                    z = zone_fix.refine_zone(im.convert("RGB"), z)
            except (ImportError, OSError):
                pass                                          # image absente : on garde le tracé tel quel
        r.page_id, (r.zone_x, r.zone_y, r.zone_largeur, r.zone_hauteur) = p.id, z
        msg = "Zone enregistrée."
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        return False, "Enregistrement impossible."
    journal_service.log(teacher_id, "ZONE_REPONSE_MODIFIEE", "reponse_etudiant", r.id, apres=code)
    return True, msg


def delete_copy(teacher_id, code):
    """Supprime une copie (base + fichiers). -> (ok, message, exam_id)"""
    c = copie.by_code(code, teacher_id)
    if c is None:
        return False, "Copie introuvable.", None
    exam_id, cid = c.examen_id, c.id
    ex = examen.get_owned(exam_id, teacher_id)
    if ex.statut == "PUBLIE":
        return False, "Résultats publiés : la copie ne peut plus être supprimée.", exam_id
    if lecture_service.is_busy(cid):
        return False, "Cette copie est en cours de lecture : réessayez dans un instant.", exam_id
    fichiers = copie.files_of_copie(cid)
    try:
        correction.delete_copie_data(cid)
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        return False, "Suppression impossible : la copie est liée à d'autres données.", exam_id
    root = Path(current_app.config["UPLOAD_DIR"])
    for rel in fichiers:                          # après le commit : un échec disque ne doit pas annuler la base
        try:
            (root / rel).unlink(missing_ok=True)
        except OSError:
            pass
    journal_service.log(teacher_id, "COPIE_SUPPRIMEE", "copie", cid, avant=f"{code} (examen {exam_id})")
    return True, f"Copie {code} supprimée.", exam_id
