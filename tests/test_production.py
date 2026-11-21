"""P5 : travaux persistants et repris (5.1), purge réelle (5.2), limitation par adresse IP (5.3), moteur de base de données (5.4)."""
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from flask import request

import db
from app import app
from models import copie as copie_m, correction, journal, lecture, notation, travail, utilisateur
from models.base import maintenant
from models.correction import RapportCorrection
from models.examen import Examen
from services import auth_service, publication_service, purge_service, ratelimit_service, travail_service
from services import ia_service
from models.cours import Cours
from models.type_examen import TypeExamen
from test_fewshot_maths import espion, exam, reponse                 # aides de création (la fixture ctx est propre à ce module)

IP1, IP2 = "10.9.0.1", "10.9.0.2"


@pytest.fixture(scope="module")
def ctx():
    with app.app_context():
        s = db.get_session()
        c, t = Cours(code="PR101", intitule="Production"), TypeExamen(libelle="TypePr", actif=True)
        s.add_all([c, t])
        s.flush()
        assert auth_service.create_user("Prof", "Pr", "prof_pr@t.cm", "enseignant", "MotDePasse123", cours_ids=[c.id])[0]
        out = {"cours": c.id, "type": t.id, "prof": utilisateur.get_by_email("prof_pr@t.cm").id}
        db.commit()
    return out


def ouvrir(client, email, mdp, ip):
    return client.post("/connexion", data={"email": email, "password": mdp}, environ_overrides={"REMOTE_ADDR": ip})


# ───────────── P5.3 : limitation par adresse IP ─────────────

@pytest.fixture
def compte():
    with app.app_context():
        email = f"lim{uuid.uuid4().hex[:10]}@t.cm"
        ok, msg = auth_service.create_user("Lim", "It", email, "enseignant", "MotDePasse123")
        assert ok, msg
    return email


def test_une_adresse_trop_fautive_est_refusee_et_ne_peut_plus_verrouiller_de_compte(compte, monkeypatch):
    monkeypatch.setitem(app.config, "AUTH_IP_MAX_ECHECS", 3)
    c = app.test_client()
    for _ in range(3):
        assert ouvrir(c, compte, "mauvais", IP1).status_code == 200
    r = ouvrir(c, compte, "MotDePasse123", IP1)                       # même le BON mot de passe est refusé : la vérification n'a pas lieu
    assert r.status_code == 429 and "Trop de tentatives" in r.get_data(as_text=True)
    for _ in range(10):
        assert ouvrir(c, compte, "mauvais", IP1).status_code == 429
    with app.app_context():
        u = utilisateur.get_by_email(compte)
        assert u.echecs_connexion == 3 and not u.verrouille_jusqua       # 10 essais de plus n'ont PAS compté contre le compte
    ok = ouvrir(app.test_client(), compte, "MotDePasse123", IP2)       # une autre adresse n'est pas touchée
    assert ok.status_code == 302


def test_la_fenetre_expire(compte, monkeypatch):
    monkeypatch.setitem(app.config, "AUTH_IP_MAX_ECHECS", 2)
    monkeypatch.setitem(app.config, "AUTH_IP_FENETRE_MIN", 15)
    ip = "10.9.1.1"
    with app.app_context():
        from models import tentative
        for minutes in (30, 20):                                        # échecs anciens : hors fenêtre
            tentative.add(ip, "connexion")
            db.get_session().flush()
        for t in db.get_session().query(tentative.TentativeIp).filter_by(adresse_ip=ip):
            t.date_tentative = maintenant() - timedelta(minutes=30)
        db.commit()
        assert ratelimit_service.attente_minutes(ip) == 0
        ratelimit_service.enregistrer(ip)
        assert ratelimit_service.attente_minutes(ip) == 0                # 1 échec récent < 2
        assert ratelimit_service.enregistrer(ip) is True
        assert 1 <= ratelimit_service.attente_minutes(ip) <= 15


def test_succes_non_compte_et_limite_desactivable(compte, monkeypatch):
    monkeypatch.setitem(app.config, "AUTH_IP_MAX_ECHECS", 2)
    c, ip = app.test_client(), "10.9.2.1"
    for _ in range(4):
        assert ouvrir(c, compte, "MotDePasse123", ip).status_code == 302   # des connexions réussies ne comptent pas
    monkeypatch.setitem(app.config, "AUTH_IP_MAX_ECHECS", 0)
    for _ in range(5):
        assert ouvrir(c, compte, "mauvais", "10.9.2.2").status_code == 200  # 0 = pas de limite


def test_mot_de_passe_oublie_limite(monkeypatch):
    monkeypatch.setitem(app.config, "AUTH_IP_MAX_RESETS", 2)
    c, ip = app.test_client(), "10.9.3.1"
    for _ in range(2):
        assert c.post("/mot-de-passe-oublie", data={"email": "x@t.cm"}, environ_overrides={"REMOTE_ADDR": ip}).status_code == 200
    assert c.post("/mot-de-passe-oublie", data={"email": "x@t.cm"}, environ_overrides={"REMOTE_ADDR": ip}).status_code == 429


def test_adresse_vue_derriere_un_proxy_de_confiance_seulement(monkeypatch):
    from app import create_app
    from config import Config
    resultats = {}
    for sauts in (1, 0):
        monkeypatch.setattr(Config, "TRUSTED_PROXY_HOPS", sauts)
        a = create_app()
        a.add_url_rule("/_ip", "ip", lambda: request.remote_addr)
        resultats[sauts] = a.test_client().get("/_ip", headers={"X-Forwarded-For": "203.0.113.7"},
                                               environ_overrides={"REMOTE_ADDR": "10.0.0.1"}).get_data(as_text=True)
    assert resultats[1] == "203.0.113.7"          # proxy déclaré : vraie adresse du client
    assert resultats[0] == "10.0.0.1"             # sinon l'en-tête est ignoré (pas d'usurpation pour échapper à la limite)


# ───────────── P5.1 : travaux persistants ─────────────

def _exam_avec_reponses(ctx, n=3):
    ex, (q,) = exam(ctx)
    return ex, q, [reponse(ctx, ex, q, f"texte {i}")[1] for i in range(n)]


def test_suivi_en_base_lisible_depuis_une_autre_session(ctx, monkeypatch):
    espion(monkeypatch, [])
    ex, q, ids = _exam_avec_reponses(ctx, 2)
    with app.app_context():
        assert ia_service.start_correction(ctx["prof"], ex)[0]
    with app.app_context():                                             # autre contexte = autre session, comme un autre worker
        st = ia_service.status(ex)["correction"]
        assert (st["etat"], st["done"], st["total"], st["erreurs"]) == ("done", 2, 2, 0)
        t = travail.dernier("correction", ex)
        assert t.cle_active is None and t.proprietaire == travail_service.PROCESSUS and travail.elements_de(t) == ids


def test_un_seul_travail_actif_par_examen(ctx, monkeypatch):
    espion(monkeypatch, [])
    ex, q, ids = _exam_avec_reponses(ctx, 2)
    with app.app_context():
        travail.creer("correction", ex, ids, 2, "autre-worker", ctx["prof"])
        db.commit()
        ok, msg = ia_service.start_correction(ctx["prof"], ex)
        assert not ok and "déjà en cours" in msg
        assert [r for r in ids if notation.get_reponse(r).statut_correction != "NON_CORRIGEE"] == []


def test_travail_interrompu_repris_apres_la_derniere_reponse_terminee(ctx, monkeypatch):
    prompts = []
    espion(monkeypatch, prompts)
    ex, q, ids = _exam_avec_reponses(ctx, 3)
    with app.app_context():
        assert ia_service.grade_response(ids[0])[0]                    # faite par le processus disparu avant la coupure
        prompts.clear()
        t = travail.creer("correction", ex, ids, 3, "processus-disparu", ctx["prof"])
        t.done = 1
        db.commit()
        assert travail_service.reprendre_orphelins(examen_id=ex) == 0  # propriétaire récent : on ne lui prend pas le travail
        assert travail_service.reprendre_orphelins(examen_id=ex, tout=True) == 1
    with app.app_context():
        st = ia_service.status(ex)["correction"]
        assert (st["etat"], st["done"], st["total"]) == ("done", 3, 3)
        assert len(prompts) == 2                                        # les 2 réponses restantes seulement, pas la première
        assert [notation.get_reponse(r).statut_correction for r in ids] == ["PROPOSEE"] * 3


def test_travail_abandonne_repris_en_consultant_le_suivi(ctx, monkeypatch):
    prompts = []
    espion(monkeypatch, prompts)
    ex, q, ids = _exam_avec_reponses(ctx, 2)
    with app.app_context():
        t = travail.creer("correction", ex, ids, 2, "processus-disparu", ctx["prof"])
        db.commit()
        assert ia_service.status(ex)["correction"]["etat"] == "running" and not prompts     # récent : on attend
        t.date_maj = maintenant() - timedelta(seconds=app.config["TRAVAIL_PERIME_S"] + 5)
        db.commit()
        st = ia_service.status(ex)["correction"]                        # silencieux depuis trop longtemps : repris
        assert st["etat"] == "done" and st["done"] == 2 and len(prompts) == 2


def test_l_ancien_proprietaire_s_arrete_quand_un_autre_processus_reprend(ctx, monkeypatch):
    prompts = []
    espion(monkeypatch, prompts)
    ex, q, ids = _exam_avec_reponses(ctx, 3)
    vrai, appels = travail.appartient, {"n": 0}

    def appartient(tid, proprietaire):
        appels["n"] += 1
        return appels["n"] <= 1 and vrai(tid, proprietaire)           # propriétaire perdu après le 1er élément
    monkeypatch.setattr(travail, "appartient", appartient)
    with app.app_context():
        assert ia_service.start_correction(ctx["prof"], ex)[0]
    with app.app_context():
        st = ia_service.status(ex)["correction"]
        assert st["etat"] == "running" and st["done"] == 1 and len(prompts) == 1   # il n'a pas fini, ni marqué le travail comme terminé


def test_appartient_distingue_proprietaire_et_etat(ctx):
    ex, q, ids = _exam_avec_reponses(ctx, 1)
    with app.app_context():
        t = travail.creer("correction", ex, ids, 1, "moi", ctx["prof"])
        db.commit()
        assert travail.appartient(t.id, "moi") and not travail.appartient(t.id, "un-autre")
        vu = t.date_maj                                                       # ce que les deux candidats ont lu avant de se disputer le travail
        assert travail.adopter(t.id, "un-autre", vu)                          # prise de contrôle atomique...
        assert not travail.adopter(t.id, "troisieme", vu)                     # ...un seul gagnant (date_maj a changé)
        assert travail.appartient(t.id, "un-autre") and not travail.appartient(t.id, "moi")
        travail.terminer(t.id, "done")
        db.commit()
        assert not travail.appartient(t.id, "un-autre")


def test_travail_en_erreur_ne_bloque_pas_les_suivants_et_quota_arrete(ctx, monkeypatch):
    from services import ia_llm
    from services.ocr_service import OcrError
    n = {"i": 0}

    def fake(prompt, max_tokens=None, system=None):
        n["i"] += 1
        raise OcrError("Quota Groq atteint")
    monkeypatch.setattr(ia_llm, "complete_json", fake)
    monkeypatch.setitem(app.config, "GROQ_API_KEY", "k")
    ex, q, ids = _exam_avec_reponses(ctx, 3)
    with app.app_context():
        assert ia_service.start_correction(ctx["prof"], ex)[0]
    with app.app_context():
        st = ia_service.status(ex)["correction"]
        assert st["etat"] == "stopped" and "Quota" in st["message"] and n["i"] == 1 and travail.dernier("correction", ex).cle_active is None
        assert ia_service.start_correction(ctx["prof"], ex)[0]               # un travail arrêté ne bloque pas un nouveau lancement


def test_publication_et_suppression_d_examen(ctx):
    ex, q, ids = _exam_avec_reponses(ctx, 1)
    with app.app_context():
        t = travail.creer("publication", ex, None, 4, travail_service.PROCESSUS, ctx["prof"])
        db.commit()
        assert publication_service.job(ex) == {"etat": "running", "total": 4, "done": 0, "ok": None, "message": ""}
        travail.terminer(t.id, "done", "Publication impossible : test", ok=False)
        db.commit()
        assert publication_service.job(ex) == {"etat": "termine", "total": 4, "done": 0, "ok": False, "message": "Publication impossible : test"}
        correction.delete_exam_data(ex)                                 # clés étrangères : les travaux partent avec l'examen
        db.commit()
        assert travail.dernier("publication", ex) is None


def test_reprendre_travaux_en_ligne_de_commande(ctx, monkeypatch):
    espion(monkeypatch, [])
    ex, q, ids = _exam_avec_reponses(ctx, 2)
    with app.app_context():
        travail.creer("correction", ex, ids, 2, "processus-disparu", ctx["prof"])
        db.commit()
    res = app.test_cli_runner().invoke(args=["reprendre-travaux"])
    assert res.exit_code == 0 and "travail" in res.output and not res.output.startswith("0 ")
    with app.app_context():
        assert ia_service.status(ex)["correction"]["etat"] == "done"


# ───────────── P5.2 : purge réelle ─────────────

def _copie_datee(ctx, ex, jours, nom, rapport=False):
    """Copie avec un vrai fichier dans UPLOAD_DIR, importée/publiée il y a `jours` jours."""
    with app.app_context():
        racine = Path(app.config["UPLOAD_DIR"])
        (racine / "purge").mkdir(parents=True, exist_ok=True)
        rel = f"purge/{nom}.pdf"
        (racine / rel).write_bytes(b"%PDF-1.4 test")
        lot = copie_m.create_lot(ex, ctx["prof"])
        c = copie_m.create_copie(examen_id=ex, lot_id=lot.id, identifiant_anonyme=f"PU-{nom}", chemin_fichier=rel, type_fichier="PDF", statut="PUBLIE")
        c.date_import = c.date_publication = maintenant() - timedelta(days=jours)
        rel_rapport = None
        if rapport:
            rel_rapport = f"purge/{nom}-rapport.pdf"
            (racine / rel_rapport).write_bytes(b"rapport")
            db.get_session().add(RapportCorrection(examen_id=ex, copie_id=c.id, genere_par_id=ctx["prof"], format="PDF", chemin_fichier=rel_rapport))
        db.commit()
        return c.id, racine / rel, (racine / rel_rapport) if rel_rapport else None


def _examen_publie(ctx, publie=True):
    with app.app_context():
        e = Examen(cours_id=ctx["cours"], enseignant_id=ctx["prof"], type_examen_id=ctx["type"], titre="Purge", note_sur=10,
                   statut="PUBLIE" if publie else "BROUILLON")
        db.get_session().add(e)
        db.commit()
        return e.id


def test_purge_supprime_les_copies_echues_et_leurs_fichiers(ctx):
    ex = _examen_publie(ctx)
    vieille, f_vieille, f_rapport = _copie_datee(ctx, ex, 900, "vieille", rapport=True)
    recente, f_recente, _ = _copie_datee(ctx, ex, 100, "recente")
    with app.app_context():
        b = purge_service.purger(mois=24, simuler=True)
        assert b["simulation"] and b["copies"] >= 1 and f_vieille.exists() and f_rapport.exists()    # simulation : rien n'est supprimé
        assert db.get_session().get(copie_m.Copie, vieille) is not None
        b = purge_service.purger(mois=24)
        assert b["copies"] >= 1 and b["fichiers"] >= 2 and not b["erreurs"] and not b["fichiers_non_supprimes"]
        assert db.get_session().get(copie_m.Copie, vieille) is None
        assert db.get_session().get(copie_m.Copie, recente) is not None
    assert not f_vieille.exists() and not f_rapport.exists() and f_recente.exists()             # le fichier d'une copie récente est intact
    with app.app_context():
        assert any(e[0].action == "COPIES_PURGEES" for e in journal.search("COPIES_PURGEES", None, None, 5))


def test_purge_ne_touche_pas_aux_examens_non_publies_sauf_demande(ctx):
    ex = _examen_publie(ctx, publie=False)
    cid, fichier, _ = _copie_datee(ctx, ex, 900, "enattente")
    with app.app_context():
        purge_service.purger(mois=24)
        assert db.get_session().get(copie_m.Copie, cid) is not None and fichier.exists()
        purge_service.purger(mois=24, inclure_non_publiees=True)
        assert db.get_session().get(copie_m.Copie, cid) is None
    assert not fichier.exists()


def test_purge_utilise_le_reglage_de_conservation_et_le_seuil_en_mois(ctx):
    ex = _examen_publie(ctx)
    cid, fichier, _ = _copie_datee(ctx, ex, 200, "reglage")          # ~6,6 mois
    with app.app_context():
        purge_service.purger(mois=12)
        assert db.get_session().get(copie_m.Copie, cid) is not None          # 200 jours < 12 mois : conservée
        purge_service.purger(mois=6)
        assert db.get_session().get(copie_m.Copie, cid) is None
    assert abs((purge_service.seuil(24, maintenant()) - maintenant()).days + 730) <= 1


def test_commande_purger_copies(ctx):
    ex = _examen_publie(ctx)
    cid, fichier, _ = _copie_datee(ctx, ex, 1000, "cli")
    runner = app.test_cli_runner()
    r = runner.invoke(args=["purger-copies", "--mois", "24", "--simuler"])
    assert r.exit_code == 0 and "simulation" in r.output and fichier.exists()
    r = runner.invoke(args=["purger-copies", "--mois", "24"], input="n\n")      # confirmation refusée : rien ne part
    assert r.exit_code != 0 and fichier.exists()
    r = runner.invoke(args=["purger-copies", "--mois", "24", "--oui"])
    assert r.exit_code == 0 and "supprimé" in r.output and not fichier.exists()


# ───────────── P5.4 : moteur de base de données ─────────────

def test_script_mysql_decoupe_avec_les_declencheurs():
    import mysql_temp
    ins = mysql_temp.decouper((Path(__file__).resolve().parent.parent / "database" / "schema.sql").read_text(encoding="utf-8"))
    assert len(ins) > 30 and not any("DELIMITER" in i.upper() for i in ins)
    triggers = [i for i in ins if i.upper().startswith("CREATE TRIGGER")]
    assert triggers and all(i.upper().rstrip().endswith("END") for i in triggers)
    assert any("travail_ia" in i for i in ins) and any("tentative_ip" in i for i in ins)
    assert mysql_temp.decouper("DELIMITER $$\nCREATE TRIGGER t BEFORE INSERT ON x FOR EACH ROW BEGIN SET a=1; END$$\nDELIMITER ;\nSELECT 1;") == [
        "CREATE TRIGGER t BEFORE INSERT ON x FOR EACH ROW BEGIN SET a=1; END", "SELECT 1"]


def test_modeles_et_schema_sql_ont_les_memes_colonnes_pour_les_nouvelles_tables():
    sql = (Path(__file__).resolve().parent.parent / "database" / "schema.sql").read_text(encoding="utf-8")
    from models.tentative import TentativeIp
    from models.travail import TravailIA
    for modele in (TentativeIp, TravailIA):
        corps = sql.split(f"CREATE TABLE IF NOT EXISTS {modele.__tablename__} (")[1].split(") ENGINE")[0]
        for colonne in modele.__table__.columns.keys():
            assert f"{colonne} " in corps or f"`{colonne}` " in corps, (modele.__tablename__, colonne)
