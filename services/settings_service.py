"""Réglages modifiables par l'administrateur. Stockés dans `parametre`, appliqués à la configuration de l'application.
Les clés API ne passent JAMAIS par ici (elles restent dans .env)."""
import time

from flask import current_app

import db
from models import parametre
from services import journal_service

ENGINES = ("auto", "groq", "gemini", "tesseract")
# clé de formulaire : (clé Config, type, minimum, maximum, valeur par défaut)
FIELDS = {
    "seuil_confiance_ocr": ("OCR_THRESHOLD", int, 0, 100),
    "taille": ("MAX_FILE_MB", int, 1, 200),
    "lot": ("MAX_BATCH", int, 1, 500),
    "retries": ("GROQ_RETRIES", int, 0, 5),
    "conservation": (None, int, 1, 120),
}
TEXT_FIELDS = {"moteur": "OCR_ENGINE", "modele": "GROQ_MODEL", "secours": None, "prompt": None}
DEFAULTS_EXTRA = {"conservation": 24, "informer": 1, "prompt": "v1", "secours": "tesseract"}
_cache = {"t": 0.0}


def _stored():
    try:
        return parametre.all_values()
    except Exception:  # table absente (base non migrée) : on garde la configuration du .env
        db.rollback()
        return {}


def get():
    """Contrat de la page Paramètres."""
    cfg, st = current_app.config, _stored()

    def val(key, conf_key, default=None):
        if key in st:
            return st[key]
        return cfg.get(conf_key, default) if conf_key else DEFAULTS_EXTRA.get(key, default)

    return {
        "seuil": int(val("seuil_confiance_ocr", "OCR_THRESHOLD", 65)), "moteur": val("moteur", "OCR_ENGINE", "auto"),
        "secours": val("secours", None, "tesseract"), "ext": [e.upper() for e in cfg.get("ALLOWED_EXT", ())],
        "taille": int(val("taille", "MAX_FILE_MB", 20)), "lot": int(val("lot", "MAX_BATCH", 100)),
        "modele": val("modele", "GROQ_MODEL", ""), "prompt": val("prompt", None, "v1"),
        "retries": int(val("retries", "GROQ_RETRIES", 3)), "conservation": int(val("conservation", None, 24)),
        "informer": str(val("informer", None, 1)) in ("1", "True", "true", "on"),
        "moteurs": ENGINES,
    }


def apply():
    """Reporte les valeurs enregistrées dans current_app.config (appelé après enregistrement et périodiquement)."""
    cfg, st = current_app.config, _stored()
    for key, (conf_key, typ, lo, hi) in FIELDS.items():
        if conf_key and key in st:
            try:
                cfg[conf_key] = max(lo, min(hi, typ(st[key])))
            except ValueError:
                pass
    for key, conf_key in TEXT_FIELDS.items():
        if conf_key and st.get(key):
            cfg[conf_key] = st[key]
    _cache["t"] = time.monotonic()


def refresh_if_needed(every=30):
    """Les autres processus (plusieurs workers) relisent la base au plus toutes les `every` secondes."""
    if time.monotonic() - _cache["t"] > every:
        _cache["t"] = time.monotonic()
        apply()


def save(user_id, form):
    """Valide puis enregistre. Renvoie (ok, message)."""
    new = {}
    for key, (_conf, typ, lo, hi) in FIELDS.items():
        raw = (form.get(key) or "").strip()
        try:
            n = typ(raw)
        except ValueError:
            return False, f"Valeur invalide pour « {key} »."
        if not lo <= n <= hi:
            return False, f"« {key} » doit être compris entre {lo} et {hi}."
        new[key] = n
    moteur, secours = form.get("moteur", "auto"), form.get("secours", "tesseract")
    if moteur not in ENGINES or secours not in ENGINES + ("aucun",):
        return False, "Moteur OCR inconnu."
    new.update(moteur=moteur, secours=secours, modele=(form.get("modele") or "").strip()[:120],
               prompt=(form.get("prompt") or "v1").strip()[:20] or "v1", informer=1 if form.get("informer") else 0)
    avant = get()
    for key, value in new.items():
        parametre.set_value(key, value, user_id)
    db.commit()
    apply()
    changes = [f"{k}: {avant.get(_form_to_get(k))} → {v}" for k, v in new.items() if str(avant.get(_form_to_get(k))) != str(v)]
    journal_service.log(user_id, "PARAMETRES_MODIFIES", "parametre", apres="; ".join(changes)[:1000] or "aucun changement")
    return True, "Paramètres enregistrés."


def _form_to_get(key):
    return {"seuil_confiance_ocr": "seuil"}.get(key, key)
