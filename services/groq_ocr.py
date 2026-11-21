"""Lecture de copies manuscrites avec l'API Groq (REST compatible OpenAI, sans SDK).

Pourquoi en plusieurs appels : un modèle vision de Groq accepte peu d'images par requête (3 pour Qwen 3.6) et le forfait
gratuit limite les jetons par minute. Une copie est donc lue ainsi :
  1. identité      : le HAUT de la page 1 seulement (nom, prénom, matricule) ;
  2. transcription : les pages par paquets de GROQ_PAGES_PER_CALL (1 par défaut) → « blocs » de texte avec leur page,
                     une confiance auto-évaluée (0-100) et leur position ;
  3. rattachement  : appel texte seul — la structure de l'examen (exercices → questions) + les blocs numérotés ; le modèle
                     renvoie, pour chaque question, les NUMÉROS de blocs qui lui répondent. Il ne recopie rien : le texte vient
                     de l'étape 2, ce qui limite les inventions et conserve la position (zone) de chaque réponse.
La confiance est une auto-évaluation du modèle (indicative). Toute zone incertaine marquée [?] plafonne la confiance à 40."""
import base64
import io
import json
import logging
import re
import time
import urllib.error
import urllib.request

from flask import current_app

from services import copy_marks, gemini_ocr, maths, prompt_safety, zone_fix
from services.ocr_service import OcrError

URL = "https://api.groq.com/openai/v1/chat/completions"
USER_AGENT = "AICIA/1.0"      # sans User-Agent « navigateur » ou propre, le pare-feu de Groq répond 403 (code 1010)
TRANSIENT = (429, 500, 502, 503, 504)
INJECTION = gemini_ocr.INJECTION
# Modèles vision essayés (dans cet ordre) si celui du .env n'existe pas pour la clé : le catalogue de Groq change vite.
log = logging.getLogger(__name__)
FALLBACK_MODELS = ("qwen/qwen3.8-27b", "qwen/qwen3.6-27b")
_good_model = {}


class _Http(Exception):
    """Erreur HTTP de Groq : code, message de Groq (error.message), délai conseillé en secondes (ou None)."""

    def __init__(self, code, msg, retry_after=None):
        super().__init__(f"{code} {msg}")
        self.code, self.msg, self.retry_after = code, msg, retry_after


# ---------------------------------------------------------------- images


def _data_url(img):
    """Image PIL -> (data:image/jpeg;base64,…, (largeur, hauteur) envoyées). Réduite pour économiser les jetons."""
    from PIL import ImageOps
    side = current_app.config.get("GROQ_MAX_SIDE", 1400)
    img = ImageOps.exif_transpose(img).convert("RGB")
    if max(img.size) > side:
        k = side / max(img.size)
        img = img.resize((int(img.width * k), int(img.height * k)))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=82)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii"), img.size


# ---------------------------------------------------------------- réseau


def _wait_text(seconds):
    m = int(round(seconds / 60))
    return f"{m} min" if seconds >= 90 else f"{int(round(seconds))} s"


def _parse_retry_after(headers, msg):
    """Secondes à attendre : en-tête Retry-After, sinon « try again in 1m3.4s » dans le message de Groq."""
    try:
        return float(headers.get("retry-after"))
    except (TypeError, ValueError, AttributeError):
        pass
    m = re.search(r"try again in\s+(?:(\d+)h)?(?:(\d+)m(?!s))?(?:(\d+(?:\.\d+)?)s)?(?:(\d+(?:\.\d+)?)ms)?", msg or "")
    if m and any(m.groups()):
        h, mi, s, ms = (float(x) if x else 0.0 for x in m.groups())
        return h * 3600 + mi * 60 + s + ms / 1000
    return None


def _post(payload, cfg):
    """POST avec nouveaux essais sur erreur temporaire (429/5xx : on attend le délai demandé par Groq).
    Lève _Http (erreur définitive) ou OcrError (réseau, quota trop long à attendre)."""
    data = json.dumps(payload).encode()
    attempts = 1 + max(0, cfg.get("GROQ_RETRIES", 3))
    for attempt in range(attempts):
        req = urllib.request.Request(URL, data=data, method="POST", headers={
            "Content-Type": "application/json", "Authorization": "Bearer " + cfg["GROQ_API_KEY"], "User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=cfg["GROQ_TIMEOUT"]) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            raw = ""
            try:
                raw = e.read().decode("utf-8", "replace")
                msg = str(json.loads(raw).get("error", {}).get("message", ""))[:300]
            except (ValueError, AttributeError, OSError):
                msg = raw[:200]
            wait = _parse_retry_after(getattr(e, "headers", None), msg)
            if e.code in TRANSIENT and attempt < attempts - 1:
                wait = (wait if wait is not None else (5, 15, 30)[min(attempt, 2)]) + 1
                if wait > cfg.get("GROQ_MAX_WAIT", 65):      # quota journalier : inutile d'attendre des heures dans la requête
                    raise OcrError(f"Quota Groq atteint : Groq demande d'attendre {_wait_text(wait)} (limite de jetons ou de requêtes). "
                                   "Relancez la lecture plus tard ou passez à l'offre Developer." + (f" ({msg})" if msg else ""))
                time.sleep(wait)
                continue
            raise _Http(e.code, msg, wait)
        except (urllib.error.URLError, TimeoutError, OSError):
            if attempt < attempts - 1:
                time.sleep(3 * (attempt + 1))
                continue
            raise OcrError("Groq injoignable (réseau ou délai dépassé).")
        except ValueError:
            raise OcrError("Réponse Groq illisible.")


def _explain(h, model):
    low = h.msg.lower()
    suffix = f" ({h.msg})" if h.msg else ""
    if h.code == 401:
        return "Groq a refusé la clé API : vérifiez GROQ_API_KEY dans .env" + suffix + "."
    if h.code in (400, 404) and "model" in low and any(w in low for w in ("not found", "decommission", "does not exist", "no longer", "not supported")):
        return f"Le modèle Groq « {model} » n'est pas disponible pour votre clé" + suffix + ". Indiquez un modèle valide dans .env (GROQ_MODEL=...)."
    if h.code == 403:
        return f"Accès refusé par Groq (modèle {model})" + suffix + ". Vérifiez la clé, l'organisation et les modèles autorisés sur console.groq.com."
    if h.code == 404:
        return f"Groq : ressource introuvable (modèle {model})" + suffix + "."
    if h.code == 413:
        return ("Requête trop volumineuse pour la limite de jetons de votre forfait Groq" + suffix + ". Réduisez GROQ_MAX_SIDE dans .env "
                "(ex. 1100) ou passez à l'offre Developer.")
    if h.code == 429:
        return f"Quota Groq atteint (modèle {model})" + suffix + ". Patientez puis relancez la lecture."
    if h.code == 400:
        return "Groq a refusé la requête" + (f" : {h.msg}" if h.msg else " (erreur 400)") + "."
    return f"Groq indisponible (erreur {h.code}, modèle {model})" + suffix + "."


def _model_unavailable(h):
    low = h.msg.lower()
    return h.code in (400, 403, 404) and "model" in low and any(
        w in low for w in ("does not exist", "not found", "decommission", "no longer", "do not have access", "not supported"))


def _repair_json(text):
    """Répare un JSON abîmé : barres obliques inverses de formules (\\frac, \\sum…), retours à la ligne bruts dans les chaînes,
    sortie coupée par la limite de jetons (chaîne, tableau ou objet laissés ouverts). Renvoie un objet ou None."""
    a = text.find("{")
    if a == -1:
        return None
    t = text[a:]
    t = re.sub(r'\\(?=[A-Za-z]{2,})(?!u[0-9a-fA-F]{4})|\\(?!["\\\\/bfnrtu])', lambda m: "\\\\", t)   # \\frac, \\alpha… -> barre littérale
    out, stack, in_str, esc = [], [], False, False
    for ch in t:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            elif ch == "\n":
                out.append("\\n")
                continue
            out.append(ch)
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
        elif ch in "}]" and stack:
            stack.pop()
        out.append(ch)
        if not stack:
            break
    r = "".join(out)
    if in_str:
        r += '"'
    r = re.sub(r",\s*$", "", r) + "".join(reversed(stack))
    for cand in (r, re.sub(r',\s*([}\]])', r"\1", r)):
        try:
            return json.loads(cand)
        except ValueError:
            pass
    return None


def _extract_json(text):
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    for candidate in (text, re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S)):
        try:
            return json.loads(candidate)
        except ValueError:
            pass
    a, b = text.find("{"), text.rfind("}")
    if a != -1 and b > a:
        try:
            return json.loads(text[a:b + 1])
        except ValueError:
            pass
    data = _repair_json(re.sub(r"^```(?:json)?\s*", "", text))
    if isinstance(data, dict) and data:
        return data
    raise OcrError("Groq n'a pas renvoyé de réponse exploitable (JSON attendu) : relancez la lecture.")


def _chat(model, content, max_tokens=None, system=None):
    """Un appel de discussion ; renvoie le JSON de la réponse. Isolé pour être remplacé dans les tests.
    Si le modèle est introuvable pour la clé, on essaie FALLBACK_MODELS (GROQ_FALLBACK=0 pour désactiver) et on retient celui
    qui répond. Si Groq refuse reasoning_effort ou response_format pour ce modèle, on réessaie sans."""
    cfg = current_app.config
    if not cfg["GROQ_API_KEY"]:
        raise OcrError("Clé GROQ_API_KEY absente du fichier .env.")
    first = _good_model.get(model, model)
    candidates = [first] + ([m for m in (model,) + FALLBACK_MODELS if m != first] if cfg.get("GROQ_FALLBACK", True) else [])
    tried, last = [], None
    messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": content}]
    for m in candidates:
        payload = {"model": m, "messages": messages, "temperature": 0,
                   "max_completion_tokens": max_tokens or cfg.get("GROQ_MAX_TOKENS", 2048), "response_format": {"type": "json_object"}}
        if cfg.get("GROQ_REASONING_EFFORT"):
            payload["reasoning_effort"] = cfg["GROQ_REASONING_EFFORT"]
        resp = None
        for _ in range(3):
            try:
                resp = _post(payload, cfg)
                break
            except _Http as h:
                low = h.msg.lower()
                if h.code == 400 and "reasoning" in low and "reasoning_effort" in payload:
                    payload.pop("reasoning_effort")
                elif h.code == 400 and ("response_format" in low or "json" in low) and "response_format" in payload:
                    payload.pop("response_format")
                elif _model_unavailable(h):
                    tried.append(m)
                    last = h
                    break
                else:
                    raise OcrError(_explain(h, m))
        if resp is None:
            continue
        _good_model[model] = m
        cap = cfg.get("GROQ_MAX_TOKENS_CAP", 6000)
        while True:                                                   # réponse coupée : on relance avec plus de jetons
            try:
                choice = resp["choices"][0]
            except (KeyError, IndexError, TypeError, AttributeError):
                raise OcrError("Groq n'a pas renvoyé de transcription.")
            cur = payload["max_completion_tokens"]
            if choice.get("finish_reason") != "length" or cur >= cap:
                break
            payload["max_completion_tokens"] = min(cap, cur * 2)
            log.warning("Réponse Groq coupée à %s jetons : nouvel essai avec %s", cur, payload["max_completion_tokens"])
            try:
                resp = _post(payload, cfg)
            except _Http as h:
                raise OcrError(_explain(h, m))
        if choice.get("finish_reason") == "length":
            log.warning("Réponse Groq encore coupée à %s jetons : lecture partielle possible", payload["max_completion_tokens"])
        try:
            return _extract_json(choice["message"]["content"])
        except (KeyError, TypeError, AttributeError):
            raise OcrError("Groq n'a pas renvoyé de transcription.")
    if len(candidates) == 1 and last is not None:
        raise OcrError(_explain(last, candidates[0]))
    raise OcrError("Aucun modèle Groq disponible pour votre clé (essayés : " + ", ".join(tried or candidates) +
                   "). Lancez « python database/lister_modeles_groq.py » pour voir les modèles autorisés, puis indiquez-en un dans .env (GROQ_MODEL=...).")


# ---------------------------------------------------------------- prompts


def prompt_transcription(first_page, last_page):
    pages = f"la page {first_page}" if first_page == last_page else f"les pages {first_page} à {last_page}"
    return (
        f"Ce sont {pages} d'une copie d'examen écrite à la main, en français (mots anglais, code et formules possibles). "
        "Transcris FIDÈLEMENT tout le texte manuscrit, dans l'ordre de lecture, en BLOCS : une ligne ou un court paragraphe "
        "cohérent (une réponse longue = plusieurs blocs). Ne corrige ni l'orthographe ni les erreurs, n'ajoute rien, ne résous "
        "rien. " + maths.REGLE_FORMULES + "Passage illisible ou incertain : [?]. "
        "N'omets AUCUNE ligne, même courte, barrée ou en bas de page, et n'oublie aucun numéro de question. "
        "N'inclus ni le nom, ni le prénom, ni le matricule de l'étudiant. Les titres « Exercice N » et les numéros de question "
        "(« 1. », « 2) », « Q3 ») font partie du texte : garde-les au début du bloc concerné. "
        "Réponds UNIQUEMENT par un objet JSON de la forme "
        '{"blocs":[{"page":<numéro de page>,"texte":"...","confiance":<0-100>,"x1":<0-1000>,"y1":<0-1000>,"x2":<0-1000>,"y2":<0-1000>}]} '
        "où confiance = lisibilité et certitude de ta lecture, et (x1,y1)-(x2,y2) = coin haut-gauche et bas-droit du bloc sur la "
        "page, en millièmes de la largeur et de la hauteur de l'image. " + INJECTION
    )


def prompt_rattachement(questions, blocks):
    liste = prompt_safety.bloc("blocs", "\n".join(f"[b{i}] (page {b['page']}) {b['texte'][:700]}" for i, b in enumerate(blocks)))
    return (
        "Voici la structure d'un examen. Il est découpé en EXERCICES et la numérotation des questions REPART À 1 dans chaque "
        "exercice :\n" + prompt_safety.bloc("questions", gemini_ocr._structure_text(questions)) + "\n\n"
        "Voici la transcription de la copie d'un étudiant, en blocs numérotés dans l'ordre de lecture :\n" + liste + "\n\n"
        "Pour CHAQUE question de l'examen, indique les numéros des blocs qui contiennent la réponse de l'étudiant. Repère d'abord "
        "les exercices (« Exercice 2 », « Partie B »…) puis les questions de chacun ; ne confonds JAMAIS la question 1 d'un "
        "exercice avec la question 1 d'un autre. L'étudiant peut numéroter autrement que l'énoncé. Un bloc ne répond qu'à UNE "
        "question ; une réponse commence par son numéro (« 3) », « 3. », « Q3 ») et se poursuit dans les blocs suivants (puces, calculs) jusqu'au numéro suivant ; un bloc qui n'est pas une réponse (titre d'exercice seul, brouillon) n'est rattaché à aucune. Une question "
        "sans réponse : liste vide. Ne recopie aucun texte. "
        'Réponds UNIQUEMENT par un objet JSON {"questions":[{"id":<identifiant [id N] de la question>,"blocs":[<numéros>]}]} '
        "où id est l'entier de l'identifiant [id N] (PAS le numéro écrit par l'étudiant) et blocs les numéros N des blocs « [bN] ». " + INJECTION
    )


# ---------------------------------------------------------------- lecture des réponses (fonctions pures : testables)


def _box_to_zone(x1, y1, x2, y2, size=None):
    """Quatre coordonnées -> zone (x, y, largeur, hauteur) en millièmes, ou None. Si les valeurs dépassent 1000, ce sont des
    pixels de l'image envoyée (size) : on les ramène en millièmes."""
    try:
        x1, y1, x2, y2 = (float(v) for v in (x1, y1, x2, y2))
    except (TypeError, ValueError):
        return None
    if max(x1, y1, x2, y2) > 1000 and size:
        x1, x2, y1, y2 = x1 * 1000 / size[0], x2 * 1000 / size[0], y1 * 1000 / size[1], y2 * 1000 / size[1]
    x1, x2 = sorted((max(0, min(1000, x1)), max(0, min(1000, x2))))
    y1, y2 = sorted((max(0, min(1000, y1)), max(0, min(1000, y2))))
    if x2 - x1 < 1 or y2 - y1 < 1:
        return None
    return int(x1), int(y1), max(1, int(x2 - x1)), max(1, int(y2 - y1))


def parse_blocks(data, first_page, last_page, size=None):
    """JSON de transcription -> [{"page","texte","confiance","zone"}]. Tolérant : ignore les blocs vides ou invalides."""
    out = []
    for item in data.get("blocs", []) if isinstance(data, dict) else []:
        try:
            texte = maths.normaliser(str(item["texte"])).strip()
            page = int(item.get("page", first_page))
            conf = max(0, min(100, int(float(item.get("confiance", 50)))))
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if not texte:
            continue
        if not first_page <= page <= last_page:
            page = first_page
        if "[?]" in texte:
            conf = min(conf, 40)
        out.append({"page": page, "texte": texte, "confiance": float(conf),
                    "zone": _box_to_zone(item.get("x1"), item.get("y1"), item.get("x2"), item.get("y2"), size)})
    return out


def parse_assignment(data, nb_blocks, expected):
    """JSON de rattachement -> {id_question: [numéros de blocs]} ; un bloc n'est attribué qu'une fois (au premier)."""
    used, out = set(), {}
    for item in data.get("questions", []) if isinstance(data, dict) else []:
        try:
            qid = int(item["id"])
            idx = [int(i) for i in item.get("blocs", [])]
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if qid not in expected or qid in out:
            continue
        keep = sorted({i for i in idx if 0 <= i < nb_blocks and i not in used})
        used.update(keep)
        out[qid] = keep
    return out


def build_answers(blocks, assignment):
    """-> {id_question: {"texte","confiance","page","zone"}} pour les questions ayant du texte."""
    out = {}
    for qid, idx in assignment.items():
        chosen = [blocks[i] for i in idx]
        texte = "\n".join(b["texte"] for b in chosen).strip()
        if not texte:
            continue
        total = sum(len(b["texte"]) for b in chosen) or 1
        conf = sum(b["confiance"] * len(b["texte"]) for b in chosen) / total
        if "[?]" in texte:
            conf = min(conf, 40)
        first = chosen[0]
        same = [b["zone"] for b in chosen if b["page"] == first["page"] and b["zone"]]
        zone = None
        if same:
            x0, y0 = min(z[0] for z in same), min(z[1] for z in same)
            x1, y1 = max(z[0] + z[2] for z in same), max(z[1] + z[3] for z in same)
            zone = (x0, y0, max(1, x1 - x0), max(1, y1 - y0))
        out[qid] = {"texte": texte, "confiance": round(conf, 2), "page": first["page"], "zone": zone}
    return out


# ---------------------------------------------------------------- API utilisée par ocr_service


def read_identity(header_img):
    url, _ = _data_url(header_img)
    content = [{"type": "text", "text": gemini_ocr.PROMPT_IDENTITE + ' Réponds UNIQUEMENT par un objet JSON {"nom":"","prenom":"","matricule":""}.'},
               {"type": "image_url", "image_url": {"url": url}}]
    return gemini_ocr.parse_identity(_chat(current_app.config["GROQ_MODEL"], content, system=prompt_safety.SYSTEM_DONNEES))


def read_copy(images, questions):
    """images : pages (PIL, masquées si examen anonyme) ; questions : [(id, énoncé[, ref, n°_exercice, titre, énoncé_commun])].
    -> {id_question: {texte, confiance, page, zone}}"""
    cfg = current_app.config
    model = cfg["GROQ_MODEL"]
    per_call = max(1, min(3, cfg.get("GROQ_PAGES_PER_CALL", 1)))
    jobs = []
    for start in range(0, len(images), per_call):
        chunk = images[start:start + per_call]
        first, last = start + 1, start + len(chunk)
        content, size = [], None
        for k, img in enumerate(chunk):
            url, size = _data_url(img)
            content += [{"type": "text", "text": f"Page {first + k} :"}, {"type": "image_url", "image_url": {"url": url}}]
        content.append({"type": "text", "text": prompt_transcription(first, last)})
        jobs.append((content, first, last, size if len(chunk) == 1 else None))

    app = current_app._get_current_object()

    def lire(job):
        content, first, last, size = job
        with app.app_context():
            return parse_blocks(_chat(model, content, cfg.get("GROQ_OCR_MAX_TOKENS", 2500), system=prompt_safety.SYSTEM_DONNEES), first, last, size)

    workers = max(1, min(cfg.get("GROQ_PARALLEL", 3), len(jobs)))
    if workers == 1:
        results = [lire(j) for j in jobs]
    else:                                              # pages lues en parallèle ; l'ordre des pages est conservé
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(lire, jobs))
    blocks = [b for r in results for b in r]
    if not blocks:
        return {}
    blocks = copy_marks.split_blocks(blocks)            # un bloc = une réponse (coupé aux « 2) », « 3) »…)
    try:
        zone_fix.refine_blocks(blocks, images)          # zones recalées sur l'encre réellement présente
    except Exception:                                   # noqa: BLE001 — le recalage est un confort : on garde les zones du modèle
        pass
    expected = {item[0] for item in questions}
    data = _chat(cfg.get("GROQ_TEXT_MODEL") or model, prompt_rattachement(questions, blocks), system=prompt_safety.SYSTEM_DONNEES)      # texte seul : contenu = chaîne
    by_ai = parse_assignment(data, len(blocks), expected)
    final = copy_marks.merge_assignment(by_ai, copy_marks.marker_assignment(questions, blocks), len(blocks), expected)
    answers = build_answers(blocks, final)
    missing = [item for item in questions if item[0] not in answers]
    if missing and cfg.get("GROQ_RECHECK", True):
        try:
            for qid, a in _recheck(model, images, missing).items():
                answers.setdefault(qid, a)                       # jamais d'écrasement d'une réponse déjà trouvée
        except OcrError as e:
            log.warning("Relecture ciblée impossible : %s", e)
    still = [item[0] for item in questions if item[0] not in answers]
    if still:
        log.info("Réponses non repérées (ids) : %s ; %s blocs lus", still, len(blocks))
    return answers


def prompt_recherche(missing):
    liste = "\n".join(f"- [id {it[0]}] question {it[2] if len(it) > 2 and it[2] else it[0]}"
                      + (f" de l'exercice {it[3]}" if len(it) > 3 and it[3] is not None else "") + f" : {(it[1] or '')[:250]}" for it in missing)
    return (
        "Page d'une copie d'examen écrite à la main, en français. L'étudiant a peut-être répondu aux questions suivantes, "
        "numérotées à sa façon (« 2) », « 2. », « Q2 », « 2a »…) :\n" + prompt_safety.bloc("questions", liste) + "\n\n"
        "Pour chacune, cherche sa réponse SUR CETTE PAGE (elle commence par son numéro et dure jusqu'au numéro suivant) et "
        "transcris-la fidèlement, sans corriger ni compléter. Si la réponse n'est pas sur cette page, n'inclus pas la question. "
        "N'invente rien. Passage incertain : [?]. "
        'Réponds UNIQUEMENT par un objet JSON {"reponses":[{"id":<identifiant [id N]>,"texte":"...","confiance":<0-100>,'
        '"x1":<0-1000>,"y1":<0-1000>,"x2":<0-1000>,"y2":<0-1000>}]} avec (x1,y1)-(x2,y2) = coin haut-gauche et bas-droit de la '
        "réponse, en millièmes de la page. " + INJECTION)


def _recheck(model, images, missing):
    """Relit chaque page en cherchant UNIQUEMENT les questions sans réponse. -> {id: {texte, confiance (≤ 60 : à vérifier), page, zone}}"""
    cfg = current_app.config
    app = current_app._get_current_object()
    wanted = {it[0] for it in missing}
    prompt = prompt_recherche(missing)

    def page(k):
        with app.app_context():                     # thread de travail : _data_url et _chat lisent la configuration de l'application
            url, size = _data_url(images[k])
            content = [{"type": "text", "text": f"Page {k + 1} :"}, {"type": "image_url", "image_url": {"url": url}}, {"type": "text", "text": prompt}]
            data = _chat(model, content, cfg.get("GROQ_OCR_MAX_TOKENS", 2500), system=prompt_safety.SYSTEM_DONNEES)
        out = []
        for it in data.get("reponses", []) if isinstance(data, dict) else []:
            try:
                qid, texte = int(it["id"]), maths.normaliser(str(it["texte"])).strip()
                conf = max(0, min(60, int(float(it.get("confiance", 50)))))
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
            if qid in wanted and texte:
                out.append((k + 1, qid, texte, conf, _box_to_zone(it.get("x1"), it.get("y1"), it.get("x2"), it.get("y2"), size)))
        return out

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=max(1, min(cfg.get("GROQ_PARALLEL", 3), len(images)))) as pool:
        found = [r for part in pool.map(page, range(len(images))) for r in part]
    res = {}
    for pg, qid, texte, conf, zone in sorted(found, key=lambda r: r[0]):
        if qid in res:
            res[qid]["texte"] += "\n" + texte                    # réponse sur deux pages : on concatène
        else:
            res[qid] = {"texte": texte, "confiance": float(min(conf, 40) if "[?]" in texte else conf), "page": pg, "zone": zone}
    return res
