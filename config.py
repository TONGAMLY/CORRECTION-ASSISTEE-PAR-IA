"""Configuration. Les secrets viennent du fichier .env (jamais dans le code)."""
import os
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

try:  # python-dotenv est optionnel au démarrage : sans lui, on lit seulement les variables d'environnement
    from dotenv import load_dotenv

    load_dotenv(BASE_DIR / ".env")
except ImportError:
    pass

APP_ENV = os.environ.get("APP_ENV", "development")  # "production" => cookie Secure


class Config:
    APP_ENV = APP_ENV
    SECRET_KEY = os.environ.get("SECRET_KEY", "")  # obligatoire, 32 caractères minimum (vérifié au démarrage, voir app.py)
    DEBUG_MODE = os.environ.get("FLASK_DEBUG", "0") == "1"  # jamais activé par défaut ; ne sert qu'à `python app.py`
    # Taille maximale d'une requête (un lot de copies compris), en Mo : au-delà, erreur 413
    MAX_CONTENT_LENGTH = int(os.environ.get("MAX_UPLOAD_MB", "200")) * 1024 * 1024

    # Base de données MySQL (voir database/schema.sql). Surcharger DATABASE_URL dans le .env
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL", "mysql+pymysql://root:@localhost:3306/correction_ia?charset=utf8mb4")

    # Session et cookies
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = APP_ENV == "production"
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)  # durée du cookie quand « Se souvenir de moi » est coché
    CSRF_ENABLED = os.environ.get("CSRF_ENABLED", "1") != "0"  # ne désactiver que pour les tests

    # Anti force brute (à terme lus dans la table `parametre`)
    AUTH_MAX_ECHECS = 5
    AUTH_BLOCAGE_MINUTES = 5
    # Limite par ADRESSE IP (en plus de la limite par compte) : au-delà, la connexion est refusée avant toute vérification (0 = désactivée)
    AUTH_IP_MAX_ECHECS = int(os.environ.get("AUTH_IP_MAX_ECHECS", "20"))             # échecs de connexion par adresse dans la fenêtre
    AUTH_IP_FENETRE_MIN = int(os.environ.get("AUTH_IP_FENETRE_MIN", "15"))
    AUTH_IP_MAX_RESETS = int(os.environ.get("AUTH_IP_MAX_RESETS", "10"))             # demandes « mot de passe oublié » par adresse
    AUTH_IP_FENETRE_RESET_MIN = int(os.environ.get("AUTH_IP_FENETRE_RESET_MIN", "60"))
    TRUSTED_PROXY_HOPS = int(os.environ.get("TRUSTED_PROXY_HOPS", "0"))             # nombre de proxys inverses de confiance devant l'application
    PASSWORD_MIN_LENGTH = 12

    # Fichiers importés (épreuves PDF...) : on ne stocke en base que le chemin RELATIF à ce dossier
    UPLOAD_DIR = os.environ.get("UPLOAD_DIR", str(BASE_DIR / "uploads"))

    # Valeurs reprises par le front (contrôle des fichiers, seuil OCR) : à lire en base plus tard.
    ALLOWED_EXT = ("pdf", "png", "jpg")
    MAX_FILE_MB = 20
    MAX_BATCH = 100
    OCR_THRESHOLD = 65
    # OCR des épreuves : le binaire Tesseract doit être installé (voir README). Chemin complet sous Windows.
    TESSERACT_CMD = os.environ.get("TESSERACT_CMD", "")
    OCR_LANG = os.environ.get("OCR_LANG", "fra+eng")
    OCR_DPI = int(os.environ.get("OCR_DPI", "150"))
    # Lecture des copies manuscrites : Gemini (API Google). La clé reste dans .env, jamais en base ni dans les journaux.
    GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
    GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
    GEMINI_TIMEOUT = int(os.environ.get("GEMINI_TIMEOUT", "90"))
    GEMINI_RETRIES = int(os.environ.get("GEMINI_RETRIES", "1"))          # nouveaux essais après une erreur temporaire (503, 429…)
    GEMINI_FALLBACK = os.environ.get("GEMINI_FALLBACK", "0") == "1"      # 1 = essayer d'autres modèles si le modèle choisi échoue
    # Groq (lecture des copies manuscrites). Qwen 3.8 est le modèle vision de Groq ouvert à tous (Llama 4 Scout/Maverick arrêtés, Qwen 3.6 réservé).
    GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
    GROQ_MODEL = os.environ.get("GROQ_MODEL", "qwen/qwen3.8-27b")                    # lit les images (transcription)
    GROQ_TEXT_MODEL = os.environ.get("GROQ_TEXT_MODEL", "")                          # rattachement aux questions ; vide = GROQ_MODEL
    GROQ_FALLBACK = os.environ.get("GROQ_FALLBACK", "1") == "1"                      # 1 = essayer d'autres modèles vision si celui-ci est introuvable
    GROQ_TIMEOUT = int(os.environ.get("GROQ_TIMEOUT", "90"))
    GROQ_RETRIES = int(os.environ.get("GROQ_RETRIES", "3"))                          # nouveaux essais sur 429/5xx (attente indiquée par Groq)
    GROQ_MAX_WAIT = int(os.environ.get("GROQ_MAX_WAIT", "65"))                       # attente maximale d'un essai, en secondes
    GROQ_MAX_SIDE = int(os.environ.get("GROQ_MAX_SIDE", "1400"))                     # plus grand côté des images envoyées (px)
    GROQ_PAGES_PER_CALL = int(os.environ.get("GROQ_PAGES_PER_CALL", "1"))            # pages par requête (1 à 3)
    GROQ_PARALLEL = int(os.environ.get("GROQ_PARALLEL", "3"))                        # pages lues en même temps (1 = une par une)
    GROQ_OCR_MAX_TOKENS = int(os.environ.get("GROQ_OCR_MAX_TOKENS", "2500"))         # limite de départ pour la transcription d'une page (relancée en plus grand si coupée)
    GROQ_MAX_TOKENS_CAP = int(os.environ.get("GROQ_MAX_TOKENS_CAP", "6000"))
    GROQ_RECHECK = os.environ.get("GROQ_RECHECK", "1") != "0"                        # relecture ciblée des questions sans réponse
    GROQ_MAX_TOKENS = int(os.environ.get("GROQ_MAX_TOKENS", "900"))
    GROQ_REASONING_EFFORT = os.environ.get("GROQ_REASONING_EFFORT", "none")          # "none" = sans réflexion (plus rapide, moins de jetons) ; vide = ne pas envoyer
    IA_ENGINE = os.environ.get("IA_ENGINE", "auto")              # correction et corrigés : auto | groq | gemini (auto = Groq si clé, sinon Gemini)
    IA_FEWSHOT_N = min(3, int(os.environ.get("IA_FEWSHOT_N", "2")))        # exemples déjà validés par l'enseignant joints au prompt (0 = aucun, 3 au plus)
    IA_FEWSHOT_CHARS = int(os.environ.get("IA_FEWSHOT_CHARS", "600"))      # longueur maximale du texte d'un exemple (coût en jetons)
    IA_MAX_ANSWER_CHARS = int(os.environ.get("IA_MAX_ANSWER_CHARS", "6000"))   # réponse d'étudiant tronquée au-delà (coût et jetons)
    OCR_ENGINE = os.environ.get("OCR_ENGINE", "auto")            # auto | groq | gemini | tesseract  (auto = Groq si clé, sinon Gemini si clé)
    OCR_FALLBACK = os.environ.get("OCR_FALLBACK", "")            # "tesseract" : secours si le moteur en ligne échoue
    IDENT_HEADER_PCT = int(os.environ.get("IDENT_HEADER_PCT", "28"))  # % haut de la page 1 où chercher nom/prénom/matricule
    EPREUVE_MAX_PAGES = 30
    COPIE_MAX_PAGES = 20
    OCR_ENABLED = os.environ.get("OCR_ENABLED", "1") != "0"      # 0 : les copies restent « Importée » (tests)
    TRAVAIL_PERIME_S = int(os.environ.get("TRAVAIL_PERIME_S", "600"))                  # un travail IA sans nouvelle de son propriétaire depuis ce délai est repris
    TRAVAUX_REPRISE_AU_DEMARRAGE = os.environ.get("TRAVAUX_REPRISE_AU_DEMARRAGE", "1") != "0"
    OCR_ASYNC = os.environ.get("OCR_ASYNC", "1") != "0"          # lecture en arrière-plan (thread)
    ANON_MASK_PCT = int(os.environ.get("ANON_MASK_PCT", "18"))   # % haut de la page 1 masqué (nom) pour un examen anonyme
