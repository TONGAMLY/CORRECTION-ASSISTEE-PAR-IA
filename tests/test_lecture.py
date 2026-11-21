"""Lecture des copies : segmentation par question, anonymat des images, correction du texte OCR."""
import io

import pytest

import db
from app import app
from models import copie as copie_m, lecture, utilisateur
from models.correction import CorrigeReference, CritereBareme, Exercice, Question
from models.cours import Cours
from models.examen import Examen
from models.type_examen import TypeExamen
from services import auth_service, ocr_service
from services.segmentation import segment


def L(t, c=80, p=1, y=0):
    return {"texte": t, "conf": c, "n": len(t.split()), "x": 50, "y": y, "w": 800, "h": 30, "page": p}


def test_segmentation_markers_order_and_confidence():
    lines = [L("Nom: Dupont Jean", 90, y=10), L("Question 1 : une variable stocke", 70, y=100), L("une valeur en memoire", 60, y=140),
             L("2) liste modifiable", 50, y=200), L("tuple non", 40, y=240), L("Q3", 80, 2, y=50), L("resultat 12", 85, 2, y=90)]
    r = segment(lines, [1, 2, 3, 4])
    assert sorted(r) == [1, 2, 3]                                     # la question 4 n'a pas de repère
    assert r[1]["texte"] == "une variable stocke\nune valeur en memoire" and r[1]["confiance"] == 66.0
    assert r[3]["page"] == 2 and r[3]["texte"] == "resultat 12" and r[1]["zone"] == (50, 100, 800, 70)


def test_segmentation_ignores_unknown_numbers_and_backward_bare_numbers():
    r = segment([L("Question 1 : a"), L("12. une date"), L("Question 9 : hors examen"), L("1. repris"), L("2. b")], [1, 2])
    assert sorted(r) == [1, 2] and "12. une date" in r[1]["texte"] and "hors examen" in r[1]["texte"]


STRUCT = [{"n": 1, "questions": [{"numero": 1, "ref": "1"}, {"numero": 2, "ref": "2"}, {"numero": 3, "ref": "3"}]},
          {"n": 2, "questions": [{"numero": 4, "ref": "1"}, {"numero": 5, "ref": "2"}]},
          {"n": 3, "questions": [{"numero": 6, "ref": "1.1"}, {"numero": 7, "ref": "1.2"}]}]


def test_segmentation_restarted_numbering_follows_exercises():
    avec_titres = [L("Exercice 1"), L("1. un neurone"), L("suite"), L("2. les poids"), L("3. sigmoide"), L("Exercice 2"), L("1. min max"),
                   L("2) 19 params"), L("Exercice 3"), L("1.1 derivable"), L("1.2 f prime")]
    r = segment(avec_titres, STRUCT)
    assert {n: v["texte"] for n, v in r.items()} == {1: "un neurone\nsuite", 2: "les poids", 3: "sigmoide", 4: "min max", 5: "19 params",
                                                      6: "derivable", 7: "f prime"}
    sans_titres = [L("1. un neurone"), L("2. les poids"), L("3. sigmoide"), L("1. min max"), L("2. 19 params"), L("1.1 derivable"), L("1.2 f prime")]
    assert {n: v["texte"] for n, v in segment(sans_titres, STRUCT).items()}[4] == "min max"            # « 1. » rouvre l'exercice suivant
    continue_ = [L("1. a"), L("2. b"), L("3. c"), L("4. d"), L("5. e")]
    assert sorted(segment(continue_, STRUCT)) == [1, 2, 3, 4, 5]                                      # numérotation continue acceptée


def test_gemini_prompt_groups_questions_by_exercise():
    from services import gemini_ocr
    p = gemini_ocr.prompt_reponses([(1, "Définir", "1", 1, "Exercice 1 : Bases", "Contexte A"), (2, "Citer", "2", 1, "Exercice 1 : Bases", "Contexte A"),
                                    (3, "Normaliser", "1", 2, "Exercice 2", "")])
    assert p.index("Exercice 1 : Bases") < p.index("[id 1]") < p.index("[id 3]") and "Contexte A" in p and "[id 3] question 1 de l'exercice 2" in p
    assert "REPART À 1" in p


def _http_error(code, message):
    import io as _io
    import json as _json
    import urllib.error
    return urllib.error.HTTPError("https://x", code, "err", {}, _io.BytesIO(_json.dumps({"error": {"message": message}}).encode()))


def _fake_net(monkeypatch, behaviours):
    """behaviours : {modèle: réponse (dict) ou exception}. Retourne la liste des modèles appelés."""
    import io as _io
    import json as _json
    import urllib.request
    from services import gemini_ocr
    called = []
    class R(_io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False
    def fake(req, timeout=0):
        model = req.full_url.split("/models/")[1].split(":")[0]
        called.append(model)
        b = behaviours[model]
        if isinstance(b, Exception):
            raise b
        return R(_json.dumps(b).encode())
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    monkeypatch.setattr(gemini_ocr, "_good_model", {})
    monkeypatch.setattr(gemini_ocr.time, "sleep", lambda s: None)
    monkeypatch.setitem(app.config, "GEMINI_API_KEY", "k")
    monkeypatch.setitem(app.config, "GEMINI_MODEL", "gemini-2.5-flash")
    monkeypatch.setitem(app.config, "GEMINI_FALLBACK", True)
    monkeypatch.setitem(app.config, "GEMINI_RETRIES", 3)
    return called


def test_gemini_unavailable_model_falls_back_to_next_and_remembers_it(monkeypatch):
    from services import gemini_ocr
    ok = {"candidates": [{"content": {"parts": [{"text": "{}"}]}}]}
    called = _fake_net(monkeypatch, {"gemini-2.5-flash": _http_error(404, "models/gemini-2.5-flash is not found"), "gemini-3.8-flash": ok})
    with app.app_context():
        assert gemini_ocr._call({"generationConfig": {"temperature": 0}}) == ok
        gemini_ocr._call({"generationConfig": {"temperature": 0}})
    assert called == ["gemini-2.5-flash", "gemini-3.8-flash", "gemini-3.8-flash"]       # le 2e appel va direct au bon modèle


def test_gemini_overloaded_503_switches_model_then_explains(monkeypatch):
    from services import gemini_ocr
    ok = {"candidates": [{"content": {"parts": [{"text": "{}"}]}}]}
    with app.app_context():
        called = _fake_net(monkeypatch, {"gemini-2.5-flash": _http_error(503, "The model is overloaded."), "gemini-3.8-flash": ok})
        assert gemini_ocr._call({"generationConfig": {}}) == ok
        assert called.count("gemini-2.5-flash") == 4 and called[-1] == "gemini-3.8-flash"        # 4 essais puis changement de modèle
        _fake_net(monkeypatch, {m: _http_error(503, "overloaded") for m in ("gemini-2.5-flash", *gemini_ocr.FALLBACK_MODELS)})
        with pytest.raises(ocr_service.OcrError, match="surchargé"):
            gemini_ocr._call({"generationConfig": {}})
        _fake_net(monkeypatch, {m: _http_error(429, "quota") for m in ("gemini-2.5-flash", *gemini_ocr.FALLBACK_MODELS)})
        with pytest.raises(ocr_service.OcrError, match="Quota Gemini"):
            gemini_ocr._call({"generationConfig": {}})


def test_gemini_default_is_strict_one_model_and_one_retry(monkeypatch):
    """Par défaut : un seul modèle, un seul nouvel essai, et le message nomme le modèle (pour savoir si c'est lui le problème)."""
    from services import gemini_ocr
    with app.app_context():
        called = _fake_net(monkeypatch, {"gemini-2.5-flash": _http_error(503, "overloaded")})
        monkeypatch.setitem(app.config, "GEMINI_FALLBACK", False)
        monkeypatch.setitem(app.config, "GEMINI_RETRIES", 1)
        with pytest.raises(ocr_service.OcrError, match="gemini-2.5-flash"):
            gemini_ocr._call({"generationConfig": {}})
    assert called == ["gemini-2.5-flash", "gemini-2.5-flash"]


def test_gemini_http_errors_give_a_precise_message(monkeypatch):
    from services import gemini_ocr
    with app.app_context():
        _fake_net(monkeypatch, {m: _http_error(404, "gone") for m in ("gemini-2.5-flash", *gemini_ocr.FALLBACK_MODELS)})
        with pytest.raises(ocr_service.OcrError, match="Aucun modèle Gemini disponible"):
            gemini_ocr._call({"generationConfig": {}})
        _fake_net(monkeypatch, {"gemini-2.5-flash": _http_error(403, "API key not valid")})
        with pytest.raises(ocr_service.OcrError, match="clé API"):
            gemini_ocr._call({"generationConfig": {}})
        _fake_net(monkeypatch, {"gemini-2.5-flash": _http_error(400, "Invalid JSON payload received")})
        with pytest.raises(ocr_service.OcrError, match="Invalid JSON payload"):
            gemini_ocr._call({"generationConfig": {}})


def test_gemini_read_copy_accepts_exercise_items_and_legacy_pairs(monkeypatch):
    """read_copy reçoit des éléments à 6 champs (avec exercice) ou des couples (numero, énoncé) : aucun ne doit planter."""
    from services import gemini_ocr
    seen = {}
    def fake(images, prompt, schema):
        seen["prompt"] = prompt
        return {"reponses": [{"numero": 3, "texte": "b1", "confiance": 90, "page": 1, "box_2d": [10, 10, 50, 500]},
                             {"numero": 99, "texte": "hors examen", "confiance": 90, "page": 1, "box_2d": [0, 0, 1, 1]}]}
    monkeypatch.setattr(gemini_ocr, "_generate", fake)
    items = [(1, "A", "1", 1, "Exercice 1", ""), (3, "B", "1", 2, "Exercice 2", "Contexte")]
    r = gemini_ocr.read_copy([None], items)
    assert list(r) == [3] and r[3]["texte"] == "b1" and "Exercice 2" in seen["prompt"]
    assert list(gemini_ocr.read_copy([None], [(3, "B")])) == [3]


@pytest.fixture(scope="module")
def ctx():
    pytest.importorskip("PIL")
    with app.app_context():
        s = db.get_session()
        c, t = Cours(code="LC101", intitule="Lecture"), TypeExamen(libelle="TypeLc", actif=True)
        s.add_all([c, t])
        s.flush()
        assert auth_service.create_user("Prof", "Lc", "prof_lc@t.cm", "enseignant", "MotDePasse123", cours_ids=[c.id])[0]
        assert auth_service.create_user("Autre", "Lc", "autre_lc@t.cm", "enseignant", "MotDePasse123")[0]
        assert auth_service.create_user("Ndzana", "Cedric", "brice_lc@t.cm", "etudiant", "MotDePasse123", matricule="LC-001", cours_ids=[c.id])[0]
        assert auth_service.create_user("Mvondo", "Aline", "sandrine_lc@t.cm", "etudiant", "MotDePasse123", matricule="LC-002", cours_ids=[c.id])[0]
        out = {"etu": utilisateur.get_by_email("brice_lc@t.cm").id, "etu2": utilisateur.get_by_email("sandrine_lc@t.cm").id,
               "cours": c.id, "type": t.id, "prof": utilisateur.get_by_email("prof_lc@t.cm").id,
               "autre": utilisateur.get_by_email("autre_lc@t.cm").id}
        db.commit()
    return out


def cl(uid):
    c = app.test_client()
    with c.session_transaction() as s:
        s["user"] = dict(id=uid, nom="X", court="X", initials="X", email="x@t.cm", role="enseignant", rattachement="")
    return c


def new_exam(ctx, anonyme=False, titre="Lc"):
    with app.app_context():
        e = Examen(cours_id=ctx["cours"], enseignant_id=ctx["prof"], type_examen_id=ctx["type"], titre=titre, anonyme=anonyme, note_sur=20)
        db.get_session().add(e)
        db.get_session().flush()
        for n in (1, 2):
            q = Question(examen_id=e.id, numero=n, enonce=f"Énoncé {n}", type="OUVERTE")
            db.get_session().add(q)
            db.get_session().flush()
            db.get_session().add_all([CritereBareme(question_id=q.id, libelle="Tout", points=10), CorrigeReference(question_id=q.id, reponse_attendue="R")])
        i = e.id
        db.commit()
    return i


def png():
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (800, 1000), "white")
    ImageDraw.Draw(img).rectangle([0, 0, 800, 100], fill="black")      # « nom » dans l'en-tête
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def fake_ocr(monkeypatch):
    monkeypatch.setitem(app.config, "OCR_ENABLED", True)
    monkeypatch.setattr(ocr_service, "read_lines", lambda img: [L("Nom Dupont", 90, y=10), L("Question 1 : la reponse un", 85, y=300),
                                                                   L("Question 2 : reponse floue", 40, y=500)])


def import_one(ctx, ex):
    cl(ctx["prof"]).post("/enseignant/importer", data={"examen": ex, "fichiers": [(io.BytesIO(png()), "scan.png")]}, content_type="multipart/form-data")
    with app.app_context():
        (c,) = copie_m.list_by_exam(ex)
        return c.identifiant_anonyme


def test_import_reads_segments_and_flags_low_confidence(ctx, fake_ocr):
    ex = new_exam(ctx)
    code = import_one(ctx, ex)
    with app.app_context():
        c = copie_m.by_code(code, ctx["prof"])
        assert c.statut == "OCR_TERMINE" and len(copie_m.pages_of(c.id)) == 1
        rows = lecture.reponses_with_questions(c.id)
        assert [(q.numero, r.statut_ocr, r.texte_ocr_original) for r, q in rows] == [(1, "LU", "la reponse un"), (2, "A_VERIFIER", "reponse floue")]
        assert rows[0][0].zone_y == 300 and copie_m.get_lot(c.lot_id).statut == "TERMINE"
    html = cl(ctx["prof"]).get(f"/enseignant/copies/{code}").get_data(as_text=True)
    assert "la reponse un" in html and "Confiance 85" in html
    html2 = cl(ctx["prof"]).get(f"/enseignant/copies/{code}?q=2").get_data(as_text=True)
    assert "reponse floue" in html2 and "Confiance 40" in html2
    st = cl(ctx["prof"]).get(f"/enseignant/lots/{c.lot_id}/statut").get_json()
    assert st["percent"] == 100 and st["statut"] == "TERMINE"


def test_text_correction_keeps_original_and_confirmation_sets_read(ctx, fake_ocr):
    ex = new_exam(ctx)
    code = import_one(ctx, ex)
    with app.app_context():
        c = copie_m.by_code(code, ctx["prof"])
        q2 = [q for r, q in lecture.reponses_with_questions(c.id) if q.numero == 2][0].id
        q1 = [q for r, q in lecture.reponses_with_questions(c.id) if q.numero == 1][0].id
    cl(ctx["prof"]).post(f"/enseignant/copies/{code}/reponses/{q2}", data={"texte": "reponse nette", "n": 2})
    cl(ctx["prof"]).post(f"/enseignant/copies/{code}/reponses/{q1}", data={"texte": "la reponse un", "n": 1})
    with app.app_context():
        r2 = lecture.get_reponse(c.id, q2)
        assert (r2.statut_ocr, r2.texte_corrige, r2.texte_ocr_original) == ("CORRIGE", "reponse nette", "reponse floue")
        assert lecture.get_reponse(c.id, q1).statut_ocr == "LU" and lecture.get_reponse(c.id, q1).texte_corrige is None


def test_anonymous_exam_serves_only_masked_image_and_checks_owner(ctx, fake_ocr):
    ex = new_exam(ctx, anonyme=True)
    code = import_one(ctx, ex)
    with app.app_context():
        c = copie_m.by_code(code, ctx["prof"])
        p = copie_m.pages_of(c.id)[0]
        assert p.image_masquee_chemin and p.image_masquee_chemin != p.image_chemin
    r = cl(ctx["prof"]).get(f"/enseignant/copies/{code}/pages/1")
    assert r.status_code == 200 and r.mimetype == "image/png" and r.headers["Cache-Control"] == "private, no-store"
    from PIL import Image
    img = Image.open(io.BytesIO(r.data)).convert("RGB")
    assert img.getpixel((400, 50)) == (255, 255, 255)                  # l'en-tête noir de l'original est masqué
    assert cl(ctx["autre"]).get(f"/enseignant/copies/{code}/pages/1").status_code == 404
    assert cl(ctx["prof"]).get(f"/enseignant/copies/{code}/pages/9").status_code == 404


def test_ocr_failure_marks_copy_in_error_and_reread_recovers(ctx, monkeypatch):
    ex = new_exam(ctx)
    monkeypatch.setitem(app.config, "OCR_ENABLED", True)
    def boom(img):
        raise ocr_service.OcrError("Tesseract n'est pas installé ou introuvable.")
    monkeypatch.setattr(ocr_service, "read_lines", boom)
    code = import_one(ctx, ex)
    with app.app_context():
        c = copie_m.by_code(code, ctx["prof"])
        assert c.statut == "ERREUR" and "Tesseract" in c.message_erreur and copie_m.get_lot(c.lot_id).statut == "ECHEC"
    monkeypatch.setattr(ocr_service, "read_lines", lambda img: [L("Question 1 : ok", 90, y=100)])
    r = cl(ctx["prof"]).post(f"/enseignant/examens/{ex}/lecture")
    assert r.status_code == 302
    with app.app_context():
        assert copie_m.by_code(code, ctx["prof"]).statut == "OCR_TERMINE"


def test_gemini_parsing_answers_identity_and_engine_choice():
    from services import gemini_ocr
    data = {"reponses": [{"numero": 1, "texte": "une variable", "confiance": 90, "page": 1, "box_2d": [100, 50, 140, 900]},
                         {"numero": 2, "texte": "stocke [?] valeur", "confiance": 85, "page": 9, "box_2d": [150, 50, 190, 700]},
                         {"numero": 3, "texte": "", "confiance": 0, "page": 1, "box_2d": [0, 0, 0, 0]},          # vide : ignorée
                         {"numero": 99, "texte": "hors examen", "confiance": 80, "page": 1, "box_2d": [1, 1, 2, 2]},
                         {"numero": 4, "texte": "sans boîte", "confiance": 80, "page": 1}]}
    r = gemini_ocr.parse_answers(data, {1, 2, 3, 4}, nb_pages=2)
    assert sorted(r) == [1, 2] and r[1]["zone"] == (50, 100, 850, 40) and r[1]["confiance"] == 90.0
    assert r[2]["confiance"] == 40.0 and r[2]["page"] == 2              # [?] plafonne ; page bornée au nombre de pages
    assert gemini_ocr.parse_identity({"nom": " Nkoulou ", "prenom": None, "matricule": "X"}) == {"nom": "Nkoulou", "prenom": "", "matricule": "X"}
    with pytest.raises(ocr_service.OcrError):
        gemini_ocr._extract_json({"promptFeedback": {"blockReason": "SAFETY"}})
    with app.app_context():
        app.config["GEMINI_API_KEY"], app.config["OCR_ENGINE"] = "", "auto"
        assert ocr_service.engine() == "tesseract"
        app.config["GEMINI_API_KEY"] = "cle-de-test"
        assert ocr_service.engine() == "gemini"
        app.config["GEMINI_API_KEY"] = ""


def test_gemini_direct_reading_maps_answers_even_with_other_numbering(ctx, monkeypatch):
    """Gemini rattache les réponses aux questions de l'examen, quelle que soit la numérotation de l'étudiant."""
    from services import gemini_ocr
    monkeypatch.setitem(app.config, "OCR_ENABLED", True)
    monkeypatch.setitem(app.config, "GEMINI_API_KEY", "k")
    monkeypatch.setitem(app.config, "OCR_ENGINE", "gemini")
    seen = {}
    def fake_copy(images, questions):
        seen["q"] = questions
        return {1: {"texte": "reponse A1", "confiance": 90.0, "page": 1, "zone": (50, 200, 800, 100)},
                2: {"texte": "reponse B", "confiance": 30.0, "page": 1, "zone": None}}
    monkeypatch.setattr(gemini_ocr, "read_copy", fake_copy)
    monkeypatch.setattr(gemini_ocr, "read_identity", lambda img: {"nom": "NDZANA", "prenom": "Cedric", "matricule": ""})
    ex = new_exam(ctx)
    code = import_one(ctx, ex)
    assert [q[0] for q in seen["q"]] == [1, 2]
    with app.app_context():
        c = copie_m.by_code(code, ctx["prof"])
        rows = lecture.reponses_with_questions(c.id)
        assert [(q.numero, r.statut_ocr) for r, q in rows] == [(1, "LU"), (2, "A_VERIFIER")]


def test_gemini_failure_falls_back_only_when_configured(monkeypatch):
    from services import gemini_ocr
    monkeypatch.setitem(app.config, "GEMINI_API_KEY", "k")
    monkeypatch.setitem(app.config, "OCR_ENGINE", "gemini")
    def boom(images, questions):
        raise ocr_service.OcrError("Quota Gemini atteint")
    monkeypatch.setattr(gemini_ocr, "read_copy", boom)
    with app.app_context():
        monkeypatch.setitem(app.config, "OCR_FALLBACK", "")
        with pytest.raises(ocr_service.OcrError):
            ocr_service.read_copy([None], [(1, "q")])
        monkeypatch.setitem(app.config, "OCR_FALLBACK", "tesseract")
        assert ocr_service.read_copy([None], [(1, "q")]) is None      # -> chemin Tesseract


def _header_ocr(monkeypatch, header):
    monkeypatch.setitem(app.config, "OCR_ENABLED", True)
    monkeypatch.setattr(ocr_service, "read_lines", lambda img: [L(header, 90, y=10), L("Question 1 : la reponse un", 85, y=300),
                                                                L("Question 2 : reponse deux", 85, y=500)])


def test_import_does_not_identify_the_student(ctx, monkeypatch):
    """L'étudiant n'est plus reconnu à la lecture : le rattachement se fait à la publication (voir test_student)."""
    _header_ocr(monkeypatch, "Nom : NDZANA Prenom : Cedric")
    ex = new_exam(ctx)
    code = import_one(ctx, ex)
    with app.app_context():
        c = copie_m.by_code(code, ctx["prof"])
        assert c.etudiant_id is None and copie_m.correspondance(c.id) is None and c.statut == "OCR_TERMINE"


def test_anonymous_import_writes_no_correspondence_either(ctx, monkeypatch):
    _header_ocr(monkeypatch, "Nom : Mvondo Prenom : Aline")
    ex = new_exam(ctx, anonyme=True)
    code = import_one(ctx, ex)
    with app.app_context():
        c = copie_m.by_code(code, ctx["prof"])
        assert c.etudiant_id is None and copie_m.correspondance(c.id) is None
    html = cl(ctx["prof"]).get(f"/enseignant/examens/{ex}?onglet=copies").get_data(as_text=True)
    assert "Mvondo" not in html


def test_copies_to_validate_can_be_filtered_by_exam(ctx, monkeypatch):
    _header_ocr(monkeypatch, "Nom : Dupont Prenom : Jean")
    e1, e2 = new_exam(ctx, titre="Examen Alpha"), new_exam(ctx, titre="Examen Beta")
    c1, c2 = import_one(ctx, e1), import_one(ctx, e2)
    c = cl(ctx["prof"])
    html = c.get("/enseignant/copies").get_data(as_text=True)
    assert c1 in html and c2 in html and "<th>Examen</th>" in html           # tous les examens, avec la colonne Examen
    html = c.get(f"/enseignant/copies?examen={e1}").get_data(as_text=True)
    assert c1 in html and c2 not in html and "<th>Examen</th>" not in html


def test_two_exercises_with_same_numbering_are_not_mixed(ctx, monkeypatch):
    """Deux exercices dont les questions s'appellent toutes « 1. » et « 2. » : chaque réponse va dans le bon exercice."""
    monkeypatch.setitem(app.config, "OCR_ENABLED", True)
    monkeypatch.setattr(ocr_service, "read_lines", lambda img: [L("Exercice 1", y=100), L("1. reponse a1", y=140), L("2. reponse a2", y=180),
                                                                   L("Exercice 2", y=300), L("1. reponse b1", y=340), L("2. reponse b2", y=380)])
    with app.app_context():
        e = Examen(cours_id=ctx["cours"], enseignant_id=ctx["prof"], type_examen_id=ctx["type"], titre="Deux exos", note_sur=20)
        db.get_session().add(e)
        db.get_session().flush()
        n = 0
        for k in (1, 2):
            exo = Exercice(examen_id=e.id, numero=k, titre=f"Exercice {k}", consigne=f"Contexte {k}")
            db.get_session().add(exo)
            db.get_session().flush()
            for ref in (1, 2):
                n += 1
                q = Question(examen_id=e.id, exercice_id=exo.id, numero=n, reference=str(ref), enonce=f"Énoncé {k}.{ref}", type="OUVERTE")
                db.get_session().add(q)
                db.get_session().flush()
                db.get_session().add_all([CritereBareme(question_id=q.id, libelle="Tout", points=5), CorrigeReference(question_id=q.id, reponse_attendue="R")])
        ex = e.id
        db.commit()
    code = import_one(ctx, ex)
    with app.app_context():
        c = copie_m.by_code(code, ctx["prof"])
        got = {q.numero: r.texte_ocr_original for r, q in lecture.reponses_with_questions(c.id)}
    assert got == {1: "reponse a1", 2: "reponse a2", 3: "reponse b1", 4: "reponse b2"}
    html = cl(ctx["prof"]).get(f"/enseignant/copies/{code}?q=3").get_data(as_text=True)
    assert "Exercice 2" in html and "reponse b1" in html and "Contexte 2" in html


def test_teacher_can_draw_recalibrate_and_clear_the_zone(ctx, fake_ocr):
    ex = new_exam(ctx)
    code = import_one(ctx, ex)
    with app.app_context():
        c = copie_m.by_code(code, ctx["prof"])
        q1 = [q for r, q in lecture.reponses_with_questions(c.id) if q.numero == 1][0].id
    url = f"/enseignant/copies/{code}/reponses/{q1}/zone"
    html = cl(ctx["prof"]).get(f"/enseignant/copies/{code}").get_data(as_text=True)
    assert "zone-draw" in html and url in html
    cl(ctx["prof"]).post(url, data={"x": "100", "y": "250", "w": "600", "h": "80", "page": 1, "n": 1})
    with app.app_context():
        r = lecture.get_reponse(c.id, q1)
        assert (r.zone_x, r.zone_y, r.zone_largeur, r.zone_hauteur) == (100, 250, 600, 80) and r.page_id is not None
    cl(ctx["prof"]).post(url, data={"x": "-50", "y": "900", "w": "2000", "h": "400", "page": 1, "n": 1})   # débordement : ramené dans la page
    with app.app_context():
        r = lecture.get_reponse(c.id, q1)
        assert (r.zone_x, r.zone_y, r.zone_largeur, r.zone_hauteur) == (0, 900, 1000, 100)
    cl(ctx["prof"]).post(url, data={"x": "100", "y": "250", "w": "2", "h": "2", "page": 1, "n": 1})        # trop petite : refusée
    cl(ctx["prof"]).post(url, data={"x": "abc", "y": "250", "w": "600", "h": "80", "page": 1, "n": 1})
    cl(ctx["prof"]).post(url, data={"x": "100", "y": "250", "w": "600", "h": "80", "page": 9, "n": 1})     # page inexistante
    with app.app_context():
        assert lecture.get_reponse(c.id, q1).zone_y == 900
    cl(ctx["prof"]).post(url, data={"action": "recaler", "x": "50", "y": "250", "w": "800", "h": "120", "page": 1, "n": 1})
    cl(ctx["prof"]).post(url, data={"action": "effacer", "page": 1, "n": 1})
    with app.app_context():
        r = lecture.get_reponse(c.id, q1)
        assert r.zone_x is None and r.page_id is None


def test_zone_route_is_closed_to_other_teachers_and_after_publication(ctx, fake_ocr):
    ex = new_exam(ctx)
    code = import_one(ctx, ex)
    with app.app_context():
        c = copie_m.by_code(code, ctx["prof"])
        q1 = [q for r, q in lecture.reponses_with_questions(c.id) if q.numero == 1][0].id
        avant = lecture.get_reponse(c.id, q1).zone_y
    url = f"/enseignant/copies/{code}/reponses/{q1}/zone"
    cl(ctx["autre"]).post(url, data={"x": "100", "y": "10", "w": "600", "h": "80", "page": 1, "n": 1})
    with app.app_context():
        assert lecture.get_reponse(c.id, q1).zone_y == avant
        db.get_session().get(Examen, ex).statut = "PUBLIE"
        db.commit()
    cl(ctx["prof"]).post(url, data={"x": "100", "y": "10", "w": "600", "h": "80", "page": 1, "n": 1})
    with app.app_context():
        assert lecture.get_reponse(c.id, q1).zone_y == avant
