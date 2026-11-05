"""Découpage du texte d'une épreuve en EXERCICES, puis en QUESTIONS (énoncé, type, points). Fonctions pures.

Principe : un exercice (ou une partie) ouvre un nouveau groupe et la numérotation des questions y repart de zéro.
Une question ne peut donc jamais « déborder » sur l'exercice voisin, même si les deux ont une question « 1. ».

Repères reconnus
  exercice : « Exercice 2 », « EXERCICE II », « Exo 3 », « Problème 1 », « Partie A », « Section B », éventuellement
             suivis d'un titre et d'un barème « (6 points) » ;
  question : « 1. », « 2) », « 1.1 », « 2.3) », « Question 4 », « Q5 » (a), b), c)… restent dans l'énoncé).
Une question numérotée « 1. » est acceptée seulement si elle suit la logique du groupe (1 puis 2 puis 3 ; 1.1 puis 1.2 ;
2.1 après 1.x…) : un numéro isolé dans une phrase ou une liste de données ne coupe pas la question en cours."""
import re

EX_HEAD = re.compile(
    r"^\s*(exercice|exercise|exo|probl[èe]me|partie|part|section)\s*(?:n\s*[°ºo]\s*)?(\d{1,2}|[IVX]{1,4}|[A-Za-z])\b\s*[\.\):\-–—]*\s*(.*)$",
    re.I)
SUB_KINDS = {"partie", "part", "section"}            # sous-découpage d'un exercice (Partie A / Partie B)
Q_HEAD = re.compile(r"^\s*(?:question|q)\s*\.?\s*°?\s*(\d{1,2}(?:\s*[.\-]\s*\d{1,2})?)\s*[\.\):\-–—]?\s*(.*)$", re.I)
DOTTED = re.compile(r"^\s*(\d{1,2})\.(\d{1,2})\s*[\.\):\-–—]?\s*(\S.*)?$")
BARE = re.compile(r"^\s*(\d{1,2})\s*[\.\)]\s*(\S.*)$")
PTS = re.compile(r"[\(\[]?\s*(\d+(?:[.,]\d+)?)\s*(?:pts?|points?)\b\s*[\)\]]?", re.I)
OPTION = re.compile(r"^\s*[\(\[]?([A-Da-d])[\)\]\.]\s+\S")
FIGURE = re.compile(r"\b(figure|sch[ée]ma|graphique|courbe|image|illustration|ci-dessous|ci-contre|diagramme)\b", re.I)
COURTE = re.compile(r"\b(d[ée]finir|citer|donner|nommer|quel(?:le)?s?|combien|indiquer|quand|qui)\b", re.I)
BRUIT = re.compile(r"^\s*(?:-\s*)?(?:page\s*)?\d{1,3}\s*(?:/|sur)\s*\d{1,3}\s*(?:-\s*)?$|^\s*page\s*\d{1,3}\s*$|"
                   r"^\s*[-–—]\s*\d{1,3}\s*[-–—]\s*$|^\s*(?:bon(?:ne)?\s+(?:chance|courage)|fin\s+(?:du\s+sujet|de\s+l.[ée]preuve))\W*$", re.I)
IMPERATIF = re.compile(r"^\s*[\(\[]?[A-Za-z][\)\]\.]\s+(?:calcul|montr|d[ée]montr|expliqu|justifi|d[ée]termin|donn|cit|d[ée]fin|[ée]tudi|trac|d[ée]dui|v[ée]rifi|comment|compar|quel|pourquoi|combien)", re.I)
ROMAINS = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10}


def _num(s):
    return float(s.replace(",", "."))


def _ref(raw):
    """« 2 » -> (2,) ; « 1.2 » -> (1, 2)."""
    return tuple(int(x) for x in re.split(r"\s*[.\-]\s*", raw.strip()))


def _label(t):
    return ".".join(str(x) for x in t)


def _follows(t, last):
    """La référence t est-elle la suite logique de last (dernière question du groupe, ou None) ?"""
    if last is None:
        return t in ((1,), (1, 1))
    if len(t) == 1:
        return t[0] == last[0] + 1
    m, k = t
    if len(last) == 1:                                  # « 1. » puis « 1.1 » (sous-question) ou « 2.1 »
        return (m == last[0] and k == 1) or (m == last[0] + 1 and k == 1)
    return (m == last[0] and k == last[1] + 1) or (m == last[0] + 1 and k == 1)


def _ex_header(line):
    """-> (genre, étiquette, titre) si la ligne ouvre un exercice/une partie, sinon None."""
    m = EX_HEAD.match(line)
    if not m:
        return None
    genre, lab, rest = m.group(1).lower(), m.group(2), m.group(3).strip()
    if genre in SUB_KINDS and not (lab.isdigit() or lab.isupper()):
        return None                                     # « partie a » dans une phrase : pas un titre
    if genre in ("exercice", "exercise", "exo") and len(lab) == 1 and lab.isalpha() and not lab.isupper() and lab.lower() != "a":
        return None                                     # « exercice b ... » en milieu de phrase
    return genre, lab.upper() if not lab.isdigit() else lab, rest


def _marker(line, last, seen):
    """-> (ref, reste, explicite) si la ligne ouvre une question, sinon None."""
    m = Q_HEAD.match(line)
    if m:
        t = _ref(m.group(1))
        if t not in seen:
            return t, m.group(2), True                  # « Question 3 » : repère explicite, on lui fait confiance
        return None
    d = DOTTED.match(line)
    if d:
        t = (int(d.group(1)), int(d.group(2)))
        if _follows(t, last) and t not in seen:
            return t, d.group(3) or "", False
        return None
    b = BARE.match(line)
    if b:
        t = (int(b.group(1)),)
        if _follows(t, last) and t not in seen:
            return t, b.group(2), False
    return None


def _split(pages):
    """-> [{"titre", "intro":[lignes], "points", "conf", "questions":[{"ref","lignes","conf","explicite"}]}]"""
    groups, cur, top_title, prev_header = [], None, "", None

    def new_group(titre, points, conf):
        g = {"titre": titre, "intro": [], "points": points, "conf": conf, "questions": []}
        groups.append(g)
        return g

    for page in pages:
        conf = page.get("confiance")
        for raw in (page.get("texte") or "").splitlines():
            line = raw.strip()
            if not line or BRUIT.match(line):
                continue
            h = _ex_header(line)
            if h:
                genre, lab, rest = h
                pts = [_num(x) for x in PTS.findall(rest)]
                title_rest = re.sub(r"[ \t]+", " ", PTS.sub("", rest)).strip(" :-–—.")
                if len(title_rest) > 120:                       # phrase plutôt qu'un titre : on garde en introduction
                    intro_line, title_rest = title_rest, ""
                else:
                    intro_line = None
                name = f"{genre.capitalize()} {lab}"
                if genre in SUB_KINDS and top_title:
                    full = f"{top_title} – {name}"
                else:
                    full = name
                    if genre not in SUB_KINDS:
                        top_title = name
                if title_rest:
                    full += f" : {title_rest}"
                if prev_header == full and cur is not None and not cur["questions"]:
                    continue                                    # en-tête répété (haut de page)
                cur = new_group(full, sum(pts) if pts else None, conf)
                prev_header = full
                if intro_line:
                    cur["intro"].append(intro_line)
                continue
            last = cur["questions"][-1]["ref"] if cur and cur["questions"] else None
            seen = {q["ref"] for q in cur["questions"]} if cur else set()
            mk = _marker(line, last, seen)
            if mk:
                if cur is None:                                 # questions sans en-tête d'exercice : exercice implicite
                    cur = new_group("Exercice 1", None, conf)
                ref, rest, explicite = mk
                cur["questions"].append({"ref": ref, "lignes": [rest] if rest else [], "conf": conf, "explicite": explicite})
            elif cur is not None:
                if cur["questions"]:
                    cur["questions"][-1]["lignes"].append(line)
                elif cur["points"] is None and PTS.fullmatch(line.strip()):
                    cur["points"] = _num(PTS.search(line).group(1))   # « (6 points) » seul sous le titre
                else:
                    cur["intro"].append(line)
    return groups


def _question(g, q, n, seuil):
    text = "\n".join(q["lignes"])
    found = [_num(x) for x in PTS.findall(text)]
    pts = sum(found)
    if len(found) == 1:  # un seul total : on le retire de l'énoncé ; plusieurs (sous-questions) : on garde le texte
        text = PTS.sub("", text, count=1)
    enonce = re.sub(r"[ \t]+", " ", text).strip(" \n:-–—")
    options = [l for l in q["lignes"] if OPTION.match(l)]
    brutes = [OPTION.match(l).group(1) for l in options]
    lettres = [x.lower() for x in brutes]
    # QCM : choix a, b, c… courts (A/B/C en majuscules : 2 suffisent) ; « a) Calculer… / b) Montrer… » sont des sous-questions
    qcm = (lettres[:2] == ["a", "b"] and (len(options) >= 3 or all(x.isupper() for x in brutes))
           and all(len(l) <= 90 for l in options) and not any(IMPERATIF.match(l) or "?" in l for l in options))
    if qcm:
        type_q = "QCM"
    elif len(enonce) <= 200 and COURTE.search(enonce):
        type_q = "COURTE"
    else:
        type_q = "OUVERTE"
    conf = q["conf"]
    douteux = len(enonce) < 8 or bool(FIGURE.search(enonce)) or (conf is not None and conf < seuil)
    return {"n": n, "ref": _label(q["ref"]), "enonce": enonce, "type": type_q, "pts": pts,
            "lecture": "À vérifier" if douteux else "Fiable"}


def parse(pages, seuil=65):
    """pages : [{"texte": str, "confiance": float|None}].
    Renvoie [{"n" (ordre de l'exercice), "titre", "intro", "points" (float|None),
              "questions": [{"n" (numéro global), "ref" (« 3 », « 1.2 »), "enonce", "type", "pts", "lecture"}]}].
    Les exercices sans question sont ignorés (simple titre de section)."""
    out, n = [], 0
    for g in _split(pages):
        if not g["questions"]:
            continue
        qs = []
        for q in g["questions"]:
            n += 1
            qs.append(_question(g, q, n, seuil))
        intro = re.sub(r"[ \t]+", " ", "\n".join(g["intro"])).strip()
        out.append({"n": len(out) + 1, "titre": g["titre"], "intro": intro, "points": g["points"], "questions": qs})
    return out
