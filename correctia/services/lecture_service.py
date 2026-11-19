"""Lecture des copies importées : pages -> OCR -> découpage par question -> réponses. Aucun SQL ici.

La lecture tourne en arrière-plan (thread) pour ne pas bloquer la requête ; la progression est dans `lot_import`.
Anonymat : pour un examen anonyme, le haut de la page 1 (nom de l'étudiant) est masqué AVANT l'OCR, et seule la
version masquée est conservée comme image montrée à l'enseignant."""
import io
import logging
import threading
import uuid
from decimal import Decimal
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from flask import current_app

import db
from models import bareme, copie, cours, examen, lecture, utilisateur
from models.base import maintenant
from services import identity, ocr_service, segmentation

log = logging.getLogger(__name__)
_lock = threading.Lock()
_active_copies, _active_lots = set(), set()


def active_lots():
    with _lock:
        return set(_active_lots)


def is_busy(copie_id):
    with _lock:
        return copie_id in _active_copies


def _root():
    return Path(current_app.config["UPLOAD_DIR"])


def _page_images(c, ex):
    """Génère (numero, image PIL, chemin relatif de l'image) pour chaque page de la copie."""
    try:
        from PIL import Image
    except ImportError:
        raise ocr_service.OcrError("Le module Pillow n'est pas installé (pip install -r requirements.txt).")
    src = _root() / c.chemin_fichier
    if c.type_fichier == "PDF":
        try:
            import fitz
        except ImportError:
            raise ocr_service.OcrError("Le module PyMuPDF n'est pas installé (pip install -r requirements.txt).")
        try:
            doc = fitz.open(src)
        except Exception:
            raise ocr_service.OcrError("PDF illisible ou corrompu.")
        with doc:
            if doc.page_count > current_app.config["COPIE_MAX_PAGES"]:
                raise ocr_service.OcrError(f"Plus de {current_app.config['COPIE_MAX_PAGES']} pages.")
            for i, page in enumerate(doc, 1):
                png = page.get_pixmap(dpi=current_app.config["OCR_DPI"]).tobytes("png")
                rel = f"pages/{ex.id}/{uuid.uuid4().hex}.png"
                dest = _root() / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(png)
                yield i, Image.open(io.BytesIO(png)), rel
    else:
        try:
            img = Image.open(src)
            img.load()
        except Exception:
            raise ocr_service.OcrError("Image illisible ou corrompue.")
        yield 1, img, c.chemin_fichier


def _masked(img, ex, numero, rel):
    """Image à lire et à montrer. Examen anonyme : bandeau blanc sur le haut de la page 1. -> (image, chemin_masqué|None)"""
    if not ex.anonyme:
        return img, None
    if numero != 1:
        return img, rel if rel.startswith("pages/") else None
    from PIL import ImageDraw, ImageOps
    out = ImageOps.exif_transpose(img).convert("RGB")
    ImageDraw.Draw(out).rectangle([0, 0, out.width, out.height * current_app.config["ANON_MASK_PCT"] // 100], fill="white")
    mrel = f"pages/{ex.id}/{uuid.uuid4().hex}_m.png"
    dest = _root() / mrel
    dest.parent.mkdir(parents=True, exist_ok=True)
    out.save(dest, "PNG")
    return out, mrel


def _exercise_structure(ex_id, questions):
    """Questions de l'examen groupées par exercice : [{"n", "titre", "intro", "questions":[Question…]}].
    Les questions sans exercice (anciennes données) forment un exercice unique."""
    exos = bareme.list_exercices(ex_id)
    by = {e.id: [] for e in exos}
    orphans = []
    for q in questions:
        (by[q.exercice_id] if q.exercice_id in by else orphans).append(q)
    out = [{"n": e.numero, "titre": e.titre, "intro": e.consigne or "", "questions": by[e.id]} for e in exos if by[e.id]]
    if orphans:
        out.append({"n": None, "titre": "", "intro": "", "questions": orphans})
    return out


def _gemini_items(structure):
    """Éléments transmis à Gemini : (id, énoncé, référence, n° d'exercice, titre, énoncé commun)."""
    solo = len(structure) == 1 and structure[0]["n"] is None
    return [(q.numero, q.enonce, q.reference or str(q.numero), None if solo or g["n"] is None else g["n"], g["titre"], g["intro"])
            for g in structure for q in g["questions"]]


def _answers_from_lines(pages, structure):
    """Chemin Tesseract : OCR ligne par ligne puis découpage par exercice et par repère de question."""
    all_lines = []
    for p in pages:
        lines = ocr_service.read_lines(p["lisible"])
        for l in lines:
            l["page"] = p["n"]
        p["lignes"] = lines
        all_lines += lines
    expected = [{"n": g["n"] or i, "questions": [{"numero": q.numero, "ref": q.reference or str(q.numero)} for q in g["questions"]]}
                for i, g in enumerate(structure, 1)]
    found = segmentation.segment(all_lines, expected)
    return found, all_lines


def _identify_ex(c, ex, header_img):
    """Reconnaît l'étudiant d'après l'en-tête (nom + prénom, ou matricule) en le comparant aux étudiants inscrits à la matière.
    Prudent : en cas de doute, la copie reste « à identifier ». Examen anonyme : le lien n'est écrit que dans
    correspondance_anonyme (l'enseignant ne voit jamais le nom). -> (reconnu: bool, message)"""
    if c.etudiant_id or copie.correspondance(c.id):
        return False, "Copie déjà identifiée."
    try:
        h = header_img.crop((0, 0, header_img.width, max(1, header_img.height * current_app.config["IDENT_HEADER_PCT"] // 100)))
        detected = ocr_service.read_identity(h)
    except ocr_service.OcrError as e:
        return False, f"Lecture de l'en-tête impossible : {e}"
    lu = f"{detected.get('nom', '')} {detected.get('prenom', '')}".strip()
    if not lu and not detected.get("matricule"):
        return False, "Aucun nom, prénom ou matricule lisible dans l'en-tête de la copie."
    used = copie.identified_student_ids(ex.id)
    inscrits = set(cours.user_ids(ex.cours_id))
    pool = [{"id": u.id, "nom": u.nom, "prenom": u.prenom, "matricule": u.matricule}
            for u in utilisateur.list_by_role("ETUDIANT") if u.id in inscrits and u.id not in used]
    sid = identity.match(detected, pool)
    if sid is None:
        vu = "" if ex.anonyme else f" (lu : « {lu or detected.get('matricule')} »)"       # l'enseignant ne voit pas les noms d'un examen anonyme
        return False, "Aucun étudiant inscrit à la matière ne correspond avec certitude" + vu + " : identifiez la copie à la main."
    try:
        with db.get_session().begin_nested():          # un refus de la base (ex. CHECK) n'annule pas la lecture
            if ex.anonyme:
                copie.add_correspondance(c.id, sid)
            else:
                c.etudiant_id = sid
            c.mode_identification = "AUTO"
            db.get_session().flush()
    except SQLAlchemyError:
        log.warning("Identification automatique impossible pour la copie %s (migration 004 appliquée ?)", c.id)
        return False, "Enregistrement de l'identification impossible."
    return True, "Étudiant reconnu : copie affectée."


def _identify(c, ex, header_img):
    return _identify_ex(c, ex, header_img)[0]


def identify_copy(copie_id):
    """Identifie une copie déjà lue, à partir de l'image ORIGINALE de sa page 1 (jamais la version masquée).
    Ne commit pas : l'appelant décide. -> (reconnu, message)"""
    c = copie.get_copie(copie_id)
    if c.etudiant_id or copie.correspondance(c.id):
        return False, "Copie déjà identifiée."
    ex = db.get_session().get(examen.Examen, c.examen_id)
    p = copie.get_page(c.id, 1)
    if p is None:
        return False, "Copie non lue : lancez d'abord la lecture OCR."
    try:
        from PIL import Image
        with Image.open(_root() / p.image_chemin) as im:
            img = im.convert("RGB")
    except (ImportError, OSError):
        return False, "Image de la première page introuvable."
    return _identify_ex(c, ex, img)


def process_copy(copie_id):
    """Lit une copie. Toute erreur est consignée sur la copie (statut ERREUR), jamais propagée.
    Renvoie (lecture_ok, identifiee_automatiquement)."""
    c = copie.get_copie(copie_id)
    ex = db.get_session().get(examen.Examen, c.examen_id)
    questions = bareme.list_questions(ex.id)
    seuil = current_app.config["OCR_THRESHOLD"]
    try:
        lecture.reset_copy(c.id)
        pages = []
        for numero, img, rel in _page_images(c, ex):
            lisible, masquee = _masked(img, ex, numero, rel)
            pages.append({"n": numero, "rel": rel, "orig": img, "lisible": lisible, "masquee": masquee})
        structure = _exercise_structure(ex.id, questions)
        found = ocr_service.read_copy([p["lisible"] for p in pages], _gemini_items(structure))
        if found is None:
            found, _ = _answers_from_lines(pages, structure)
        db_pages = {}
        for p in pages:
            textes = [f["texte"] for f in found.values() if f["page"] == p["n"]]
            confs = [f["confiance"] for f in found.values() if f["page"] == p["n"] and f["confiance"] is not None]
            db_pages[p["n"]] = copie.add_page(c.id, p["n"], p["rel"], p["masquee"], "\n".join(textes),
                                              Decimal(str(round(sum(confs) / len(confs), 2))) if confs else None)
        for q in questions:
            seg = found.get(q.numero)
            if seg is None:
                lecture.add_reponse(c.id, q.id, None, None, "", None, "A_VERIFIER")
                continue
            conf = Decimal(str(seg["confiance"])) if seg["confiance"] is not None else None
            douteux = (not seg["texte"]) or conf is None or conf < seuil
            lecture.add_reponse(c.id, q.id, db_pages[seg["page"]].id, seg["zone"], seg["texte"], conf, "A_VERIFIER" if douteux else "LU")
        c.statut = "OCR_TERMINE"
        c.message_erreur = None if found else ("Aucune réponse repérée : complétez les réponses à la main "
                                               "depuis la page de la copie.")
        identified = _identify(c, ex, pages[0]["orig"]) if pages else False
        db.commit()
        return True, identified
    except Exception as e:  # noqa: BLE001 — on consigne et on continue avec les autres copies
        db.rollback()
        c = copie.get_copie(copie_id)
        c.statut = "ERREUR"
        c.message_erreur = str(e) if isinstance(e, ocr_service.OcrError) else "Lecture impossible (voir les journaux du serveur)."
        if not isinstance(e, ocr_service.OcrError):
            log.exception("Lecture de la copie %s", copie_id)
        db.commit()
        return False, False


def _run(app, lot_id, copie_ids):
    with app.app_context():
        try:
            auto = 0
            for cid in copie_ids:
                if copie.get_copie(cid) is None:          # supprimée pendant que le lot était en file
                    lot = copie.get_lot(lot_id)
                    lot.nb_traitees += 1
                    db.commit()
                    continue
                with _lock:
                    if cid in _active_copies:
                        continue
                    _active_copies.add(cid)
                try:
                    ok, ident = process_copy(cid)
                    auto += 1 if ident else 0
                finally:
                    with _lock:
                        _active_copies.discard(cid)
                lot = copie.get_lot(lot_id)
                lot.nb_traitees += 1
                if not ok:
                    lot.nb_erreurs += 1
                db.commit()
            lot = copie.get_lot(lot_id)
            ratio_ok = lot.nb_traitees - lot.nb_erreurs
            lot.statut = "TERMINE" if lot.nb_erreurs == 0 else ("PARTIEL" if ratio_ok > 0 else "ECHEC")
            lot.etape, lot.date_fin = "Lecture terminée", maintenant()
            db.commit()
            if auto:
                from services import journal_service
                journal_service.log(lot.importe_par_id, "COPIES_IDENTIFIEES_AUTO", "lot_import", lot_id, apres=f"{auto} copie(s)")
        finally:
            with _lock:
                _active_lots.discard(lot_id)


def start(lot_id, copie_ids):
    """Lance la lecture du lot (thread, ou direct si OCR_ASYNC=0)."""
    app = current_app._get_current_object()
    with _lock:
        _active_lots.add(lot_id)
    if app.config["OCR_ASYNC"]:
        threading.Thread(target=_run, args=(app, lot_id, copie_ids), daemon=True, name=f"lecture-lot-{lot_id}").start()
    else:
        _run(app, lot_id, copie_ids)


def restart(teacher_id, exam_id):
    """Relit les copies importées ou en erreur de l'examen. -> (ok, message, lot_id)"""
    ex = examen.get_owned(exam_id, teacher_id)
    if ex is None:
        return False, "Examen introuvable.", None
    if not current_app.config["OCR_ENABLED"]:
        return False, "La lecture OCR est désactivée sur ce serveur.", None
    ids = copie.pending_ids(exam_id)
    if not ids:
        return False, "Aucune copie à relire.", None
    lot = copie.create_lot(ex.id, teacher_id)
    copie.update_lot(lot, nb_copies=len(ids), etape="Lecture OCR")
    db.commit()
    start(lot.id, ids)
    return True, f"Lecture de {len(ids)} copie(s) lancée.", lot.id
