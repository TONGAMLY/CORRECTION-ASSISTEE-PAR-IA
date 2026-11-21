"""Identité visuelle : le logo AICIA remplace le « A » carré, la palette du CSS suit celle du logo."""
import re
from pathlib import Path

import pytest

from app import app

STATIC = Path(__file__).resolve().parent.parent / "static"


def test_la_page_de_connexion_affiche_le_logo_et_l_icone():
    h = app.test_client().get("/connexion").get_data(as_text=True)
    assert "img/aicia-logo.png" in h and "img/favicon.ico" in h and "apple-touch-icon" in h
    assert 'class="logo' not in h                                   # plus de « A » carré fait en CSS
    assert "AICIA" in h                                             # le titre reste dans la page (lecteurs d'écran)


def test_la_page_d_erreur_utilise_le_logo():
    r = app.test_client().get("/page-qui-n-existe-pas")
    assert r.status_code == 404 and "img/aicia-logo.png" in r.get_data(as_text=True)


def test_la_barre_du_haut_utilise_la_version_blanche():
    html = (STATIC.parent / "templates" / "base.html").read_text(encoding="utf-8")
    assert "aicia-logo-blanc.png" in html and 'class="logo"' not in html


@pytest.mark.parametrize("fichier", ["img/aicia-logo.png", "img/aicia-logo-blanc.png", "img/aicia-icone.png", "img/favicon.ico",
                                     "img/apple-touch-icon.png"])
def test_les_fichiers_du_logo_sont_servis(fichier):
    r = app.test_client().get("/static/" + fichier)
    assert r.status_code == 200 and len(r.data) > 1000


def test_les_logos_sont_transparents_et_de_bonne_taille():
    from PIL import Image
    for nom in ("aicia-logo.png", "aicia-logo-blanc.png"):
        im = Image.open(STATIC / "img" / nom)
        assert im.mode == "RGBA" and im.getpixel((0, 0))[3] == 0 and im.size[0] >= 400
        assert im.size[0] / im.size[1] > 3                          # logo horizontal, rogné de près


def test_la_palette_suit_le_logo():
    css = (STATIC / "css" / "app.css").read_text(encoding="utf-8").lower()
    assert "#0d6efd" not in css                                      # plus l'ancien bleu Bootstrap
    for couleur in ("#0f325a", "#1a6f8e", "#48dac3"):               # marine, bleu pétrole, turquoise du logo
        assert couleur in css
    assert re.search(r"\.btn-primary\{--bs-btn-bg:#1a6f8e", css)


def test_les_images_et_le_css_sont_references_avec_une_version_et_servis():
    h = app.test_client().get("/connexion").get_data(as_text=True)
    liens = re.findall(r'(?:src|href)="(/static/(?:img|css)/[^"]+\?v=\d+)"', h)
    assert any("aicia-logo.png" in l for l in liens) and any("css/app.css" in l for l in liens)
    for l in liens:
        r = app.test_client().get(l)
        assert r.status_code == 200, l
        if l.split("?")[0].endswith(".png"):
            assert r.mimetype == "image/png"


def test_pas_de_trait_clair_sur_le_cote_du_lien_actif_du_menu():
    css = (STATIC / "css" / "app.css").read_text(encoding="utf-8")
    actif = [l for l in css.splitlines() if l.startswith(".sidebar .nav-link.active")][0]
    assert "box-shadow" not in actif and "border-left" not in actif


def _connecte(role):
    """Client connecté en tant qu'utilisateur réel de la base de test (la session est revalidée à chaque requête)."""
    import uuid
    import db
    from models import utilisateur
    from services import auth_service
    mail = f"menu_{uuid.uuid4().hex[:8]}@t.cm"
    with app.app_context():
        assert auth_service.create_user("Menu", "Test", mail, role, "MotDePasse123")[0]
        u = utilisateur.get_by_email(mail)
        info = dict(id=u.id, nom="Test Menu", court="T", initials="TM", email=mail, role=role, rattachement="")
        db.commit()
    c = app.test_client()
    with c.session_transaction() as sess:
        sess["user"] = info
    return c


@pytest.mark.parametrize("role,chemin", [("enseignant", "/enseignant/"), ("administrateur", "/admin/")])
def test_la_barre_de_navigation_est_responsive(role, chemin):
    r = _connecte(role).get(chemin)
    assert r.status_code == 200
    h = r.get_data(as_text=True)
    assert 'class="navbar navbar-dark topbar' in h and 'data-bs-toggle="offcanvas"' in h and 'data-bs-target="#sidebarMenu"' in h
    assert 'id="sidebarMenu"' in h and "offcanvas-lg" in h and "offcanvas-start" in h
    assert 'name="viewport" content="width=device-width, initial-scale=1"' in h
    assert "Déconnexion" in h and "Mon profil" in h                 # le menu mobile garde déconnexion et profil


def test_le_css_n_a_plus_de_menu_reduit_a_des_icones_et_gere_le_menu_mobile():
    css = (STATIC / "css" / "app.css").read_text(encoding="utf-8")
    assert "width:64px" not in css and "min-width:992px" in css and ".table-responsive" in css


def test_tous_les_gabarits_se_compilent():
    """Un gabarit invalide (bloc défini deux fois, balise Jinja mal fermée) ne se voit qu'à l'ouverture de sa page : on les compile tous."""
    racine = STATIC.parent / "templates"
    for f in sorted(racine.rglob("*.html")):
        nom = f.relative_to(racine).as_posix()
        app.jinja_env.get_template(nom)                                # lève TemplateSyntaxError / TemplateAssertionError si invalide
