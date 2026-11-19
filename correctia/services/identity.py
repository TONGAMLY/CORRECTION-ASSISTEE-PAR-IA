"""Reconnaissance de l'étudiant à partir du nom/prénom/matricule lus sur la copie. Fonctions pures.
Règle de prudence : mieux vaut laisser une copie « à identifier » que l'attribuer au mauvais étudiant."""
import re
import unicodedata
from difflib import SequenceMatcher

SEUIL = 0.85      # similarité minimale du nom complet
MARGE = 0.08      # écart minimal avec le deuxième meilleur candidat (sinon : ambiguïté)

NOM = re.compile(r"\bnoms?\b\s*[:\-]?\s*(.+?)(?=\s+pr[ée]noms?\b|\s+matricule|$)", re.I)
PRENOM = re.compile(r"\bpr[ée]noms?\b\s*[:\-]?\s*(.+?)(?=\s+matricule|\s+noms?\b|$)", re.I)
MATRICULE = re.compile(r"\bmatricule\b\s*[:\-]?\s*([A-Za-z0-9][A-Za-z0-9\-_/]*)", re.I)


def norm(s):
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def norm_matricule(s):
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


def similarity(a, b):
    """Insensible à la casse, aux accents, à la ponctuation et à l'ordre nom/prénom."""
    ta, tb = " ".join(sorted(norm(a).split())), " ".join(sorted(norm(b).split()))
    return SequenceMatcher(None, ta, tb).ratio() if ta and tb else 0.0


def parse_header(lines):
    """Texte OCR de l'en-tête (liste de lignes) -> {"nom", "prenom", "matricule"} (chaînes, éventuellement vides).
    Chaque champ est cherché ligne par ligne, pour ne pas déborder sur le reste de l'en-tête."""
    out = {"nom": "", "prenom": "", "matricule": ""}
    for key, rx in (("nom", NOM), ("prenom", PRENOM), ("matricule", MATRICULE)):
        for line in lines:
            m = rx.search(line.strip())
            if m:
                out[key] = m.group(1).strip(" .:-")
                break
    return out


def match(detected, candidates, seuil=SEUIL, marge=MARGE):
    """detected : {"nom","prenom","matricule"} ; candidates : [{"id","nom","prenom","matricule"}].
    Renvoie l'id de l'étudiant reconnu, ou None (rien d'assez sûr)."""
    full = f"{detected.get('nom', '')} {detected.get('prenom', '')}".strip()
    mat = norm_matricule(detected.get("matricule"))
    if mat:
        for c in candidates:
            if norm_matricule(c.get("matricule")) == mat:
                # le matricule est exact ; on exige seulement que le nom ne le contredise pas
                return c["id"] if (not full or similarity(full, f"{c['nom']} {c['prenom']}") >= 0.6) else None
    if not full:
        return None
    scored = sorted(((similarity(full, f"{c['nom']} {c['prenom']}"), c["id"]) for c in candidates), reverse=True)
    if not scored or scored[0][0] < seuil:
        return None
    if len(scored) > 1 and scored[0][0] - scored[1][0] < marge:
        return None
    return scored[0][1]
