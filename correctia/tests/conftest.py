"""Les tests n'utilisent jamais la vraie base MySQL : SQLite temporaire, créée avant l'import de l'application."""
import os
import tempfile

_dir = tempfile.mkdtemp(prefix="correctia_tests_")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_dir, "test.db").replace("\\", "/")
os.environ["CSRF_ENABLED"] = "0"  # test_front envoie des POST sans jeton ; test_auth réactive le CSRF
os.environ["APP_ENV"] = "development"
os.environ["UPLOAD_DIR"] = os.path.join(_dir, "uploads")
os.environ["OCR_ENABLED"] = "0"  # pas de Tesseract dans les tests ; test_lecture le réactive avec un faux moteur
os.environ["OCR_ASYNC"] = "0"
os.environ["GROQ_API_KEY"] = ""    # jamais d'appel réseau réel : une clé du .env ne doit pas être utilisée par les tests
os.environ["GEMINI_API_KEY"] = ""
