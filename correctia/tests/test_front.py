"""Tests de fumée : chaque page s'affiche en « état vide » (repository vide), droits par rôle respectés.
Quand le repository sera branché, ajoutez des tests avec une base de test."""
import pytest

from app import app

USERS = {
    "administrateur": dict(id=1, nom="Test Admin", court="Admin", initials="TA", email="a@x.cm", role="administrateur", rattachement=""),
    "enseignant": dict(id=2, nom="Test Prof", court="M. Prof", initials="TP", email="p@x.cm", role="enseignant", rattachement=""),
    "etudiant": dict(id=3, nom="Test Etu", court="Etu Test", initials="TE", email="e@x.cm", role="etudiant", rattachement=""),
}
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
