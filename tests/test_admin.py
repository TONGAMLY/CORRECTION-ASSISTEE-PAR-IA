"""Administration (paramètres, journal, utilisateurs), mot de passe oublié, tableau de bord et infos d'examen enseignant, relevé étudiant."""
import pytest

import db
from app import app
from models import utilisateur
from models.cours import Cours
from models.examen import Examen
from models.type_examen import TypeExamen
from services import admin_service, auth_service, exam_service, journal_service, settings_service, user_service


@pytest.fixture(scope="module")
def ctx():
    with app.app_context():
        s = db.get_session()
        c, t = Cours(code="AD101", intitule="Admin"), TypeExamen(libelle="TypeAd", actif=True)
        s.add_all([c, t])
        s.flush()
        assert auth_service.create_user("Chef", "Ad", "admin_ad@t.cm", "administrateur", "MotDePasse123")[0]
        assert auth_service.create_user("Prof", "Ad", "prof_ad@t.cm", "enseignant", "MotDePasse123", cours_ids=[c.id])[0]
        assert auth_service.create_user("Etu", "Ad", "etu_ad@t.cm", "etudiant", "MotDePasse123", matricule="AD-001")[0]
        out = {"cours": c.id, "type": t.id, "admin": utilisateur.get_by_email("admin_ad@t.cm").id,
               "prof": utilisateur.get_by_email("prof_ad@t.cm").id, "etu": utilisateur.get_by_email("etu_ad@t.cm").id}
        db.commit()
    return out


@pytest.fixture(scope="module", autouse=True)
def restore_settings():
    """Les réglages enregistrés par ces tests ne doivent pas contaminer les autres modules (même base, même app)."""
    keys = ("OCR_THRESHOLD", "MAX_FILE_MB", "MAX_BATCH", "GROQ_RETRIES", "OCR_ENGINE", "GROQ_MODEL")
    saved = {k: app.config[k] for k in keys}
    yield
    with app.app_context():
        from models.parametre import Parametre
        db.get_session().query(Parametre).delete()
        db.commit()
    app.config.update(saved)


def client(uid, role):
    c = app.test_client()
    with c.session_transaction() as s:
        s["user"] = dict(id=uid, nom="X", court="X Y", initials="XY", email="x@t.cm", role=role, rattachement="")
    return c


def test_settings_roundtrip_and_applied(ctx):
    c = client(ctx["admin"], "administrateur")
    assert c.get("/admin/parametres").status_code == 200
    r = c.post("/admin/parametres", data={"seuil_confiance_ocr": "70", "taille": "15", "lot": "50", "retries": "2", "conservation": "12",
                                          "moteur": "tesseract", "secours": "aucun", "modele": "m-test", "prompt": "v2", "informer": "on"})
    assert r.status_code == 302
    with app.app_context():
        s = settings_service.get()
        assert (s["seuil"], s["taille"], s["lot"], s["retries"], s["conservation"], s["moteur"], s["prompt"], s["informer"]) == (70, 15, 50, 2, 12, "tesseract", "v2", True)
        assert app.config["OCR_THRESHOLD"] == 70 and app.config["MAX_FILE_MB"] == 15 and app.config["MAX_BATCH"] == 50
        assert app.config["OCR_ENGINE"] == "tesseract" and app.config["GROQ_MODEL"] == "m-test"
    assert any(e["action"] == "PARAMETRES_MODIFIES" for e in _entries())


def test_settings_rejects_invalid(ctx):
    with app.app_context():
        ok, _ = settings_service.save(ctx["admin"], {"seuil_confiance_ocr": "150", "taille": "10", "lot": "10", "retries": "1", "conservation": "3"})
        assert not ok
        ok, _ = settings_service.save(ctx["admin"], {"seuil_confiance_ocr": "abc", "taille": "10", "lot": "10", "retries": "1", "conservation": "3"})
        assert not ok
        ok, _ = settings_service.save(ctx["admin"], {"seuil_confiance_ocr": "60", "taille": "10", "lot": "10", "retries": "1", "conservation": "3", "moteur": "inconnu"})
        assert not ok


def _entries(**kw):
    with app.app_context():
        return journal_service.entries(**kw)


def test_journal_filters_and_csv(ctx):
    with app.app_context():
        journal_service.log(ctx["prof"], "ACTION_UNIQUE_XYZ", "examen", 42)
    c = client(ctx["admin"], "administrateur")
    page = c.get("/admin/journal?q=ACTION_UNIQUE_XYZ&periode=").get_data(as_text=True)
    assert "ACTION_UNIQUE_XYZ" in page and "examen #42" in page
    assert "examen #42" not in c.get(f"/admin/journal?q=ACTION_UNIQUE_XYZ&auteur={ctx['admin']}&periode=").get_data(as_text=True)   # (la recherche saisie est réaffichée)
    assert c.get("/admin/journal?q=%25_").status_code == 200   # les jokers LIKE sont neutralisés
    csv = c.get("/admin/journal.csv?q=ACTION_UNIQUE_XYZ&periode=")
    assert csv.mimetype == "text/csv" and b"ACTION_UNIQUE_XYZ" in csv.data


def test_dashboard_admin(ctx):
    with app.app_context():
        d = admin_service.dashboard()
    assert len(d["stats"]) == 4 and d["services"][0] == ("Base de données", "OK", None)
    assert client(ctx["admin"], "administrateur").get("/admin/").status_code == 200


def test_user_update_and_guards(ctx):
    c = client(ctx["admin"], "administrateur")
    r = c.post(f"/admin/utilisateurs/{ctx['etu']}", data={"nom": "Etu2", "prenom": "Ad2", "email": "etu_ad2@t.cm", "matricule": "AD-002", "actif": "on"})
    assert r.status_code == 302
    with app.app_context():
        u = utilisateur.get_by_id(ctx["etu"])
        assert (u.nom, u.email, u.matricule, u.actif) == ("Etu2", "etu_ad2@t.cm", "AD-002", True)
        assert not user_service.update_user(ctx["admin"], ctx["admin"], {"nom": "A", "prenom": "B", "email": "a@t.cm"})[0]   # pas d'auto-désactivation
        assert not user_service.update_user(ctx["admin"], ctx["etu"], {"nom": "A", "prenom": "B", "email": "a@t.cm", "matricule": "", "actif": "on"})[0]
        assert not user_service.update_user(ctx["admin"], ctx["etu"], {"nom": "A", "prenom": "B", "email": "prof_ad@t.cm", "matricule": "AD-002", "actif": "on"})[0]  # e-mail pris
        ok, _ = user_service.update_user(ctx["admin"], ctx["etu"], {"nom": "Etu2", "prenom": "Ad2", "email": "etu_ad2@t.cm", "matricule": "AD-002"})
        assert ok and not utilisateur.get_by_id(ctx["etu"]).actif
        assert user_service.update_user(ctx["admin"], ctx["etu"], {"nom": "Etu2", "prenom": "Ad2", "email": "etu_ad2@t.cm", "matricule": "AD-002", "actif": "on"})[0]


def test_reset_password_and_forgot_flow(ctx):
    anon = app.test_client()
    r = anon.post("/mot-de-passe-oublie", data={"email": "prof_ad@t.cm"})
    inconnu = anon.post("/mot-de-passe-oublie", data={"email": "personne@t.cm"})
    assert r.status_code == 200 and "transmise" in r.get_data(as_text=True)
    assert r.get_data(as_text=True) == inconnu.get_data(as_text=True)    # ne révèle pas l'existence du compte
    page = client(ctx["admin"], "administrateur").get("/admin/utilisateurs").get_data(as_text=True)
    assert "Mot de passe oublié" in page
    with app.app_context():
        ok, msg, temp = user_service.reset_password(ctx["admin"], ctx["prof"])
        assert ok and temp and temp in msg
        u = utilisateur.get_by_id(ctx["prof"])
        assert u.doit_changer_mdp and auth_service.authenticate("prof_ad@t.cm", temp) is not None
        assert all(temp not in (e["avant"] + e["apres"]) for e in journal_service.entries(jours=None))   # jamais dans le journal
    assert "Mot de passe oublié" not in client(ctx["admin"], "administrateur").get("/admin/utilisateurs").get_data(as_text=True)
    with app.app_context():     # l'enseignant change son mot de passe temporaire : sa session (revalidée en base) n'est plus bloquée sur le profil
        assert auth_service.change_password(ctx["prof"], temp, "MotDePasse123")[0]


def test_teacher_exam_update_and_dashboard(ctx):
    with app.app_context():
        e = Examen(cours_id=ctx["cours"], enseignant_id=ctx["prof"], type_examen_id=ctx["type"], titre="Avant", note_sur=20)
        db.get_session().add(e)
        db.commit()
        eid = e.id
    c = client(ctx["prof"], "enseignant")
    r = c.post(f"/enseignant/examens/{eid}/informations", data={"titre": "Après", "session": "RATTRAPAGE", "date": "2026-11-02", "note_sur": "40", "anonyme": "on", "description": "d"})
    assert r.status_code == 302
    with app.app_context():
        ex = exam_service.get_exam(eid, ctx["prof"])
        assert (ex["titre"], ex["session_code"], ex["date_iso"], ex["note_sur"], ex["anonyme"]) == ("Après", "RATTRAPAGE", "2026-11-02", 40.0, False)   # type avec sessions : l'anonymat est refusé
        assert not exam_service.update_exam(ctx["prof"], eid, {"titre": "", "session": "NORMALE"})[0]
        assert not exam_service.update_exam(ctx["prof"], eid, {"titre": "x", "session": "BIZARRE"})[0]
        assert not exam_service.update_exam(ctx["prof"] + 999, eid, {"titre": "x"})[0]      # pas l'examen d'un autre
    page = c.get(f"/enseignant/examens/{eid}?onglet=infos").get_data(as_text=True)
    assert 'value="Après"' in page and "enregistrer_examen" not in page
    dash = c.get("/enseignant/").get_data(as_text=True)
    assert "Après" in dash and "Examens" in dash


def test_report_csv_requires_ownership(ctx):
    with app.app_context():
        e = Examen(cours_id=ctx["cours"], enseignant_id=ctx["prof"], type_examen_id=ctx["type"], titre="Rapport", note_sur=20)
        db.get_session().add(e)
        db.commit()
        eid = e.id
    assert client(ctx["prof"], "enseignant").get(f"/enseignant/rapports.csv?examen={eid}").mimetype == "text/csv"
    with app.app_context():   # un VRAI autre enseignant (la session est revalidée en base : un identifiant inventé serait déconnecté)
        assert auth_service.create_user("Autre", "Ad", "autre_ad@t.cm", "enseignant", "MotDePasse123")[0]
        autre = utilisateur.get_by_email("autre_ad@t.cm").id
    assert client(autre, "enseignant").get(f"/enseignant/rapports.csv?examen={eid}").status_code == 404


def test_student_releve_and_roles(ctx):
    c = client(ctx["etu"], "etudiant")
    assert c.get("/etudiant/releve").status_code == 200
    assert client(ctx["prof"], "enseignant").get("/etudiant/releve").status_code == 403


def test_exam_type_sessions(ctx):
    """Un type sans session (CC, TP) ne porte aucune session ; un type à session unique l'impose ; sinon l'enseignant choisit."""
    from models import type_examen
    from services import subject_service
    with app.app_context():
        assert not subject_service.save_type(ctx["admin"], None, "BidonSess", "", True, "N'IMPORTE QUOI")[0]
        for lib, mode in (("CC-Sess", "AUCUNE"), ("Partiel-Sess", "NORMALE,RATTRAPAGE"), ("Ratt-Sess", "RATTRAPAGE")):
            assert subject_service.save_type(ctx["admin"], None, lib, "", True, mode)[0]
        ids = {t.libelle: t.id for t in type_examen.list_all()}
        assert {t["nom"]: t["sessions"] for t in subject_service.list_types()}["CC-Sess"] == "AUCUNE"
    c = client(ctx["prof"], "enseignant")

    def create(lib, session):
        r = c.post("/enseignant/examens/nouveau", data={"matiere": ctx["cours"], "type": ids[lib], "titre": f"Ex {lib}", "session": session, "note_sur": "20"})
        assert r.status_code == 302, r.get_data(as_text=True)[:300]
        with app.app_context():
            return next(e for e in exam_service.list_exams(ctx["prof"]) if e["titre"] == f"Ex {lib}")

    assert create("CC-Sess", "RATTRAPAGE")["session_code"] == ""        # la session envoyée est ignorée
    assert create("CC-Sess", "RATTRAPAGE")["session"] == "Sans session"
    assert create("Ratt-Sess", "NORMALE")["session_code"] == "RATTRAPAGE"   # session unique imposée
    assert create("Partiel-Sess", "RATTRAPAGE")["session_code"] == "RATTRAPAGE"
    page = c.get("/enseignant/examens/nouveau").get_data(as_text=True)
    assert 'data-sessions="AUCUNE"' in page and 'data-sessions="NORMALE,RATTRAPAGE"' in page
    with app.app_context():
        e = next(x for x in exam_service.list_exams(ctx["prof"]) if x["titre"] == "Ex CC-Sess")
    assert 'value="Sans session"' in c.get(f"/enseignant/examens/{e['id']}?onglet=infos").get_data(as_text=True)
    admin_page = client(ctx["admin"], "administrateur").get("/admin/matieres").get_data(as_text=True)
    assert "Aucune session" in admin_page


def test_anonymity_only_for_types_without_session(ctx):
    from models import type_examen
    from services import subject_service
    with app.app_context():
        for lib, mode in (("CC-Anon", "AUCUNE"), ("Final-Anon", "NORMALE,RATTRAPAGE")):
            assert subject_service.save_type(ctx["admin"], None, lib, "", True, mode)[0]
        ids = {t.libelle: t.id for t in type_examen.list_all()}
    c = client(ctx["prof"], "enseignant")

    def create(lib):
        r = c.post("/enseignant/examens/nouveau", data={"matiere": ctx["cours"], "type": ids[lib], "titre": f"Anon {lib}", "session": "NORMALE",
                                                       "note_sur": "20", "anonyme": "on"})
        assert r.status_code == 302
        with app.app_context():
            return next(e for e in exam_service.list_exams(ctx["prof"]) if e["titre"] == f"Anon {lib}")

    assert create("CC-Anon")["anonyme"] is True            # sans session : l'enseignant peut anonymiser
    ex = create("Final-Anon")
    assert ex["anonyme"] is False                           # avec session : refusé côté serveur même si le formulaire l'envoie
    r = c.post(f"/enseignant/examens/{ex['id']}/informations", data={"titre": "Anon Final-Anon", "session": "NORMALE", "note_sur": "20", "anonyme": "on"})
    assert r.status_code == 302
    with app.app_context():
        assert exam_service.get_exam(ex["id"], ctx["prof"])["anonyme"] is False
    page = c.get(f"/enseignant/examens/{ex['id']}?onglet=infos").get_data(as_text=True)
    import re
    assert re.search(r'id="anon"[^>]*disabled', page)          # case d'anonymat désactivée pour un type à sessions
