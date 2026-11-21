"""Les tests n'utilisent jamais la vraie base MySQL : SQLite temporaire, créée avant l'import de l'application."""
import os
import tempfile

_dir = tempfile.mkdtemp(prefix="aicia_tests_")
if os.environ.get("TEST_MYSQL_URL"):        # moteur de production : base temporaire créée depuis database/schema.sql (voir tests/mysql_temp.py)
    import mysql_temp
    os.environ["DATABASE_URL"] = mysql_temp.creer_base_temporaire(os.environ["TEST_MYSQL_URL"])
else:
    os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_dir, "test.db").replace("\\", "/")
os.environ["CSRF_ENABLED"] = "0"  # test_front envoie des POST sans jeton ; test_auth réactive le CSRF
os.environ["APP_ENV"] = "development"
os.environ["SECRET_KEY"] = "cle-de-test-" + "x" * 40  # l'application refuse une clé courte ou d'exemple
os.environ["UPLOAD_DIR"] = os.path.join(_dir, "uploads")
os.environ["OCR_ENABLED"] = "0"  # pas de Tesseract dans les tests ; test_lecture le réactive avec un faux moteur
os.environ["OCR_ASYNC"] = "0"
os.environ["AUTH_IP_MAX_ECHECS"] = "100000"   # les tests échouent souvent leur connexion depuis la même adresse ; test_production règle ses propres limites
os.environ["AUTH_IP_MAX_RESETS"] = "100000"
os.environ["GROQ_API_KEY"] = ""    # jamais d'appel réseau réel : une clé du .env ne doit pas être utilisée par les tests
os.environ["GEMINI_API_KEY"] = ""
