"""Tests de fumée : chaque page s'affiche en « état vide » (repository vide), droits par rôle respectés.
Quand le repository sera branché, ajoutez des tests avec une base de test."""
import pytest

from app import app
from services import auth_service

USERS = {}


@pytest.fixture(scope="module", autouse=True)
def comptes():
    """La session est revalidée en base à chaque requête : il faut de vrais comptes."""
    with app.app_context():
        for role, mail, mat in [("administrateur", "front_a@x.cm", None), ("enseignant", "front_p@x.cm", None), ("etudiant", "front_e@x.cm", "FR001")]:
            ok, msg = auth_service.create_user("Front", role.capitalize(), mail, role, "MotDePasse123", mat)
            assert ok, msg
            from models import utilisateur
            USERS[role] = auth_service._dict_session(utilisateur.get_by_email(mail))
PAGES = {
    "administrateur": ["/admin/", "/admin/utilisateurs", "/admin/matieres", "/admin/parametres", "/admin/journal", "/admin/journal.csv", "/profil"],
    "enseignant": ["/enseignant/", "/enseignant/examens", "/enseignant/examens/nouveau", "/enseignant/importer", "/enseignant/importer?lot=13",
                   "/enseignant/copies", "/enseignant/publication", "/enseignant/rapports", "/profil"],
    "etudiant": ["/etudiant/", "/etudiant/recorrections", "/profil"],
}
NOT_FOUND = ["/enseignant/examens/1", "/enseignant/examens/1/importer-epreuve", "/enseignant/copies/XYZ", "/enseignant/lots/1/statut"]


def client_as(role):
    c = app.test_client()
    with c.session_transaction() as s:
        s["user"] = USERS[role]
    return c


@pytest.mark.parametrize("role,urls", PAGES.items())
def test_pages_empty_state(role, urls):
    c = client_as(role)
    for u in urls:
        assert c.get(u).status_code == 200, u


def test_unknown_objects_are_404():
    c = client_as("enseignant")
    for u in NOT_FOUND:
        assert c.get(u).status_code == 404, u
    assert client_as("etudiant").get("/etudiant/examens/1").status_code == 404


def test_login_refused_while_repository_empty():
    assert b"incorrect" in app.test_client().post("/connexion", data={"email": "x@y.cm", "password": "x"}).data


def test_roles_and_anonymous():
    assert app.test_client().get("/admin/").status_code == 302
    assert client_as("etudiant").get("/enseignant/").status_code == 403


def test_confirmation_modale_conserve_le_bouton_clique():
    """Régression : « Accepter » (name=decision value=accepter) passait par form.submit(), qui perd le bouton cliqué -> la demande était refusée.
    La modale de confirmation doit soumettre avec requestSubmit(bouton), qui garde name/value et formaction."""
    from pathlib import Path
    js = (Path(__file__).resolve().parent.parent / "static" / "js" / "app.js").read_text(encoding="utf-8")
    assert "requestSubmit(pending)" in js
    html = (Path(__file__).resolve().parent.parent / "templates" / "enseignant" / "recorrections.html").read_text(encoding="utf-8")
    assert 'name="decision" value="accepter" data-confirm' in html and 'name="decision" value="refuser"' in html
