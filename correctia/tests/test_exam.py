"""Création d'un examen avec PDF d'épreuve (SQLite temporaire, voir conftest.py)."""
import io
import os

import pytest
from sqlalchemy import select

import db
from app import app
from models.cours import Cours
from models.examen import Examen
from models.type_examen import TypeExamen
from models import utilisateur
from services import auth_service

PDF = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"


@pytest.fixture(scope="module")
def ctx():
    with app.app_context():
        s = db.get_session()
        mine, other, typ = Cours(code="EX101", intitule="Mienne"), Cours(code="EX102", intitule="Autre"), TypeExamen(libelle="TypeEx", actif=True)
        s.add_all([mine, other, typ])
        s.flush()
        ok, msg = auth_service.create_user("Prof", "Exam", "prof_exam@t.cm", "enseignant", "MotDePasse123", cours_ids=[mine.id])
        assert ok, msg
        out = {"mine": mine.id, "other": other.id, "type": typ.id, "prof": utilisateur.get_by_email("prof_exam@t.cm").id}
        db.commit()
    return out


def client(ctx):
    c = app.test_client()
    with c.session_transaction() as s:
        s["user"] = dict(id=ctx["prof"], nom="Exam Prof", court="Prof E.", initials="PE", email="prof_exam@t.cm", role="enseignant", rattachement="")
    return c


def post(ctx, titre, pdf=(PDF, "sujet.pdf"), **over):
    data = {"matiere": ctx["mine"], "type": ctx["type"], "titre": titre, "session": "NORMALE", "note_sur": "20", "action": "brouillon", **over}
    if pdf:
        data["epreuve"] = (io.BytesIO(pdf[0]), pdf[1])
    return client(ctx).post("/enseignant/examens/nouveau", data=data, content_type="multipart/form-data")


def find(titre):
    with app.app_context():
        return db.get_session().scalar(select(Examen).where(Examen.titre == titre))


def test_form_page_lists_assigned_subjects_only(ctx):
    html = client(ctx).get("/enseignant/examens/nouveau").get_data(as_text=True)
    assert "EX101" in html and "EX102" not in html and 'type="file"' in html and "multipart/form-data" in html


def test_create_with_pdf_stores_relative_path(ctx):
    r = post(ctx, "Avec PDF", action="continuer")
    assert r.status_code == 302 and "/enseignant/examens/" in r.headers["Location"]
    ex = find("Avec PDF")
    assert ex.statut == "BROUILLON" and ex.chemin_epreuve.startswith("epreuves/") and ex.chemin_epreuve.endswith(".pdf")
    assert "sujet" not in ex.chemin_epreuve
    assert os.path.isfile(os.path.join(app.config["UPLOAD_DIR"], ex.chemin_epreuve))


def test_create_without_pdf_is_allowed(ctx):
    assert post(ctx, "Sans PDF", pdf=None).status_code == 302
    assert find("Sans PDF").chemin_epreuve is None


def test_fake_pdf_is_refused(ctx):
    assert post(ctx, "Faux PDF", pdf=(b"MZ not a pdf", "x.pdf")).status_code == 200
    assert find("Faux PDF") is None


def test_wrong_extension_is_refused(ctx):
    assert post(ctx, "Mauvaise ext", pdf=(PDF, "x.exe")).status_code == 200
    assert find("Mauvaise ext") is None


def test_unassigned_subject_is_refused(ctx):
    assert post(ctx, "Pas ma matière", matiere=ctx["other"]).status_code == 200
    assert find("Pas ma matière") is None


def test_created_exam_is_listed_and_openable(ctx):
    r = client(ctx).get("/enseignant/examens")
    assert b"Avec PDF" in r.data
    ex = find("Avec PDF")
    assert client(ctx).get(f"/enseignant/examens/{ex.id}").status_code == 200
