"""Connexion + CSRF, sur une base SQLite temporaire (voir conftest.py)."""
import pytest

from app import app
from services import auth_service

PWD = "MotDePasse123"


@pytest.fixture(scope="module", autouse=True)
def users():
    with app.app_context():
        for nom, role, mat, mail in [("Admin", "administrateur", None, "a@t.cm"), ("Prof", "enseignant", None, "p@t.cm"),
                                     ("Etu", "etudiant", "M001", "e@t.cm"), ("Bloque", "etudiant", "M002", "b@t.cm")]:
            ok, msg = auth_service.create_user(nom, "Test", mail, role, PWD, mat)
            assert ok, msg
        ok, _ = auth_service.create_user("Off", "Test", "off@t.cm", "enseignant", PWD, actif=False)
        assert ok


@pytest.fixture(autouse=True)
def csrf_on():
    app.config["CSRF_ENABLED"] = True
    yield
    app.config["CSRF_ENABLED"] = False


def client_with_token():
    c = app.test_client()
    c.get("/connexion")
    with c.session_transaction() as s:
        return c, s["csrf"]


def login(c, token, email, pwd=PWD, **extra):
    return c.post("/connexion" + extra.pop("query", ""), data={"email": email, "password": pwd, "csrf_token": token, **extra})


def test_post_without_token_is_refused():
    c = app.test_client()
    assert c.post("/connexion", data={"email": "a@t.cm", "password": PWD}).status_code == 400
    c, _ = client_with_token()
    assert c.post("/connexion", data={"email": "a@t.cm", "password": PWD, "csrf_token": "faux"}).status_code == 400
    with c.session_transaction() as s:
        assert "user" not in s


def test_login_page_contains_token():
    c = app.test_client()
    html = c.get("/connexion").get_data(as_text=True)
    with c.session_transaction() as s:
        assert s["csrf"] in html


@pytest.mark.parametrize("email,dest", [("a@t.cm", "/admin/"), ("P@T.cm", "/enseignant/"), ("e@t.cm", "/etudiant/")])
def test_login_each_role(email, dest):
    c, t = client_with_token()
    r = login(c, t, email)
    assert r.status_code == 302 and r.headers["Location"].endswith(dest)
    with c.session_transaction() as s:
        assert "hash" not in str(s["user"]).lower()
        assert s["user"]["email"] == email.lower()


def test_wrong_password_unknown_and_disabled_give_same_error():
    for email, pwd in [("a@t.cm", "faux"), ("inconnu@t.cm", PWD), ("off@t.cm", PWD)]:
        c, t = client_with_token()
        r = login(c, t, email, pwd)
        assert r.status_code == 200 and b"incorrect" in r.data
        with c.session_transaction() as s:
            assert "user" not in s


def test_next_is_only_internal():
    c, t = client_with_token()
    assert login(c, t, "a@t.cm", query="?next=//evil.com").headers["Location"].endswith("/admin/")
    c, t = client_with_token()
    assert login(c, t, "a@t.cm", query="?next=https://evil.com").headers["Location"].endswith("/admin/")
    c, t = client_with_token()
    assert login(c, t, "a@t.cm", query="?next=/admin/journal").headers["Location"].endswith("/admin/journal")


def test_remember_me_makes_session_permanent():
    c, t = client_with_token()
    login(c, t, "a@t.cm", remember="on")
    with c.session_transaction() as s:
        assert s.permanent


def test_lockout_after_five_failures():
    for _ in range(5):
        c, t = client_with_token()
        login(c, t, "b@t.cm", "faux")
    c, t = client_with_token()
    r = login(c, t, "b@t.cm", PWD)
    assert r.status_code == 200 and b"incorrect" in r.data


def test_logged_in_user_is_redirected_from_login_page():
    c, t = client_with_token()
    login(c, t, "p@t.cm")
    assert c.get("/connexion").headers["Location"].endswith("/enseignant/")
