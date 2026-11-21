"""Import des copies, identification, publication, recorrections, suppression (SQLite temporaire)."""
import io
import os
from pathlib import Path

import pytest
from sqlalchemy import select

import db
from app import app
from models import copie as copie_m, correction, utilisateur
from models.correction import CorrigeReference, CritereBareme, Question
from models.cours import Cours
from models.examen import Examen
from models.type_examen import TypeExamen
from services import auth_service

PDF = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


@pytest.fixture(scope="module")
def ctx():
    with app.app_context():
        s = db.get_session()
        c, t = Cours(code="CP101", intitule="Copies"), TypeExamen(libelle="TypeCp", actif=True)
        s.add_all([c, t])
        s.flush()
        assert auth_service.create_user("Prof", "Cp", "prof_cp@t.cm", "enseignant", "MotDePasse123", cours_ids=[c.id])[0]
        assert auth_service.create_user("Autre", "Prof", "autre_cp@t.cm", "enseignant", "MotDePasse123")[0]
        assert auth_service.create_user("Etu", "Un", "etu1_cp@t.cm", "etudiant", "MotDePasse123", matricule="CP-001", cours_ids=[c.id])[0]
        assert auth_service.create_user("Etu", "Deux", "etu2_cp@t.cm", "etudiant", "MotDePasse123", matricule="CP-002")[0]
        out = {"cours": c.id, "type": t.id, "prof": utilisateur.get_by_email("prof_cp@t.cm").id,
               "autre": utilisateur.get_by_email("autre_cp@t.cm").id, "etu1": utilisateur.get_by_email("etu1_cp@t.cm").id}
        db.commit()
    return out


def cl(uid, role="enseignant"):
    c = app.test_client()
    with c.session_transaction() as s:
        s["user"] = dict(id=uid, nom="X", court="X", initials="X", email="x@t.cm", role=role, rattachement="")
    return c


def new_exam(ctx, anonyme=False, statut="BROUILLON"):
    with app.app_context():
        e = Examen(cours_id=ctx["cours"], enseignant_id=ctx["prof"], type_examen_id=ctx["type"], titre="Ex", statut=statut,
                   anonyme=anonyme, note_sur=20)
        db.get_session().add(e)
        db.get_session().flush()
        q = Question(examen_id=e.id, numero=1, enonce="Q ?", type="OUVERTE")   # examen complet : question, barème, corrigé
        db.get_session().add(q)
        db.get_session().flush()
        db.get_session().add_all([CritereBareme(question_id=q.id, libelle="Tout", points=20),
                                  CorrigeReference(question_id=q.id, reponse_attendue="R")])
        i = e.id
        db.commit()
    return i


def upload(ctx, exam_id, files):
    return cl(ctx["prof"]).post("/enseignant/importer", data={"examen": exam_id, "fichiers": files}, content_type="multipart/form-data")


def codes(exam_id):
    with app.app_context():
        return [c.identifiant_anonyme for c in copie_m.list_by_exam(exam_id)]


def test_import_stores_valid_files_and_rejects_others(ctx):
    ex = new_exam(ctx)
    r = upload(ctx, ex, [(io.BytesIO(PDF), "a.pdf"), (io.BytesIO(PNG), "b.png"), (io.BytesIO(b"pas un pdf"), "c.pdf"), (io.BytesIO(PDF), "d.exe")])
    assert r.status_code == 302 and "lot=" in r.headers["Location"]
    with app.app_context():
        rows = copie_m.list_by_exam(ex)
        assert len(rows) == 2 and all(c.identifiant_anonyme.startswith("A-") for c in rows)
        assert all(c.chemin_fichier.startswith(f"copies/{ex}/") and c.chemin_fichier.rsplit("/", 1)[-1] != "a.pdf" for c in rows)
        assert all((Path(app.config["UPLOAD_DIR"]) / c.chemin_fichier).exists() for c in rows)
        lot = copie_m.get_lot(rows[0].lot_id)
        assert (lot.nb_copies, lot.nb_traitees, lot.nb_erreurs, lot.statut) == (2, 2, 2, "PARTIEL")
        assert db.get_session().get(Examen, ex).statut == "EN_CORRECTION"
    st = cl(ctx["prof"]).get(f"/enseignant/lots/{lot.id}/statut").get_json()
    assert st["percent"] == 100 and st["steps"]
    assert cl(ctx["autre"]).get(f"/enseignant/lots/{lot.id}/statut").status_code in (403, 404)


def test_other_teacher_cannot_import_on_my_exam(ctx):
    ex = new_exam(ctx)
    r = cl(ctx["autre"]).post("/enseignant/importer", data={"examen": ex, "fichiers": [(io.BytesIO(PDF), "a.pdf")]}, content_type="multipart/form-data")
    assert r.status_code == 403 or codes(ex) == []


def test_identify_by_csv_and_rules(ctx):
    ex = new_exam(ctx)
    upload(ctx, ex, [(io.BytesIO(PDF), "1.pdf"), (io.BytesIO(PDF), "2.pdf"), (io.BytesIO(PDF), "3.pdf")])
    c1, c2, c3 = codes(ex)
    csv = f"code;matricule\n{c1};CP-001\n{c2};CP-002\n{c3};INCONNU\nZZZ;CP-001\n".encode()
    r = cl(ctx["prof"]).post(f"/enseignant/examens/{ex}/identification", data={"mode": "csv", "csv": (io.BytesIO(csv), "x.csv")},
                             content_type="multipart/form-data", follow_redirects=True)
    html = r.get_data(as_text=True)
    assert "2 copie(s) identifiée(s)" in html          # pas d'inscription à une matière : tout compte étudiant actif convient
    assert "inconnu" in html
    with app.app_context():
        by = {c.identifiant_anonyme: c for c in copie_m.list_by_exam(ex)}
        assert by[c1].etudiant_id == ctx["etu1"] and by[c1].mode_identification == "CSV"
        assert by[c2].etudiant_id == utilisateur.get_by_email("etu2_cp@t.cm").id and by[c3].etudiant_id is None


def test_anonymous_exam_uses_correspondence_table_only(ctx):
    ex = new_exam(ctx, anonyme=True)
    upload(ctx, ex, [(io.BytesIO(PDF), "1.pdf")])
    (c1,) = codes(ex)
    cl(ctx["prof"]).post(f"/enseignant/examens/{ex}/identification", data={"mode": "manuel", "code": c1, "matricule": "CP-001"})
    with app.app_context():
        c = copie_m.by_code(c1, ctx["prof"])
        assert c.etudiant_id is None and copie_m.correspondance(c.id).etudiant_id == ctx["etu1"]
    html = cl(ctx["prof"]).get(f"/enseignant/examens/{ex}/copies", follow_redirects=True).get_data(as_text=True)
    assert "Masqué" in html and "Etu Un" not in html and "Un Etu" not in html


def test_publication_blocked_until_validated_then_deanonymises(ctx):
    ex = new_exam(ctx, anonyme=True)
    upload(ctx, ex, [(io.BytesIO(PDF), "1.pdf")])
    (c1,) = codes(ex)
    c = cl(ctx["prof"])
    c.post(f"/enseignant/examens/{ex}/identification", data={"mode": "manuel", "code": c1, "matricule": "CP-001"})
    assert "Bloquant" in c.get(f"/enseignant/publication?examen={ex}").get_data(as_text=True)      # la page signale ce qui bloque la publication
    c.post(f"/enseignant/publication/{ex}")
    with app.app_context():
        assert db.get_session().get(Examen, ex).statut == "EN_CORRECTION"   # refus : copie non validée
        copie_m.by_code(c1, ctx["prof"]).statut = "VALIDE"
        db.commit()
    c.post(f"/enseignant/publication/{ex}")
    with app.app_context():
        e, k = db.get_session().get(Examen, ex), copie_m.by_code(c1, ctx["prof"])
        assert e.statut == "PUBLIE" and e.date_publication and k.statut == "PUBLIE" and k.etudiant_id == ctx["etu1"]


def test_regrade_refusal_needs_reason_and_accept_reopens_copy(ctx):
    ex = new_exam(ctx)
    upload(ctx, ex, [(io.BytesIO(PDF), "1.pdf")])
    (c1,) = codes(ex)
    with app.app_context():
        k = copie_m.by_code(c1, ctx["prof"])
        k.statut, k.etudiant_id = "PUBLIE", ctx["etu1"]
        d1 = correction.DemandeRecorrection(copie_id=k.id, etudiant_id=ctx["etu1"], motif="Barème mal appliqué")
        d2 = correction.DemandeRecorrection(copie_id=k.id, etudiant_id=ctx["etu1"], motif="Autre")
        db.get_session().add_all([d1, d2])
        db.get_session().flush()
        i1, i2 = d1.id, d2.id
        db.commit()
    c = cl(ctx["prof"])
    page = c.get("/enseignant/recorrections").get_data(as_text=True)
    assert "Barème mal appliqué" in page and f'href="/enseignant/copies/{c1}"' in page and "Accéder" in page   # bouton d'accès à la copie concernée
    assert cl(ctx["autre"]).post(f"/enseignant/recorrections/{i1}", data={"decision": "accepter"}, follow_redirects=True).status_code in (200, 403)
    c.post(f"/enseignant/recorrections/{i1}", data={"decision": "refuser", "reponse": ""})
    with app.app_context():
        assert db.get_session().get(correction.DemandeRecorrection, i1).statut == "EN_ATTENTE"
    c.post(f"/enseignant/recorrections/{i2}", data={"decision": "accepter", "reponse": "OK"})
    with app.app_context():
        assert db.get_session().get(correction.DemandeRecorrection, i2).statut == "ACCEPTEE"
        assert copie_m.by_code(c1, ctx["prof"]).statut == "EN_RECORRECTION"


def test_delete_exam_removes_everything_and_published_needs_history(ctx):
    ex = new_exam(ctx)
    upload(ctx, ex, [(io.BytesIO(PDF), "1.pdf")])
    with app.app_context():
        paths = [Path(app.config["UPLOAD_DIR"]) / p for p in copie_m.files_of_exam(ex)]
    assert paths and all(p.exists() for p in paths)
    pub = new_exam(ctx, statut="PUBLIE")
    with app.app_context():
        e = db.get_session().get(Examen, pub)
        e.date_publication = e.date_creation
        db.commit()
    c = cl(ctx["prof"])
    c.post(f"/enseignant/examens/{pub}/supprimer")
    with app.app_context():
        assert db.get_session().get(Examen, pub) is not None                 # publié : refus depuis « Mes examens »
    c.post(f"/enseignant/examens/{pub}/supprimer", data={"origine": "historique"})
    with app.app_context():
        assert db.get_session().get(Examen, pub) is not None                 # case de confirmation manquante
    c.post(f"/enseignant/examens/{pub}/supprimer", data={"origine": "historique", "confirmer": "1"})
    c.post(f"/enseignant/examens/{ex}/supprimer")
    with app.app_context():
        assert db.get_session().get(Examen, pub) is None and db.get_session().get(Examen, ex) is None
        assert copie_m.list_by_exam(ex) == []
    assert not any(p.exists() for p in paths)


def test_menu_pages_exist(ctx):
    c = cl(ctx["prof"])
    for url in ("/enseignant/matieres", "/enseignant/recorrections", "/enseignant/historique", "/enseignant/examens",
                "/enseignant/copies", "/enseignant/rapports", "/enseignant/publication", "/enseignant/importer"):
        assert c.get(url).status_code == 200, url
    html = c.get("/enseignant/matieres").get_data(as_text=True)
    assert "CP101" in html and "Recorrections" in html and "Historique" in html
    with app.app_context():   # la session suit le rôle réel en base : il faut un vrai administrateur
        assert auth_service.create_user("Chef", "Cp", "admin_cp@t.cm", "administrateur", "MotDePasse123")[0]
        chef = utilisateur.get_by_email("admin_cp@t.cm").id
    assert "Mon profil" in cl(chef, "administrateur").get("/admin/").get_data(as_text=True)
