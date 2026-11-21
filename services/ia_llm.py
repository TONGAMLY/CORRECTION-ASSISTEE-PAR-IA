"""Appel d'un modèle de langage (texte) qui répond en JSON : Groq ou Gemini, selon les clés présentes dans .env.
Isolé dans ce module pour pouvoir être remplacé dans les tests (`complete_json`)."""
import json

from flask import current_app

from services.ocr_service import OcrError


def engine():
    """groq | gemini | None (aucune clé)."""
    cfg = current_app.config
    e = cfg.get("IA_ENGINE", "auto")
    if e == "groq":
        return "groq" if cfg.get("GROQ_API_KEY") else None
    if e == "gemini":
        return "gemini" if cfg.get("GEMINI_API_KEY") else None
    return "groq" if cfg.get("GROQ_API_KEY") else ("gemini" if cfg.get("GEMINI_API_KEY") else None)


def disponible():
    return engine() is not None


def complete_json(prompt, max_tokens=None, system=None):
    """Envoie `prompt` (les données) avec `system` (les consignes, rôle system), renvoie (objet JSON, texte brut, nom du modèle). Lève OcrError (clé, quota, réseau, réponse illisible)."""
    cfg = current_app.config
    e = engine()
    if e is None:
        raise OcrError("Aucune clé IA : renseignez GROQ_API_KEY (ou GEMINI_API_KEY) dans .env.")
    from services import groq_ocr
    if e == "groq":
        model = cfg.get("GROQ_TEXT_MODEL") or cfg["GROQ_MODEL"]
        try:
            data = groq_ocr._chat(model, prompt, max_tokens, system=system)
            return data, json.dumps(data, ensure_ascii=False), groq_ocr._good_model.get(model, model)
        except OcrError:
            if not cfg.get("GEMINI_API_KEY"):          # secours : Gemini si une clé est présente
                raise
    from services import gemini_ocr
    payload = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"responseMimeType": "application/json", "temperature": 0}}
    if system:
        payload["systemInstruction"] = {"parts": [{"text": system}]}
    data = gemini_ocr._extract_json(gemini_ocr._call(payload))
    return data, json.dumps(data, ensure_ascii=False), cfg["GEMINI_MODEL"]
