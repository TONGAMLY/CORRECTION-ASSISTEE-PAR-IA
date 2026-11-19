"""Lecture d'un PDF : texte natif si présent, sinon OCR (Tesseract). Les bibliothèques sont importées à l'usage
pour que l'application démarre même si elles manquent ; l'erreur est alors expliquée à l'enseignant."""
from flask import current_app

MIN_CHARS = 40  # en dessous, la page est considérée comme un scan (pas de texte exploitable)


class OcrError(Exception):
    pass


def _tesseract_data(img):
    """Données Tesseract (mots + boîtes + confiance) d'une image PIL."""
    try:
        import pytesseract
    except ImportError:
        raise OcrError("Le module pytesseract n'est pas installé (pip install -r requirements.txt).")
    cfg = current_app.config
    if cfg.get("TESSERACT_CMD"):
        pytesseract.pytesseract.tesseract_cmd = cfg["TESSERACT_CMD"]
    langs = [cfg["OCR_LANG"], "eng"]
    for lang in langs:
        try:
            return pytesseract.image_to_data(img, lang=lang, output_type=pytesseract.Output.DICT)
        except pytesseract.TesseractNotFoundError:
            raise OcrError("Tesseract n'est pas installé ou introuvable. Installez-le puis renseignez TESSERACT_CMD dans .env.")
        except pytesseract.TesseractError:
            if lang == langs[-1]:
                raise OcrError("Tesseract a échoué (langue « fra » absente ?).")


def _lines_from(data, width, height):
    """Regroupe les mots en lignes : [{"texte", "conf", "n", "x", "y", "w", "h"}] (boîtes en millièmes de la page)."""
    groups = {}
    for i, word in enumerate(data["text"]):
        if not word.strip():
            continue
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        try:
            c = float(data["conf"][i])
        except ValueError:
            c = -1
        groups.setdefault(key, []).append((word, c, data["left"][i], data["top"][i], data["width"][i], data["height"][i]))
    lines = []
    for _, ws in sorted(groups.items()):
        confs = [w[1] for w in ws if w[1] >= 0]
        x0, y0 = min(w[2] for w in ws), min(w[3] for w in ws)
        x1, y1 = max(w[2] + w[4] for w in ws), max(w[3] + w[5] for w in ws)
        lines.append({"texte": " ".join(w[0] for w in ws), "conf": sum(confs) / len(confs) if confs else 0.0, "n": len(ws),
                      "x": x0 * 1000 // width, "y": y0 * 1000 // height,
                      "w": max(1, (x1 - x0) * 1000 // width), "h": max(1, (y1 - y0) * 1000 // height)})
    return lines


def _ocr_image(pix_bytes):
    """(texte, confiance moyenne) d'une image PNG (page de PDF scannée)."""
    try:
        from PIL import Image
        import io
    except ImportError:
        raise OcrError("Le module Pillow n'est pas installé (pip install -r requirements.txt).")
    img = Image.open(io.BytesIO(pix_bytes))
    lines = _lines_from(_tesseract_data(img), img.width, img.height)
    total = sum(l["n"] for l in lines)
    return "\n".join(l["texte"] for l in lines), (sum(l["conf"] * l["n"] for l in lines) / total if total else None)


def prepare(img):
    """Image de copie -> niveaux de gris contrastés, assez grande pour Tesseract."""
    from PIL import ImageOps
    img = ImageOps.exif_transpose(img).convert("L")
    img = ImageOps.autocontrast(img)
    if img.width < 1600:
        k = 1600 / img.width
        img = img.resize((1600, int(img.height * k)))
    return img


def engine():
    """Moteur de lecture des copies manuscrites : groq | gemini | tesseract. « auto » : Groq si GROQ_API_KEY, sinon Gemini si
    GEMINI_API_KEY, sinon Tesseract."""
    cfg = current_app.config
    e = cfg["OCR_ENGINE"]
    if e != "auto":
        return e
    return "groq" if cfg.get("GROQ_API_KEY") else ("gemini" if cfg.get("GEMINI_API_KEY") else "tesseract")


def _cloud():
    """Module du moteur en ligne choisi (groq_ocr ou gemini_ocr), ou None pour Tesseract."""
    e = engine()
    if e == "groq":
        from services import groq_ocr
        return groq_ocr
    if e == "gemini":
        from services import gemini_ocr
        return gemini_ocr
    return None


def read_lines(img):
    """OCR Tesseract d'une page (image PIL déjà masquée si besoin) -> lignes avec boîtes (voir _lines_from).
    Adapté à l'IMPRIMÉ ; sur du manuscrit, préférer Groq ou Gemini (read_copy)."""
    img = prepare(img)
    return _lines_from(_tesseract_data(img), img.width, img.height)


def read_copy(images, questions):
    """Lecture directe d'une copie par le moteur en ligne : {numero: {texte, confiance, page, zone}}.
    Renvoie None si on doit utiliser le chemin Tesseract (moteur Tesseract, ou moteur en ligne en échec avec secours activé)."""
    mod = _cloud()
    if mod is None:
        return None
    try:
        return mod.read_copy(images, questions)
    except OcrError:
        if current_app.config["OCR_FALLBACK"] != "tesseract":
            raise
        return None


def read_identity(header_img):
    """Nom/prénom/matricule lus dans l'en-tête de la page 1 : {"nom","prenom","matricule"} (chaînes vides si rien)."""
    from services import identity
    mod = _cloud()
    if mod is not None:
        try:
            return mod.read_identity(header_img)
        except OcrError:
            if current_app.config["OCR_FALLBACK"] != "tesseract":
                raise
    return identity.parse_header([l["texte"] for l in read_lines(header_img)])


def read_pdf(path):
    """Renvoie [{"n", "texte", "confiance" (None = texte natif, fiable), "source" ("TEXTE"|"OCR")}]."""
    try:
        import fitz  # PyMuPDF
    except ImportError:
        raise OcrError("Le module PyMuPDF n'est pas installé (pip install -r requirements.txt).")
    try:
        doc = fitz.open(path)
    except Exception:
        raise OcrError("Ce PDF ne peut pas être ouvert (fichier corrompu ou protégé).")
    pages = []
    with doc:
        if doc.needs_pass:
            raise OcrError("Ce PDF est protégé par un mot de passe.")
        if doc.page_count > current_app.config["EPREUVE_MAX_PAGES"]:
            raise OcrError(f"L'épreuve dépasse {current_app.config['EPREUVE_MAX_PAGES']} pages.")
        for i, page in enumerate(doc, 1):
            text = page.get_text("text") or ""
            if len(text.strip()) >= MIN_CHARS:
                pages.append({"n": i, "texte": text, "confiance": None, "source": "TEXTE"})
                continue
            pix = page.get_pixmap(dpi=current_app.config["OCR_DPI"])
            text, conf = _ocr_image(pix.tobytes("png"))
            pages.append({"n": i, "texte": text, "confiance": conf, "source": "OCR"})
    return pages
