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
OPTION = re.compile(r"^\s*(?:[\[\(]\s*[xX✓✔]?\s*[\]\)]\s*|[☐□■▢○◯]\s*)?[\(\[]?([A-Da-d])[\)\]\.]\s+\S")
FIGURE = re.compile(r"\b(figure|sch[ée]ma|graphique|courbe|image|illustration|ci-dessous|ci-contre|diagramme)\b", re.I)
COURTE = re.compile(r"\b(d[ée]finir|citer|donner|nommer|quel(?:le)?s?|combien|indiquer|quand|qui)\b", re.I)
BRUIT = re.compile(r"^\s*(?:-\s*)?(?:page\s*)?\d{1,3}\s*(?:/|sur)\s*\d{1,3}\s*(?:-\s*)?$|^\s*page\s*\d{1,3}\s*$|"
                   r"^\s*[-–—]\s*\d{1,3}\s*[-–—]\s*$|^\s*(?:bon(?:ne)?\s+(?:chance|courage)|fin\s+(?:du\s+sujet|de\s+l.[ée]preuve))\W*$", re.I)
IMPERATIF = re.compile(r"^\s*[\(\[]?[A-Za-z][\)\]\.]\s+(?:calcul|montr|d[ée]montr|expliqu|justifi|d[ée]termin|donn|cit|d[ée]fin|[ée]tudi|trac|d[ée]dui|v[ée]rifi|comment|compar|quel|pourquoi|combien)", re.I)
# En-tête administratif du sujet (cadre « Contrôle Continu… Année académique »), parfois extrait APRÈS le dernier exercice
ENTETE = re.compile(
    r"^\s*(?:contr[ôo]le\s+continu|devoir\s+surveill[ée]|examen\s+(?:final|partiel)|session\s+(?:normale|de\s+rattrapage))\b.*$|"
    r"^\s*(?:fili[èe]re(?:\s*/\s*classe)?|classe|mati[èe]re|enseignants?|dur[ée]e|date|semestre|niveau|ann[ée]e(?:\s+acad[ée]mique)?|acad[ée]mique)\s*(?::.*|\d.*)?$|"
    r"^\s*(?:documents?|calculatrices?)\s+(?:autoris[ée]s?|interdit[es]?)\b.*$|"
    r"^\s*(?:(?:oui|non)\s*[☐□■▢]*\s*)+$|^\s*20\d\d\s*[/\-]\s*20\d\d\s*$|^\s*[☐□■▢]+\s*$", re.I)
# Barème expliqué sur la ligne du titre (« Bonne réponse = 1,5pts Aucune réponse = 0pt… ») : ce n'est pas le total de la partie
BAREME_TXT = re.compile(r"\b(?:bonne|mauvaise|aucune)\s+r[ée]ponse\b.*$", re.I)
ROMAN_HEAD = re.compile(r"^\s*([IVX]{1,4})(?![A-Za-zÀ-ÿ])\s*([\.\):\-–—]?)\s*(\S.*)$")           # chiffres romains en MAJUSCULES seulement
HEAD_WORDS = re.compile(r"\b(exercice|exercise|probl[èe]me|partie|section|qcm|questions?|compr[ée]hension|cas\s+pratique|th[ée]orie|"
                        r"pratique|r[ée]daction|analyse)\b", re.I)
KEY_HEAD = re.compile(r"^\s*(exercice|exercise|probl[èe]me)\b\s*([:\-–—]?)\s*(.*)$", re.I)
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


def _upper_ratio(text):
    letters = [c for c in text if c.isalpha()]
    return sum(c.isupper() for c in letters) / len(letters) if len(letters) >= 3 else 0.0


def _loose_header(line, n_top):
    """Titres sans « Exercice N » : « I. QCM (15 pts) », « II EXERCICE DE COMPREHENSION - 5 POINTS », « EXERCICE : Réseaux (4 pts) ».
    Prudent : un chiffre romain seul ne suffit pas, il faut un mot de titre, un barème ou un titre en majuscules.
    -> (genre, étiquette, titre) ou None. n_top = nombre d'exercices déjà ouverts (pour numéroter « EXERCICE DE … » sans numéro)."""
    if len(line) > 140:
        return None
    m = ROMAN_HEAD.match(line)
    if m and m.group(1) in ROMAINS and m.group(3):
        lab, sep, rest = m.group(1), m.group(2), m.group(3).strip()
        no_pts = PTS.sub("", rest)
        solid = bool(HEAD_WORDS.search(rest) or PTS.search(rest) or (sep and _upper_ratio(no_pts) >= 0.7))
        if solid and (sep or lab not in ("V", "X")):
            return "partie", lab, rest
    k = KEY_HEAD.match(line)
    if k and not re.match(r"\s*(?:n\s*[°ºo]\s*)?\d|\s*[IVX]{1,4}\b", line[len(k.group(1)):], re.I):
        rest = k.group(3).strip()
        if len(line) <= 120 and (PTS.search(rest) or _upper_ratio(line) >= 0.7 or k.group(2)):
            return k.group(1).lower(), str(n_top + 1), rest
    return None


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
    groups, cur, top_title, prev_header, n_top = [], None, "", None, 0

    def new_group(titre, points, conf):
        g = {"titre": titre, "intro": [], "points": points, "conf": conf, "questions": []}
        groups.append(g)
        return g

    for page in pages:
        conf = page.get("confiance")
        for raw in (page.get("texte") or "").splitlines():
            line = raw.strip()
            if not line or BRUIT.match(line) or ENTETE.match(line):
                continue
            h = _ex_header(line) or _loose_header(line, n_top)
            if h:
                genre, lab, rest = h
                bm = BAREME_TXT.search(rest)
                bareme_txt = None
                if bm:
                    bareme_txt, rest = bm.group(0).strip(), rest[:bm.start()].strip()
                pts = [_num(x) for x in PTS.findall(rest)][:1]          # le premier barème annoncé = total de l'exercice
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
                        n_top += 1
                if title_rest:
                    full += f" : {title_rest}"
                if prev_header == full and cur is not None and not cur["questions"]:
                    continue                                    # en-tête répété (haut de page)
                cur = new_group(full, sum(pts) if pts else None, conf)
                prev_header = full
                if intro_line:
                    cur["intro"].append(intro_line)
                if bareme_txt:
                    cur["intro"].append(bareme_txt)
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
           and all(len(l) <= 160 for l in options) and not any(IMPERATIF.match(l) or "?" in l for l in options))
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
        if g["points"] and qs and all(not q["pts"] for q in qs):
            part = g["points"] / len(qs)
            if abs(part * 4 - round(part * 4)) < 1e-9:
                for q in qs:
                    q["pts"] = part
        intro = re.sub(r"[ \t]+", " ", "\n".join(g["intro"])).strip()
        out.append({"n": len(out) + 1, "titre": g["titre"], "intro": intro, "points": g["points"], "questions": qs})
    return out
