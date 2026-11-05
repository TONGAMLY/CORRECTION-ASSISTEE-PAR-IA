"""Découpage du texte OCR d'une copie par exercice puis par question. Fonctions pures (testables sans Tesseract ni base).

La numérotation repart à 1 dans chaque exercice : « Exercice 2 » puis « 1. » désigne la question 1 de l'exercice 2, pas celle
de l'exercice 1. Les repères reconnus sont « Exercice N », « Question N », « Q N », « Réponse N », « R N », « 1. », « 2) »,
« 1.2 ». Un numéro n'est accepté que s'il correspond à une question encore sans réponse de l'exercice courant (dans
l'ordre), ou s'il rouvre la numérotation (« 1. ») au début d'un exercice suivant."""
import re

EX_HEAD = re.compile(r"^\s*(?:exercice|exercise|exo|probl[èe]me|partie|part|section)\s*(?:n\s*[°ºo]\s*)?(\d{1,2}|[IVX]{1,4}|[A-Za-z])\b\s*[\.\):\-–—]*\s*(.*)$", re.I)
# « Question 2 », « Q2 », « Réponse 2 », « Rép 2 », « R2 » (numéro simple ou pointé : « Question 1.2 »)
HEAD = re.compile(r"^\s*(?:q(?:u\w{2,7})?|r[ée]p(?:onse)?|r)\s*[\.°n:]*\s*(\d{1,3}(?:\s*\.\s*\d{1,2})?)\b\s*[\.\):\-–—]?\s*(.*)$", re.I)
DOTTED = re.compile(r"^\s*(\d{1,2})\.(\d{1,2})\s*[\.\):\-–—]?\s*(.*)$")
# « 2. », « 2) », « 2 - » : seulement si le numéro est attendu
BARE = re.compile(r"^\s*(\d{1,2})\s*[\.\)\-–—:]\s*(.*)$")
ROMAINS = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10}


def _structure(expected):
    """Accepte une liste de numéros (ancien format : un seul exercice) ou
    [{"n": ordre, "questions": [{"numero": global, "ref": "1"}]}]. -> liste d'exercices normalisée."""
    expected = list(expected)
    if expected and not isinstance(expected[0], dict):
        return [{"n": 1, "questions": [{"numero": n, "ref": str(n)} for n in expected]}]
    return [{"n": e.get("n", i), "questions": [{"numero": q["numero"], "ref": str(q.get("ref") or q["numero"])} for q in e["questions"]]}
            for i, e in enumerate(expected, 1)]


def _norm(ref):
    return re.sub(r"\s+", "", str(ref)).strip(".")


def _label_to_n(lab):
    lab = lab.strip()
    if lab.isdigit():
        return int(lab)
    if lab.upper() in ROMAINS:
        return ROMAINS[lab.upper()]
    return ord(lab.upper()[0]) - 64 if len(lab) == 1 and lab.isalpha() else None


def find_markers(lines, expected):
    """[(index_ligne, numero_global, reste_de_la_ligne)] des repères de questions, dans l'ordre de lecture."""
    exos = _structure(expected)
    flat = [(i, j, q) for i, e in enumerate(exos) for j, q in enumerate(e["questions"])]
    seen, out = set(), []
    state = {"cur": -1, "last": -1, "last_global": -1}   # exercice courant, dernière question dedans, dernière position globale

    def find(ref):
        cur, last = state["cur"], state["last"]
        r = _norm(ref)
        if cur >= 0:                                     # 1. question suivante de l'exercice courant
            for j, q in enumerate(exos[cur]["questions"]):
                if j > last and _norm(q["ref"]) == r and q["numero"] not in seen:
                    return cur, j
        for i in range(max(cur, -1) + 1, len(exos)):     # 2. la numérotation repart : 1re question d'un exercice suivant
            qs = exos[i]["questions"]
            if qs and _norm(qs[0]["ref"]) == r and qs[0]["numero"] not in seen:
                return i, 0
        if r.isdigit():                                  # 3. numérotation continue sur toute la copie (1..n)
            for pos, (i, j, q) in enumerate(flat):
                if q["numero"] == int(r) and q["numero"] not in seen and pos > state["last_global"]:
                    return i, j
        return None

    for idx, l in enumerate(lines):
        txt = l["texte"]
        h = EX_HEAD.match(txt)
        if h:                                            # « Exercice 2 » : bascule vers cet exercice s'il existe et n'est pas passé
            n = _label_to_n(h.group(1))
            target = next((k for k, e in enumerate(exos) if e["n"] == n), None)
            if target is not None and target >= max(state["cur"], 0) and not (target == state["cur"] and state["last"] >= 0):
                state["cur"], state["last"] = target, -1
            continue
        m = HEAD.match(txt)
        d = DOTTED.match(txt) if not m else None
        b = BARE.match(txt) if not (m or d) else None
        if m:
            ref, rest = m.group(1), m.group(2)
        elif d:
            ref, rest = f"{d.group(1)}.{d.group(2)}", d.group(3)
        elif b:
            ref, rest = b.group(1), b.group(2)
        else:
            continue
        hit = find(ref)
        if hit is None:
            continue
        i, j = hit
        q = exos[i]["questions"][j]
        state["cur"], state["last"] = i, j
        state["last_global"] = max(state["last_global"], next(p for p, (a, c, _) in enumerate(flat) if a == i and c == j))
        seen.add(q["numero"])
        out.append((idx, q["numero"], rest))
    return out


def segment(lines, expected):
    """lines : [{"texte", "conf", "n", "x", "y", "w", "h", "page"}] (toutes pages, dans l'ordre).
    expected : numéros de questions (liste d'entiers) ou structure par exercice (voir find_markers).
    Renvoie {numero_global: {"texte", "confiance" (0-100 | None), "page", "zone" (x, y, w, h) en millièmes | None}}
    Les questions sans repère trouvé sont absentes du résultat."""
    marks = find_markers(lines, expected)
    out = {}
    for k, (idx, n, rest) in enumerate(marks):
        end = marks[k + 1][0] if k + 1 < len(marks) else len(lines)
        body = [l for l in lines[idx + 1:end] if not EX_HEAD.match(l["texte"])]   # un titre d'exercice n'appartient pas à la réponse
        first = lines[idx]
        parts = ([rest] if rest.strip() else []) + [l["texte"] for l in body]
        words = (first["n"] if rest.strip() else 0) + sum(l["n"] for l in body)
        conf = None
        if words:
            weighted = (first["conf"] * first["n"] if rest.strip() else 0) + sum(l["conf"] * l["n"] for l in body)
            conf = round(weighted / words, 2)
        same = [first] + [l for l in body if l.get("page") == first.get("page")]
        x0, y0 = min(l["x"] for l in same), min(l["y"] for l in same)
        x1, y1 = max(l["x"] + l["w"] for l in same), max(l["y"] + l["h"] for l in same)
        out[n] = {"texte": "\n".join(parts).strip(), "confiance": conf, "page": first.get("page", 1),
                  "zone": (x0, y0, x1 - x0, y1 - y0)}
    return out
