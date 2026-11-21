"""Identification de l'étudiant pendant la correction, publication, et consultation des notes côté étudiant."""
import json
import re
from decimal import Decimal
from pathlib import Path

import pytest

import db
from app import app
from models import copie as copie_m, lecture, notation, resultats, utilisateur
from models.correction import CorrigeReference, CritereBareme, Question
from models.cours import Cours
from models.examen import Examen
from models.type_examen import TypeExamen
from services import auth_service, ia_llm, ia_service, identity, ocr_service, publication_service


@pytest.fixture(scope="module")
def ctx():
    with app.app_context():
        s = db.get_session()
        c, t = Cours(code="ST101", intitule="Étudiants"), TypeExamen(libelle="TypeSt", actif=True)
        s.add_all([c, t])
        s.flush()
        assert auth_service.create_user("Prof", "St", "prof_st@t.cm", "enseignant", "MotDePasse123", cours_ids=[c.id])[0]
        assert auth_service.create_user("Nkoulou", "Brice", "brice_st@t.cm", "etudiant", "MotDePasse123", matricule="ST-001", cours_ids=[c.id])[0]
        assert auth_service.create_user("Tchoumi", "Sandrine", "sandrine_st@t.cm", "etudiant", "MotDePasse123", matricule="ST-002", cours_ids=[c.id])[0]
        out = {"cours": c.id, "type": t.id, "prof": utilisateur.get_by_email("prof_st@t.cm").id,
               "brice": utilisateur.get_by_email("brice_st@t.cm").id, "sandrine": utilisateur.get_by_email("sandrine_st@t.cm").id}
        db.commit()
    return out


def client(uid, role):
    c = app.test_client()
    with c.session_transaction() as s:
        s["user"] = dict(id=uid, nom="X", court="X Y", initials="XY", email="x@t.cm", role=role, rattachement="")
    return c


def new_exam(ctx, anonyme=False):
    with app.app_context():
        e = Examen(cours_id=ctx["cours"], enseignant_id=ctx["prof"], type_examen_id=ctx["type"], titre="Partiel St", anonyme=anonyme,
                   note_sur=20, statut="EN_CORRECTION")
        s = db.get_session()
        s.add(e)
        s.flush()
        e.titre = f"Partiel St {e.id}"          # titre unique : la base est partagée entre les tests du module
        qids = []
        for n in (1, 2):
            q = Question(examen_id=e.id, numero=n, enonce=f"Énoncé {n}", type="OUVERTE")
            s.add(q)
            s.flush()
            s.add_all([CritereBareme(question_id=q.id, libelle="Tout", points=10), CorrigeReference(question_id=q.id, reponse_attendue="R")])
            qids.append(q.id)
        db.commit()
        return e.id, qids


_n = {"i": 0}


def new_copy(ctx, ex, qids, etudiant=None, with_page=False, statut="OCR_TERMINE"):
    with app.app_context():
        _n["i"] += 1
        lot = copie_m.create_lot(ex, ctx["prof"])
        c = copie_m.create_copie(examen_id=ex, lot_id=lot.id, identifiant_anonyme=f"ST-{_n['i']:04d}", chemin_fichier=f"c/st{_n['i']}.pdf",
                                 type_fichier="PDF", statut=statut, etudiant_id=etudiant)
        for qid in qids:
            lecture.add_reponse(c.id, qid, None, None, "une reponse", 90, "LU")
        if with_page:
            from PIL import Image
            rel = f"pages/{ex}/st{_n['i']}.png"
            dest = Path(app.config["UPLOAD_DIR"]) / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (400, 500), "white").save(dest)
            copie_m.add_page(c.id, 1, rel, None, "", None)
        db.commit()
        return c.identifiant_anonyme, c.id


def fake_ident(monkeypatch, nom, prenom, matricule=""):
    monkeypatch.setattr(ocr_service, "read_identity", lambda img: {"nom": nom, "prenom": prenom, "matricule": matricule})


def test_name_and_first_name_are_matched_to_a_student_account(ctx, monkeypatch):
    pytest.importorskip("PIL")
    fake_ident(monkeypatch, "NKOULOU", "brice")
    ex, qids = new_exam(ctx)
    code, cid = new_copy(ctx, ex, qids, with_page=True)
    with app.app_context():
        ok, msg = ia_service.identify_student(cid, ctx["prof"])
        assert ok and "reconnu" in msg and copie_m.get_copie(cid).etudiant_id == ctx["brice"]
        assert copie_m.get_copie(cid).mode_identification == "AUTO"
        assert not ia_service.identify_student(cid)[0]                                       # déjà identifiée


def test_no_certain_match_leaves_the_copy_to_identify_and_hides_names_when_anonymous(ctx, monkeypatch):
    pytest.importorskip("PIL")
    fake_ident(monkeypatch, "Zzyzx", "Quentin")
    ex, qids = new_exam(ctx)
    _, cid = new_copy(ctx, ex, qids, with_page=True)
    ex2, qids2 = new_exam(ctx, anonyme=True)
    _, cid2 = new_copy(ctx, ex2, qids2, with_page=True)
    with app.app_context():
        ok, msg = ia_service.identify_student(cid)
        assert not ok and "Zzyzx" in msg and copie_m.get_copie(cid).etudiant_id is None
        ok, msg = ia_service.identify_student(cid2)
        assert not ok and "Zzyzx" not in msg                                                   # examen anonyme : pas de nom affiché


def test_anonymous_exam_uses_the_correspondence_table(ctx, monkeypatch):
    pytest.importorskip("PIL")
    fake_ident(monkeypatch, "Tchoumi", "Sandrine")
    ex, qids = new_exam(ctx, anonyme=True)
    _, cid = new_copy(ctx, ex, qids, with_page=True)
    with app.app_context():
        assert ia_service.identify_student(cid)[0]
        assert copie_m.get_copie(cid).etudiant_id is None and copie_m.correspondance(cid).etudiant_id == ctx["sandrine"]


def test_ai_correction_does_not_identify_the_student(ctx, monkeypatch):
    pytest.importorskip("PIL")
    fake_ident(monkeypatch, "Nkoulou", "Brice")

    def fake(prompt, max_tokens=None, system=None):
        ids = re.findall(r"- id (\d+) :", prompt)
        data = {"criteres": [{"id": int(i), "points": 5, "commentaire": "ok"} for i in ids], "justification": "j", "confiance": 90}
        return data, json.dumps(data), "m"

    monkeypatch.setattr(ia_llm, "complete_json", fake)
    monkeypatch.setitem(app.config, "GROQ_API_KEY", "k")
    monkeypatch.setitem(app.config, "OCR_ASYNC", False)
    ex, qids = new_exam(ctx)
    _, cid = new_copy(ctx, ex, qids, with_page=True)
    with app.app_context():
        assert ia_service.start_correction(ctx["prof"], ex)[0]
        assert copie_m.get_copie(cid).etudiant_id is None and copie_m.correspondance(cid) is None   # rattachement : à la publication


def test_copy_page_has_no_identify_button_any_more(ctx, monkeypatch):
    pytest.importorskip("PIL")
    fake_ident(monkeypatch, "Nkoulou", "Brice")
    ex, qids = new_exam(ctx)
    code, cid = new_copy(ctx, ex, qids, with_page=True)
    prof = client(ctx["prof"], "enseignant")
    page = prof.get(f"/enseignant/copies/{code}").get_data(as_text=True)
    assert "Reconnaître l'étudiant" not in page
    assert prof.post(f"/enseignant/copies/{code}/identifier").status_code in (404, 405)


def _validated_copy(ctx, ex, qids, student, points=(8, 6), with_page=False):
    code, cid = new_copy(ctx, ex, qids, etudiant=student, statut="VALIDE", with_page=with_page)
    with app.app_context():
        for (r, q), pts in zip(lecture.reponses_with_questions(cid), points):
            crit = notation.criteres_of(q.id)[0]
            n = notation.put_ia_note(r.id, crit.id, None, Decimal(str(pts)), "bien")
            n.points_finaux = Decimal(str(pts))
            n.commentaire_enseignant = "Commentaire prof" if pts == 8 else None
            r.statut_correction, r.valide_par_id = "VALIDEE", ctx["prof"]
            r.date_validation = copie_m.maintenant()
        db.commit()
    return code, cid


def test_results_are_invisible_until_publication_then_visible_only_to_their_owner(ctx):
    ex, qids = new_exam(ctx)
    _validated_copy(ctx, ex, qids, ctx["brice"])
    _validated_copy(ctx, ex, qids, ctx["sandrine"], points=(2, 3))
    brice, sandrine = client(ctx["brice"], "etudiant"), client(ctx["sandrine"], "etudiant")
    assert f"Partiel St {ex}" not in brice.get("/etudiant/").get_data(as_text=True)
    assert brice.get(f"/etudiant/examens/{ex}").status_code == 404
    with app.app_context():
        ok, msg = publication_service.publish(ctx["prof"], ex)
        assert ok, msg
    page = brice.get("/etudiant/").get_data(as_text=True)
    assert f"Partiel St {ex}" in page and "14 / 20" in page
    assert "5 / 20" in sandrine.get("/etudiant/").get_data(as_text=True)
    detail = brice.get(f"/etudiant/examens/{ex}").get_data(as_text=True)
    assert "8 / 10" in detail and "6 / 10" in detail and "Commentaire prof" in detail and "bien" in detail
    with app.app_context():
        assert auth_service.create_user("Tiers", "St", "tiers_st@t.cm", "etudiant", "MotDePasse123", matricule="ST-999")[0]
        tiers = utilisateur.get_by_email("tiers_st@t.cm").id
    assert client(tiers, "etudiant").get(f"/etudiant/examens/{ex}").status_code == 404       # un autre étudiant ne voit rien


def test_student_regrade_request_flow(ctx):
    ex, qids = new_exam(ctx)
    _validated_copy(ctx, ex, qids, ctx["brice"])
    with app.app_context():
        assert publication_service.publish(ctx["prof"], ex)[0]
    brice = client(ctx["brice"], "etudiant")
    r = brice.post("/etudiant/recorrections/demander", data={"examen": ex, "question": qids[0], "motif": "court"})
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/etudiant/examens/{ex}")          # motif trop court : refus
    r = brice.post("/etudiant/recorrections/demander", data={"examen": ex, "question": qids[0], "motif": "Je pense avoir répondu juste."})
    assert r.headers["Location"].endswith("/etudiant/recorrections")
    page = brice.get("/etudiant/recorrections").get_data(as_text=True)
    assert "Je pense avoir répondu juste." in page and "En attente" in page
    assert "Recorrection en cours" in brice.get(f"/etudiant/examens/{ex}").get_data(as_text=True)
    brice.post("/etudiant/recorrections/demander", data={"examen": ex, "question": qids[0], "motif": "Encore une fois pareil."})
    assert brice.get("/etudiant/recorrections").get_data(as_text=True).count("Je pense avoir répondu juste.") == 1      # pas de doublon
    with app.app_context():
        assert len(resultats.student_regrades(ctx["brice"])) == 1
    sandrine = client(ctx["sandrine"], "etudiant")
    assert sandrine.post("/etudiant/recorrections/demander", data={"examen": ex, "question": qids[0], "motif": "Pas ma copie du tout."}).status_code == 302
    with app.app_context():
        assert len(resultats.student_regrades(ctx["sandrine"])) == 0


# En-têtes réellement lus (Tesseract) sur les 4 copies PDF factices ; les étudiants sont ceux de database/etudiants_copies_test.sql.
SQL_STUDENTS = [{"id": 1, "nom": "Nkoulou", "prenom": "Brice", "matricule": "ETU2024-017"},
                {"id": 2, "nom": "Tchoumi", "prenom": "Sandrine", "matricule": "ETU2024-042"},
                {"id": 3, "nom": "Mbarga", "prenom": "Ange", "matricule": "ETU2024-051"},
                {"id": 4, "nom": "Essomba", "prenom": "Kevin", "matricule": "ETU2024-063"}]


@pytest.mark.parametrize("lines,expected", [
    (["Nom : NKOULOU Prenom : Brice", "| Matricule : ETU2024-017"], 1),
    (["| Nom: TCHOUMI Prenom : Sandrine", "| Matricule : ETU2024-042"], 2),
    (["| Nom: MBARGA Prenom : Ange", "| Marricule : ETU2024-051"], 3),            # « Matricule » mal lu : le nom suffit
    (["Nom : ESSOMBA Prenom : Kevin", "Matricule : ETU2024-063"], 4),
    (["Nom : essomba kevin"], 4), (["Nom : Mbarga Prénom : Ange"], 3),
    (["Nom : Dupont Prenom : Jean"], None)])
def test_headers_of_the_generated_copies_match_the_sql_students(lines, expected):
    assert identity.match(identity.parse_header(lines), SQL_STUDENTS) == expected


def test_publication_attaches_each_copy_to_the_name_in_its_header(ctx, monkeypatch):
    pytest.importorskip("PIL")
    fake_ident(monkeypatch, "Nkoulou", "Brice")
    monkeypatch.setitem(app.config, "OCR_ASYNC", False)
    ex, qids = new_exam(ctx)
    _, cid = _validated_copy(ctx, ex, qids, None, with_page=True)
    brice = client(ctx["brice"], "etudiant")
    assert f"Partiel St {ex}" not in brice.get("/etudiant/").get_data(as_text=True)
    with app.app_context():
        assert copie_m.get_copie(cid).etudiant_id is None
        ok, msg = publication_service.start_publish(ctx["prof"], ex)
        assert ok and "rattachée" in msg, msg
        c = copie_m.get_copie(cid)
        assert c.etudiant_id == ctx["brice"] and c.mode_identification == "AUTO" and c.statut == "PUBLIE"
    assert "14 / 20" in brice.get("/etudiant/").get_data(as_text=True)


def test_publication_of_an_anonymous_exam_deanonymises_from_the_header(ctx, monkeypatch):
    pytest.importorskip("PIL")
    fake_ident(monkeypatch, "Tchoumi", "Sandrine")
    monkeypatch.setitem(app.config, "OCR_ASYNC", False)
    ex, qids = new_exam(ctx, anonyme=True)
    _, cid = _validated_copy(ctx, ex, qids, None, with_page=True)
    with app.app_context():
        assert publication_service.start_publish(ctx["prof"], ex)[0]
        c = copie_m.get_copie(cid)
        assert c.etudiant_id == ctx["sandrine"] and copie_m.correspondance(cid).etudiant_id == ctx["sandrine"]


def test_publication_is_refused_when_a_copy_cannot_be_attached(ctx, monkeypatch):
    pytest.importorskip("PIL")
    fake_ident(monkeypatch, "Zzyzx", "Quentin")
    monkeypatch.setitem(app.config, "OCR_ASYNC", False)
    ex, qids = new_exam(ctx, anonyme=True)              # examen anonyme : le message ne doit jamais contenir le nom lu
    code, cid = _validated_copy(ctx, ex, qids, None, with_page=True)
    with app.app_context():
        ok, msg = publication_service.start_publish(ctx["prof"], ex)
        assert not ok and code in msg and "Zzyzx" not in msg
        assert db.get_session().get(Examen, ex).statut == "EN_CORRECTION" and copie_m.get_copie(cid).statut == "VALIDE"


def test_two_copies_with_the_same_name_do_not_both_get_the_student(ctx, monkeypatch):
    pytest.importorskip("PIL")
    fake_ident(monkeypatch, "Nkoulou", "Brice")
    monkeypatch.setitem(app.config, "OCR_ASYNC", False)
    ex, qids = new_exam(ctx)
    _, c1 = _validated_copy(ctx, ex, qids, None, with_page=True)
    _, c2 = _validated_copy(ctx, ex, qids, None, with_page=True)
    with app.app_context():
        ok, msg = publication_service.start_publish(ctx["prof"], ex)
        assert not ok and "1 copie(s)" in msg
        assert [copie_m.get_copie(c).etudiant_id for c in (c1, c2)].count(ctx["brice"]) == 1     # une seule a été rattachée
        assert db.get_session().get(Examen, ex).statut == "EN_CORRECTION"
