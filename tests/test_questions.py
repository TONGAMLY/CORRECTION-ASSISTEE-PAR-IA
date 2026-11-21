"""Détection des questions d'une épreuve et barème manuel (SQLite temporaire)."""
import io

import pytest

import db
from app import app
from models import bareme, utilisateur
from models.cours import Cours
from models.examen import Examen
from models.type_examen import TypeExamen
from services import auth_service, subject_parser

TEXTE = """Examen de Python
Exercice 1 : Bases (6 points)
Question 1 (2 pts) : Définir une variable.
Question 2. Expliquer la différence entre liste et tuple, avec un exemple. (4 points)
Exercice 2 : Choix
1) Quel est le résultat ?
A. un
B. deux
(1,5 pt)
2) Observer la figure ci-dessous et commenter. 3 pts"""


def _flat(exos):
    return [q for e in exos for q in e["questions"]]


def test_parser_detects_exercises_questions_points_and_types():
    exos = subject_parser.parse([{"texte": TEXTE, "confiance": None}])
    assert [(e["n"], e["titre"], e["points"]) for e in exos] == [(1, "Exercice 1 : Bases", 6.0), (2, "Exercice 2 : Choix", None)]
    qs = _flat(exos)
    assert [(q["n"], q["ref"], q["type"], q["pts"]) for q in qs] == [(1, "1", "COURTE", 2.0), (2, "2", "OUVERTE", 4.0),
                                                                    (3, "1", "QCM", 1.5), (4, "2", "OUVERTE", 3.0)]
    assert qs[0]["enonce"] == "Définir une variable." and "(2" not in qs[0]["enonce"]
    assert qs[3]["lecture"] == "À vérifier" and qs[0]["lecture"] == "Fiable"


def test_parser_never_mixes_questions_of_two_exercises():
    """La numérotation repart à 1 dans chaque exercice : « 1. » du 2e exercice n'est pas collé à la dernière question du 1er."""
    txt = """Exercice 1
1. Définir un neurone artificiel.
2. Quel est le rôle des poids ?
3. Citer deux fonctions d'activation.
Page 1/2
EXERCICE II (8 points)
Soit le jeu de données suivant : x = 3, 5, 10.
1. Normaliser x par la méthode min-max.
2) Donner le nombre de paramètres.
a) Couche cachée
b) Sortie
Partie A : théorie
1.1 Montrer que f est dérivable.
1.2 Calculer f'(x).
Partie B
1. Conclure.
Bonne chance"""
    exos = subject_parser.parse([{"texte": txt, "confiance": None}])
    assert [(e["titre"], [q["ref"] for q in e["questions"]]) for e in exos] == [
        ("Exercice 1", ["1", "2", "3"]), ("Exercice II", ["1", "2"]),
        ("Exercice II – Partie A : théorie", ["1.1", "1.2"]), ("Exercice II – Partie B", ["1"])]
    assert exos[1]["points"] == 8.0 and "jeu de données" in exos[1]["intro"]
    assert "Page 1/2" not in exos[0]["questions"][2]["enonce"] and "Bonne chance" not in exos[3]["questions"][0]["enonce"]
    assert "a) Couche cachée" in exos[1]["questions"][1]["enonce"] and exos[1]["questions"][1]["type"] != "QCM"
    assert [q["n"] for q in _flat(exos)] == [1, 2, 3, 4, 5, 6, 7, 8]            # rang global continu


def test_parser_ignores_out_of_sequence_numbers_and_questions_without_exercise_header():
    exos = subject_parser.parse([{"texte": "1. Définir X.\nIl faut 2 réponses : 5. cas particulier\n2. Citer Y.", "confiance": None}])
    assert len(exos) == 1 and exos[0]["titre"] == "Exercice 1" and [q["ref"] for q in exos[0]["questions"]] == ["1", "2"]
    assert "5. cas particulier" in exos[0]["questions"][0]["enonce"]


def test_parser_detects_roman_headings_checkbox_qcm_and_shared_points():
    """« I. QCM (15 pts) » puis « II EXERCICE DE COMPREHENSION - 5 POINTS » : deux parties, QCM à cases « [ ] a) », points répartis."""
    txt = """Nom de l'étudiant : ____
I. QCM (15 pts)   Bonne réponse = 1,5pts Aucune réponse = 0pt Mauvaise réponse = -1pt
1. Quelle est la différence entre XHTML et HTML5 ?
[ ] a) XHTML est plus récent.
[ ] b) HTML5 est plus strict.
[ ] c) HTML5 introduit de nouvelles balises sémantiques (<header>, <section>, etc.) et des APIs
pour des fonctionnalités avancées.
[ ] d) XHTML gère la vidéo.
Page 1 sur 3
2. Que fait querySelector ?
[ ] a) Tous les éléments
[ ] b) Le premier
[ ] c) Par id
II EXERCICE DE COMPREHENSION - 5 POINTS
Instructions : Lisez le code et répondez.
let compteur = 0;
1. Que se passe-t-il au chargement ?
2. À quoi sert compteur ?"""
    exos = subject_parser.parse([{"texte": txt, "confiance": None}])
    assert [(e["titre"], e["points"], [q["ref"] for q in e["questions"]]) for e in exos] == [
        ("Partie I : QCM", 15.0, ["1", "2"]), ("Partie II : EXERCICE DE COMPREHENSION", 5.0, ["1", "2"])]
    assert [q["type"] for q in exos[0]["questions"]] == ["QCM", "QCM"]
    assert [q["pts"] for q in _flat(exos)] == [15.0 / 2, 15.0 / 2, 2.5, 2.5]      # total connu, aucune question chiffrée : réparti
    assert "let compteur" in exos[1]["intro"] and "Instructions" in exos[1]["intro"]
    # un « I » ou un « X » de phrase n'ouvre pas de partie
    assert len(subject_parser.parse([{"texte": "Exercice 1\n1. Montrer que X est borné.\nX est aléatoire.\nI think so.\n2. Citer.", "confiance": None}])) == 1


def test_parser_low_ocr_confidence_flags_and_no_question():
    qs = _flat(subject_parser.parse([{"texte": "Question 1 : Citer trois langages de programmation.", "confiance": 40}], seuil=65))
    assert qs[0]["lecture"] == "À vérifier"
    assert subject_parser.parse([{"texte": "Aucun sujet ici", "confiance": None}]) == []


@pytest.fixture(scope="module")
def ctx():
    with app.app_context():
        s = db.get_session()
        c, t = Cours(code="QS101", intitule="Questions"), TypeExamen(libelle="TypeQs", actif=True)
        s.add_all([c, t])
        s.flush()
        assert auth_service.create_user("Prof", "Qs", "prof_qs@t.cm", "enseignant", "MotDePasse123", cours_ids=[c.id])[0]
        out = {"cours": c.id, "type": t.id, "prof": utilisateur.get_by_email("prof_qs@t.cm").id}
        db.commit()
    return out


def cl(ctx):
    c = app.test_client()
    with c.session_transaction() as s:
        s["user"] = dict(id=ctx["prof"], nom="X", court="X", initials="X", email="x@t.cm", role="enseignant", rattachement="")
    return c


def new_exam(ctx):
    with app.app_context():
        e = Examen(cours_id=ctx["cours"], enseignant_id=ctx["prof"], type_examen_id=ctx["type"], titre="Qs", note_sur=20)
        db.get_session().add(e)
        db.get_session().flush()
        i = e.id
        db.commit()
    return i


def questions(ex):
    with app.app_context():
        return [(q.numero, q.enonce, q.type, q.a_verifier) for q in bareme.list_questions(ex)]


def test_manual_question_and_criteria_flow(ctx):
    ex, c = new_exam(ctx), cl(ctx)
    c.post(f"/enseignant/examens/{ex}/questions")
    with app.app_context():
        qid = bareme.list_questions(ex)[0].id
    r = c.post(f"/enseignant/examens/{ex}/questions/{qid}", data={"enonce": "Définir un algorithme", "type": "Réponse courte", "pts": "4", "n": 1})
    assert r.status_code == 302 and questions(ex) == [(1, "Définir un algorithme", "COURTE", False)]
    with app.app_context():
        cr = bareme.criteres_by_question(ex)[qid]
        assert len(cr) == 1 and float(cr[0].points) == 4.0
        cid = cr[0].id
    c.post(f"/enseignant/examens/{ex}/questions/{qid}/criteres/{cid}", data={"libelle": "Définition", "points": "2,5", "n": 1})
    c.post(f"/enseignant/examens/{ex}/questions/{qid}/criteres", data={"libelle": "Exemple", "points": "1.5", "n": 1})
    c.post(f"/enseignant/examens/{ex}/questions/{qid}/criteres", data={"libelle": "Zéro", "points": "0", "n": 1})     # refusé
    html = c.get(f"/enseignant/examens/{ex}?onglet=questions").get_data(as_text=True)
    assert "Définition" in html and "Exemple" in html and "Zéro" not in html and "4 points" in html
    c.post(f"/enseignant/examens/{ex}/questions/{qid}/criteres/{cid}/supprimer", data={"n": 1})
    with app.app_context():
        assert [x.libelle for x in bareme.criteres_by_question(ex)[qid]] == ["Exemple"]


def test_delete_question_renumbers_and_empty_statement_refused(ctx):
    ex, c = new_exam(ctx), cl(ctx)
    for _ in range(3):
        c.post(f"/enseignant/examens/{ex}/questions")
    with app.app_context():
        ids = [q.id for q in bareme.list_questions(ex)]
    c.post(f"/enseignant/examens/{ex}/questions/{ids[0]}", data={"enonce": "   ", "type": "Ouverte"})
    assert questions(ex)[0][3] is True                      # toujours « à vérifier » : rien n'a été enregistré
    c.post(f"/enseignant/examens/{ex}/questions/{ids[1]}/supprimer")
    assert [q[0] for q in questions(ex)] == [1, 2]


def test_import_questions_from_analysis_cache(ctx):
    """On pose l'analyse en cache (sans OCR) puis on valide l'import : exercices et questions sont créés ensemble."""
    import json
    import os
    ex, c = new_exam(ctx), cl(ctx)
    rel = f"epreuves/test_{ex}.pdf"
    path = os.path.join(app.config["UPLOAD_DIR"], rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "wb").write(b"%PDF-1.4\n")
    with app.app_context():
        e = db.get_session().get(Examen, ex)
        e.chemin_epreuve = rel
        db.commit()
    exos = subject_parser.parse([{"texte": TEXTE, "confiance": None}])
    open(path + ".analyse.json", "w", encoding="utf-8").write(json.dumps(
        {"fichier": "x", "infos": "", "source": "TEXTE", "erreur": None, "exercices": exos, "questions": _flat(exos)}))
    html = c.get(f"/enseignant/examens/{ex}/importer-epreuve").get_data(as_text=True)
    assert "2 exercice(s) · 4 question(s)" in html and "Exercice 2 : Choix" in html
    form = {"mode": "remplacer", "garder_present": "1", "garder": ["1", "2", "4"], "debut_1": "1", "debut_3": "1",
            "ex_titre_1": "Exercice 1 : Bases", "ex_pts_1": "6", "ex_intro_1": "Contexte commun", "ex_titre_3": "Exercice 2 : Choix"}
    for q in _flat(exos):
        form[f"enonce_{q['n']}"], form[f"type_{q['n']}"], form[f"pts_{q['n']}"], form[f"ref_{q['n']}"] = q["enonce"], q["type"], str(q["pts"]), q["ref"]
    form["enonce_2"] = "Énoncé corrigé par l'enseignant"
    c.post(f"/enseignant/examens/{ex}/importer-epreuve/valider", data=form)
    qs = questions(ex)
    assert [q[0] for q in qs] == [1, 2, 3] and qs[1][1] == "Énoncé corrigé par l'enseignant" and qs[2][3] is True
    with app.app_context():
        assert sum(float(x.points) for cs in bareme.criteres_by_question(ex).values() for x in cs) == 9.0
        e1, e2 = bareme.list_exercices(ex)
        assert (e1.titre, float(e1.points), e1.consigne, e2.titre) == ("Exercice 1 : Bases", 6.0, "Contexte commun", "Exercice 2 : Choix")
        assert [q.reference for q in bareme.questions_of(e1.id)] == ["1", "2"] and [q.reference for q in bareme.questions_of(e2.id)] == ["2"]


def test_exercises_management_flow(ctx):
    """Ajouter/déplacer/supprimer exercices et questions ; numérotation globale toujours 1..n dans l'ordre du sujet."""
    from services import question_service
    ex, c = new_exam(ctx), cl(ctx)
    c.post(f"/enseignant/examens/{ex}/questions")                          # crée « Exercice 1 » + sa question 1
    c.post(f"/enseignant/examens/{ex}/exercices", data={"titre": "Partie théorique"})
    with app.app_context():
        e1, e2 = bareme.list_exercices(ex)
    assert (e1.titre, e2.titre) == ("Exercice 1", "Partie théorique")
    c.post(f"/enseignant/examens/{ex}/questions", data={"exercice_id": e2.id})
    c.post(f"/enseignant/examens/{ex}/questions", data={"exercice_id": e1.id})   # s'insère à la fin de l'exercice 1
    with app.app_context():
        groups = question_service.structure(ex)
        assert [[q["ref"] for q in g["questions"]] for g in groups] == [["1", "2"], ["1"]]
        assert [q["n"] for g in groups for q in g["questions"]] == [1, 2, 3]
        moved = groups[0]["questions"][0]["id"]
    c.post(f"/enseignant/examens/{ex}/questions/{moved}", data={"enonce": "Déplacée", "type": "Ouverte", "ref": "7", "exercice_id": e2.id})
    with app.app_context():
        groups = question_service.structure(ex)
        assert [[q["enonce"][:8] for q in g["questions"]] for g in groups][1][-1] == "Déplacée"
        assert [q["n"] for g in groups for q in g["questions"]] == [1, 2, 3]
        assert groups[1]["questions"][-1]["ref"] == "7"
    r = c.post(f"/enseignant/examens/{ex}/exercices/{e1.id}", data={"titre": "Exercice A", "consigne": "Données communes", "points": "5"})
    assert r.status_code == 302
    html = c.get(f"/enseignant/examens/{ex}?onglet=questions&ex={e1.id}").get_data(as_text=True)
    assert "Exercice A" in html and "Données communes" in html and "Barème annoncé" in html
    with app.app_context():
        pb = " ".join(question_service.completeness(ex, 20)["problemes"])
    assert "Exercice A" in pb and "barème annoncé" in pb                    # 5 annoncé ≠ 0 saisi
    c.post(f"/enseignant/examens/{ex}/exercices/{e2.id}/supprimer")
    with app.app_context():
        assert [e.titre for e in bareme.list_exercices(ex)] == ["Exercice A"]
        assert [q.numero for q in bareme.list_questions(ex)] == [1]
        pb = " ".join(question_service.completeness(ex, 20)["problemes"])
    assert "Exercice A" in pb


def test_pdf_with_native_text_is_read():
    fitz = pytest.importorskip("fitz")
    from services import ocr_service
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Question 1 (3 pts) : Definir une variable dans le langage Python.")
    path = io.BytesIO(doc.tobytes())
    import tempfile, os
    f = tempfile.NamedTemporaryFile(suffix=".pdf", delete=False)
    f.write(path.getvalue()); f.close()
    with app.app_context():
        pages = ocr_service.read_pdf(f.name)
    os.unlink(f.name)
    qs = _flat(subject_parser.parse(pages))      # parse() renvoie des exercices
    assert pages[0]["source"] == "TEXTE" and qs[0]["pts"] == 3.0


def test_exam_complete_only_when_everything_is_filled_and_import_is_blocked_otherwise(ctx):
    from services import question_service
    ex, c = new_exam(ctx), cl(ctx)
    pdf = (io.BytesIO(b"%PDF-1.4\n"), "a.pdf")
    def complet():
        with app.app_context():
            return question_service.completeness(ex, 20)
    assert not complet()["complet"]                                   # aucune question
    r = c.post("/enseignant/importer", data={"examen": ex, "fichiers": [pdf]}, content_type="multipart/form-data", follow_redirects=True)
    assert "pas complet" in r.get_data(as_text=True)
    c.post(f"/enseignant/examens/{ex}/questions")
    with app.app_context():
        qid = bareme.list_questions(ex)[0].id
    c.post(f"/enseignant/examens/{ex}/questions/{qid}", data={"enonce": "Définir X", "type": "Ouverte", "pts": "20"})
    assert any("corrigé" in p for p in complet()["problemes"])        # corrigé manquant
    c.post(f"/enseignant/examens/{ex}/questions/{qid}", data={"enonce": "Définir X", "type": "Ouverte", "attendu": "X est ...", "cles": "a, b", "consignes": ""})
    assert complet() == {"complet": True, "problemes": []}
    html = c.get(f"/enseignant/examens/{ex}?onglet=questions").get_data(as_text=True)
    assert "Complète" in html and "X est ..." in html
    c.post(f"/enseignant/examens/{ex}/questions/{qid}/criteres", data={"libelle": "Bonus", "points": "1", "n": 1})
    assert "total du barème" in " ".join(complet()["problemes"]).lower()   # 21 ≠ 20
