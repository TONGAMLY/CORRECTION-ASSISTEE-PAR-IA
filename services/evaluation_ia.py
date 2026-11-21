"""Évaluation de la correction IA : on rejoue la correction sur un jeu de réponses notées par un enseignant, puis on mesure l'accord.
Même code que la production (ia_service.noter_texte : mêmes prompts, mêmes relances) mais sans base de données. Fonctions testables
sans réseau (le modèle de langage est remplaçable, voir ia_llm.complete_json).

Format du jeu (JSON) : voir evaluation/README.md. Le rapport produit ne contient JAMAIS le texte des réponses (identifiants et notes seulement)."""
import json
import math
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from services import ia_llm, ia_service
from services.ocr_service import OcrError


# ───────────────────────── Jeu de données ─────────────────────────

def valider_jeu(jeu):
    """Lève ValueError (message en français, précis) si le jeu est inutilisable. Renvoie le jeu."""
    if not isinstance(jeu, dict) or not isinstance(jeu.get("questions"), list) or not isinstance(jeu.get("reponses"), list):
        raise ValueError("Le jeu doit contenir les listes « questions » et « reponses ».")
    if not jeu["questions"] or not jeu["reponses"]:
        raise ValueError("Le jeu est vide.")
    maxima = {}
    for q in jeu["questions"]:
        qid = q.get("id") if isinstance(q, dict) else None
        if not qid or qid in maxima:
            raise ValueError(f"Question sans identifiant ou en double : {qid!r}.")
        if not (q.get("enonce") or "").strip():
            raise ValueError(f"Question {qid} : énoncé manquant.")
        crits = q.get("criteres")
        if not isinstance(crits, list) or not crits:
            raise ValueError(f"Question {qid} : aucun critère de barème.")
        for c in crits:
            try:
                ok = (c.get("libelle") or "").strip() and float(c["points"]) > 0
            except (KeyError, TypeError, ValueError, AttributeError):
                ok = False
            if not ok:
                raise ValueError(f"Question {qid} : critère invalide (libellé et points > 0 obligatoires).")
        maxima[qid] = [float(c["points"]) for c in crits]
    vus = set()
    for r in jeu["reponses"]:
        rid = r.get("id") if isinstance(r, dict) else None
        if not rid or rid in vus:
            raise ValueError(f"Réponse sans identifiant ou en double : {rid!r}.")
        vus.add(rid)
        if r.get("question") not in maxima:
            raise ValueError(f"Réponse {rid} : question inconnue ({r.get('question')!r}).")
        if not isinstance(r.get("texte"), str):
            raise ValueError(f"Réponse {rid} : « texte » doit être une chaîne (vide si rien n'a été écrit).")
        notes = r.get("enseignant")
        mx = maxima[r["question"]]
        if not isinstance(notes, list) or len(notes) != len(mx):
            raise ValueError(f"Réponse {rid} : « enseignant » doit contenir {len(mx)} note(s), une par critère.")
        for n, m in zip(notes, mx):
            if isinstance(n, bool) or not isinstance(n, (int, float)) or not 0 <= n <= m:
                raise ValueError(f"Réponse {rid} : note {n!r} hors de [0, {m:g}].")
    return jeu


def charger_jeu(chemin):
    try:
        jeu = json.loads(Path(chemin).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ValueError(f"Jeu illisible ({e}).")
    return valider_jeu(jeu)


def objets_question(q):
    """(critères, corrigé) au format attendu par les prompts de ia_service. Les identifiants de critères sont 1, 2, 3…"""
    criteres = [SimpleNamespace(id=i, libelle=c["libelle"], points=Decimal(str(c["points"]))) for i, c in enumerate(q["criteres"], 1)]
    k = q.get("corrige")
    corrige = SimpleNamespace(reponse_attendue=k.get("reponse_attendue", ""), elements_cles=k.get("elements_cles", ""),
                              consignes_ia=k.get("consignes", "")) if k else None
    return criteres, corrige


# ───────────────────────── Rejeu ─────────────────────────

def rejouer(jeu, limite=None, progression=None):
    """Corrige chaque réponse du jeu avec l'IA. -> (lignes, interrompu). `interrompu` = message si l'IA est devenue inutilisable (quota, clé,
    réseau) : les lignes déjà corrigées sont conservées. `progression(i, total, ligne)` est appelée après chaque réponse."""
    questions = {q["id"]: q for q in jeu["questions"]}
    objets = {qid: objets_question(q) for qid, q in questions.items()}
    reponses = jeu["reponses"][:limite] if limite else jeu["reponses"]
    lignes, interrompu = [], None
    for i, rep in enumerate(reponses, 1):
        q = questions[rep["question"]]
        criteres, corrige = objets[q["id"]]
        ligne = {"id": rep["id"], "copie": rep.get("copie") or rep["id"], "question": q["id"],
                 "enseignant": [float(x) for x in rep["enseignant"]], "max": float(sum(c.points for c in criteres)),
                 "ia": None, "tentatives": 0, "confiance": None, "erreur": "", "modele": "", "version": ia_service.version_prompt(), "appel": False}
        if ia_service.est_vide(rep["texte"]):                       # comme en production : 0 sans appeler l'IA
            ligne["ia"] = [0.0] * len(criteres)
        else:
            try:
                res, erreur = ia_service.noter_texte(q["enonce"], q.get("consigne", ""), q.get("type", "Ouverte"), criteres, corrige,
                                                     rep["texte"], "[?]" in rep["texte"])
            except OcrError as e:
                ligne["erreur"], interrompu = f"IA indisponible : {e}", str(e)
                lignes.append(ligne)
                break
            ligne["appel"] = True
            if res is None:
                ligne["erreur"], ligne["tentatives"] = erreur or "réponse inexploitable", 3
            else:
                ligne.update(ia=[float(res["notes"][c.id][0]) for c in criteres], tentatives=res["tentatives"],
                             confiance=res["confiance"], modele=res["modele"], version=res["version"])
        lignes.append(ligne)
        if progression:
            progression(i, len(reponses), ligne)
    return lignes, interrompu


# ───────────────────────── Métriques ─────────────────────────

def _moyenne(xs):
    return sum(xs) / len(xs)


def pearson(xs, ys):
    """Corrélation de Pearson, ou None si elle n'est pas définie (moins de 2 points ou variance nulle)."""
    n = len(xs)
    if n < 2:
        return None
    mx, my = _moyenne(xs), _moyenne(ys)
    sxx, syy = sum((x - mx) ** 2 for x in xs), sum((y - my) ** 2 for y in ys)
    if sxx < 1e-12 or syy < 1e-12:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / math.sqrt(sxx * syy)


def _rangs(xs):
    ordre = sorted(range(len(xs)), key=lambda i: xs[i])
    rangs, i = [0.0] * len(xs), 0
    while i < len(ordre):
        j = i
        while j + 1 < len(ordre) and xs[ordre[j + 1]] == xs[ordre[i]]:
            j += 1
        for k in range(i, j + 1):
            rangs[ordre[k]] = (i + j) / 2 + 1                    # rang moyen en cas d'égalité
        i = j + 1
    return rangs


def spearman(xs, ys):
    return pearson(_rangs(xs), _rangs(ys)) if len(xs) >= 2 else None


def _arrondi(x, n=3):
    return None if x is None else round(x, n)


def stats(triplets, tolerance=0.5):
    """triplets : [(note enseignant, note IA, maximum)]. Écarts = IA − enseignant (biais > 0 : l'IA note plus généreusement)."""
    if not triplets:
        return {"n": 0}
    e, i = [t[0] for t in triplets], [t[1] for t in triplets]
    d = [b - a for a, b in zip(e, i)]
    return {"n": len(d), "mae": _arrondi(_moyenne([abs(x) for x in d])), "mae_pct_bareme": _arrondi(100 * _moyenne([abs(b - a) / m for a, b, m in triplets if m]), 1),
            "biais": _arrondi(_moyenne(d)), "rmse": _arrondi(math.sqrt(_moyenne([x * x for x in d]))), "ecart_max": _arrondi(max(abs(x) for x in d)),
            "pearson": _arrondi(pearson(e, i)), "spearman": _arrondi(spearman(e, i)),
            "accord_exact": _arrondi(sum(1 for x in d if abs(x) < 1e-9) / len(d)),
            "accord_tolerance": _arrondi(sum(1 for x in d if abs(x) <= tolerance + 1e-9) / len(d)),
            "surnotees": _arrondi(sum(1 for x in d if x > tolerance + 1e-9) / len(d)),
            "sous_notees": _arrondi(sum(1 for x in d if x < -tolerance - 1e-9) / len(d))}


def metriques(lignes, tolerance=0.5):
    """Trois niveaux : critères, réponses, copies (une copie compte seulement si TOUTES ses réponses ont été corrigées)."""
    ok = [l for l in lignes if l["ia"] is not None]
    reponses = [(sum(l["enseignant"]), sum(l["ia"]), l["max"]) for l in ok]
    criteres = [(e, i, l["max"]) for l in ok for e, i in zip(l["enseignant"], l["ia"])]
    par_copie, incompletes = {}, set()
    for l in lignes:
        if l["ia"] is None:
            incompletes.add(l["copie"])
        else:
            c = par_copie.setdefault(l["copie"], [0.0, 0.0, 0.0])
            c[0] += sum(l["enseignant"]); c[1] += sum(l["ia"]); c[2] += l["max"]
    copies = [tuple(v) for k, v in par_copie.items() if k not in incompletes]
    par_question = {}
    for q in sorted({l["question"] for l in ok}):
        par_question[q] = stats([(sum(l["enseignant"]), sum(l["ia"]), l["max"]) for l in ok if l["question"] == q], tolerance)
    return {"reponses": stats(reponses, tolerance), "criteres": stats(criteres, tolerance), "copies": stats(copies, tolerance),
            "par_question": par_question, "copies_incompletes": len(incompletes)}


# ───────────────────────── Rapport ─────────────────────────

def construire_rapport(jeu, lignes, interrompu=None, tolerance=0.5, moteur=None):
    echecs = [{"id": l["id"], "erreur": l["erreur"]} for l in lignes if l["ia"] is None]
    return {"date": datetime.now().isoformat(timespec="seconds"), "jeu": {k: jeu.get("meta", {}).get(k) for k in ("nom", "nature")},
            "version_prompt": ia_service.version_prompt(), "moteur": moteur, "modeles": sorted({l["modele"] for l in lignes if l["modele"]}),
            "tolerance": tolerance, "n_reponses": len(lignes), "appels_evites": sum(1 for l in lignes if l["ia"] is not None and not l["appel"]),
            "relances": sum(max(0, l["tentatives"] - 1) for l in lignes if l["ia"] is not None), "echecs": echecs, "interrompu": interrompu,
            "confiance_moyenne": _arrondi(_moyenne([l["confiance"] for l in lignes if l["confiance"] is not None]), 1) if any(l["confiance"] is not None for l in lignes) else None,
            "metriques": metriques(lignes, tolerance),
            "lignes": [{k: l[k] for k in ("id", "copie", "question", "enseignant", "ia", "max", "tentatives", "confiance", "erreur")} for l in lignes]}


def enregistrer_rapport(rapport, dossier):
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    chemin = dossier / f"{datetime.now():%Y%m%d-%H%M%S}_{rapport['version_prompt']}.json"
    chemin.write_text(json.dumps(rapport, ensure_ascii=False, indent=1), encoding="utf-8")
    return chemin


def _f(x, pct=False):
    return "—" if x is None else (f"{100 * x:.0f} %" if pct else f"{x:g}")


def texte_rapport(r):
    g = r["metriques"]["reponses"]
    lignes = [f"Jeu : {r['jeu'].get('nom')} ({r['jeu'].get('nature')}) · version des prompts {r['version_prompt']} · moteur {r.get('moteur')} · modèles {', '.join(r['modeles']) or '—'}",
              f"{r['n_reponses']} réponses ({r['appels_evites']} vides : sans appel IA) · {r['relances']} relance(s) · {len(r['echecs'])} échec(s) · confiance moyenne {_f(r['confiance_moyenne'])}"]
    if r["interrompu"]:
        lignes.append(f"⚠ Rejeu INTERROMPU : {r['interrompu']}")
    if g["n"]:
        lignes += [f"\nRéponses (n = {g['n']}) : écart moyen {_f(g['mae'])} pt ({_f(g['mae_pct_bareme'])} % du barème) · biais {g['biais']:+g} pt · écart max {_f(g['ecart_max'])} pt",
                   f"  corrélation Pearson {_f(g['pearson'])} · Spearman {_f(g['spearman'])} · accord exact {_f(g['accord_exact'], True)} · à ±{r['tolerance']:g} pt {_f(g['accord_tolerance'], True)}"
                   f" · surnotées {_f(g['surnotees'], True)} · sous-notées {_f(g['sous_notees'], True)}"]
        c, k = r["metriques"]["copies"], r["metriques"]["criteres"]
        if k["n"]:
            lignes.append(f"Critères (n = {k['n']}) : écart moyen {_f(k['mae'])} pt · accord exact {_f(k['accord_exact'], True)}")
        if c["n"] >= 2:
            lignes.append(f"Copies (n = {c['n']}) : écart moyen {_f(c['mae'])} pt · Pearson {_f(c['pearson'])} · Spearman {_f(c['spearman'])}")
        for q, s in r["metriques"]["par_question"].items():
            lignes.append(f"  {q} : écart moyen {_f(s['mae'])} pt · biais {s['biais']:+g} · accord à ±{r['tolerance']:g} pt {_f(s['accord_tolerance'], True)}")
    for e in r["echecs"]:
        lignes.append(f"  ✗ {e['id']} : {e['erreur']}")
    return "\n".join(lignes)


def comparer(ancien, nouveau):
    """Écarts entre deux rapports (même jeu) : pour mesurer l'effet d'un changement de prompt ou de modèle."""
    a, b = ancien["metriques"]["reponses"], nouveau["metriques"]["reponses"]
    out = [f"Version des prompts : {ancien['version_prompt']} → {nouveau['version_prompt']}"]
    if ancien["jeu"].get("nom") != nouveau["jeu"].get("nom") or ancien["n_reponses"] != nouveau["n_reponses"]:
        out.append("⚠ Jeux ou tailles différents : comparaison peu fiable.")
    for cle, nom, meilleur in (("mae", "écart moyen (pt)", "bas"), ("biais", "biais (pt)", "zero"), ("pearson", "Pearson", "haut"),
                               ("spearman", "Spearman", "haut"), ("accord_tolerance", "accord à la tolérance", "haut"), ("surnotees", "surnotées", "bas")):
        x, y = a.get(cle), b.get(cle)
        out.append(f"  {nom} : {_f(x)} → {_f(y)}" + ("" if x is None or y is None else f" ({y - x:+.3f})"))
    return "\n".join(out)
