import copy
import json
import re
from pathlib import Path

import pytest

from app import app
from services import evaluation_ia as ev, ia_llm, ia_service, maths

JEU = Path(__file__).resolve().parent.parent / "evaluation" / "jeu_synthetique.json"


@pytest.fixture(autouse=True)
def contexte():
    with app.app_context():
        yield


@pytest.fixture
def jeu():
    return ev.charger_jeu(JEU)


def _rep(points, confiance):
    data = {"criteres": [{"id": i, "commentaire": "ok", "points": p} for i, p in enumerate(points, 1)], "justification": "j", "confiance": confiance}
    return data, json.dumps(data), "m-test"


def _oracle(jeu):
    """LLM factice parfait : renvoie les notes de l'enseignant, retrouvées par l'énoncé et la réponse."""
    def fake(prompt, max_tokens=None, system=None):
        m = re.search(r"<reponse>\n?(.*)\n?</reponse>", prompt, re.S)
        corps = m.group(1).strip() if m else ""
        for r in jeu["reponses"]:
            if not ia_service.est_vide(r["texte"]) and ia_service._n(maths.normaliser(r["texte"])).strip() == corps:
                return _rep(r["enseignant"], 90)
        raise AssertionError("réponse introuvable")
    return fake


def _brancher(monkeypatch, fake):
    monkeypatch.setattr(ia_llm, "complete_json", lambda prompt, max_tokens=None, system=None: fake(prompt, max_tokens, system))


def test_jeu_fourni_valide(jeu):
    assert len(jeu["reponses"]) == 30 and len({r["copie"] for r in jeu["reponses"]}) == 10
    assert jeu["meta"]["nature"] == "synthetique"


def test_validation_refuse_les_notes_hors_bareme(jeu):
    j = copy.deepcopy(jeu)
    j["reponses"][0]["enseignant"][0] = 99
    with pytest.raises(ValueError):
        ev.valider_jeu(j)
    j = copy.deepcopy(jeu)
    j["reponses"][1]["id"] = j["reponses"][0]["id"]
    with pytest.raises(ValueError):
        ev.valider_jeu(j)


def test_metriques_valeurs_connues():
    assert ev.pearson([1, 2, 3], [2, 4, 6]) == pytest.approx(1)
    assert ev.pearson([1, 1, 1], [1, 2, 3]) is None
    assert ev.spearman([1, 2, 3], [1, 10, 100]) == pytest.approx(1)
    assert ev.spearman([1, 1, 2, 3], [1, 2, 3, 4]) == pytest.approx(0.9486833, abs=1e-6)   # rangs moyens en cas d'égalité
    s = ev.stats([(2, 3, 4), (2, 1, 4)], 0.5)
    assert s["mae"] == 1 and s["biais"] == 0 and s["accord_tolerance"] == 0


def test_rejeu_oracle_accord_parfait(jeu, monkeypatch):
    _brancher(monkeypatch, _oracle(jeu))
    lignes, interrompu = ev.rejouer(jeu)
    assert interrompu is None and all(l["ia"] is not None for l in lignes)
    r = ev.construire_rapport(jeu, lignes)
    g = r["metriques"]["reponses"]
    assert g["mae"] == 0 and g["pearson"] == 1 and r["metriques"]["copies"]["mae"] == 0
    assert "texte" not in json.dumps(r["lignes"]) and r["appels_evites"] >= 1


def test_rejeu_toujours_max_biais_positif(jeu, monkeypatch):
    mx = {q["id"]: [c["points"] for c in q["criteres"]] for q in jeu["questions"]}
    qs = {q["enonce"]: q["id"] for q in jeu["questions"]}

    def fake(prompt, max_tokens=None, system=None):
        qid = next(i for e, i in qs.items() if e in prompt)
        return _rep(mx[qid], 99)
    _brancher(monkeypatch, fake)
    r = ev.construire_rapport(jeu, ev.rejouer(jeu)[0])
    assert r["metriques"]["reponses"]["biais"] > 0 and r["metriques"]["reponses"]["surnotees"] > 0


def test_rejeu_toujours_invalide_compte_les_echecs(jeu, monkeypatch):
    _brancher(monkeypatch, lambda p, m, s: ({"oops": 1}, "{}", "m"))
    lignes, _ = ev.rejouer(jeu)
    r = ev.construire_rapport(jeu, lignes)
    nonvides = sum(1 for x in jeu["reponses"] if not ia_service.est_vide(x["texte"]))
    assert len(r["echecs"]) == nonvides and r["metriques"]["copies_incompletes"] > 0


def test_reponse_vide_sans_appel(jeu, monkeypatch):
    appels = []
    _brancher(monkeypatch, lambda p, m, s: appels.append(1) or ({}, "{}", "m"))
    vide = [r for r in jeu["reponses"] if ia_service.est_vide(r["texte"])]
    j = dict(jeu, reponses=vide)
    lignes, _ = ev.rejouer(j)
    assert not appels and all(l["ia"] and sum(l["ia"]) == 0 for l in lignes)


def test_rapport_enregistre(jeu, tmp_path):
    r = ev.construire_rapport(jeu, [])
    chemin = ev.enregistrer_rapport(r, tmp_path)
    assert r["version_prompt"] in chemin.name and json.loads(chemin.read_text(encoding="utf-8"))["n_reponses"] == 0


def test_cli_sans_cle(monkeypatch):
    monkeypatch.setattr(ia_llm, "disponible", lambda: False)
    res = app.test_cli_runner().invoke(args=["evaluer-ia", str(JEU)])
    assert res.exit_code == 1 and "clé" in res.output
