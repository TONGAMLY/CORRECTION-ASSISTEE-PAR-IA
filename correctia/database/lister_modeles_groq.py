"""Liste les modèles que VOTRE clé Groq peut utiliser (lit GROQ_API_KEY dans .env).

Usage : python database/lister_modeles_groq.py
Cherchez un modèle qui accepte les images (« vision ») et mettez son identifiant dans .env : GROQ_MODEL=...
"""
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import Config  # noqa: E402

if not Config.GROQ_API_KEY:
    sys.exit("GROQ_API_KEY est absente du fichier .env.")
req = urllib.request.Request("https://api.groq.com/openai/v1/models", headers={
    "Authorization": "Bearer " + Config.GROQ_API_KEY, "User-Agent": "CorrectIA/1.0"})
try:
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read())
except urllib.error.HTTPError as e:
    sys.exit(f"Groq a répondu {e.code} : {e.read().decode('utf-8', 'replace')[:300]}")
except OSError as e:
    sys.exit(f"Groq injoignable : {e}")
print(f"Modèle actuel dans la configuration : {Config.GROQ_MODEL}\n")
for m in sorted(data.get("data", []), key=lambda m: m["id"]):
    mark = "  <-- configuré" if m["id"] == Config.GROQ_MODEL else ""
    print(f"{m['id']:55} contexte {m.get('context_window', '?')}{mark}")
