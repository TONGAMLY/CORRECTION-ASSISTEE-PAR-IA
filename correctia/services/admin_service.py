"""Tableau de bord administrateur. Aucun SQL ici."""
from flask import current_app
from sqlalchemy import text

import db
from models import copie, examen, journal, utilisateur
from services import journal_service


def _db_ok():
    try:
        db.get_session().execute(text("SELECT 1"))
        return True
    except Exception:
        db.rollback()
        return False


def _engine_label(name, cfg):
    if name == "groq":
        return bool(cfg.get("GROQ_API_KEY")), f"Groq · {cfg.get('GROQ_MODEL')}"
    if name == "gemini":
        return bool(cfg.get("GEMINI_API_KEY")), "Gemini"
    return True, "Tesseract (local)"


def _ia_status():
    cfg = current_app.config
    eng = cfg.get("IA_ENGINE", "auto")
    if eng == "auto":
        eng = "groq" if cfg.get("GROQ_API_KEY") else "gemini"
    ok, label = _engine_label(eng, cfg)
    return ("OK", None) if ok else (None, f"Clé API absente ({label})")


def _ocr_status():
    cfg = current_app.config
    if not cfg.get("OCR_ENABLED", True):
        return None, "Désactivé"
    eng = cfg.get("OCR_ENGINE", "auto")
    if eng == "auto":
        eng = "groq" if cfg.get("GROQ_API_KEY") else ("gemini" if cfg.get("GEMINI_API_KEY") else "tesseract")
    ok, label = _engine_label(eng, cfg)
    return ("OK", None) if ok else (None, f"Clé API absente ({label})")


def dashboard():
    roles = utilisateur.count_by_role()
    n_ex = examen.count_by_status()
    copies = copie.count_by_status()
    pending = journal.pending_reset_requests()
    stats = [("Utilisateurs actifs", sum(a for _, a in roles.values()), f"{roles.get('ENSEIGNANT', (0, 0))[1]} enseignants · {roles.get('ETUDIANT', (0, 0))[1]} étudiants", ""),
             ("Examens", sum(n_ex.values()), f"{n_ex.get('PUBLIE', 0)} publiés · {n_ex.get('EN_CORRECTION', 0)} en correction", ""),
             ("Copies importées", sum(copies.values()), f"{copies.get('VALIDE', 0) + copies.get('PUBLIE', 0)} validées · {copies.get('ERREUR', 0)} en erreur",
              "danger" if copies.get("ERREUR") else ""),
             ("Mots de passe oubliés", len(pending), "demande(s) à traiter" if pending else "aucune demande", "warning" if pending else "")]
    actions = [(e["date"], e["auteur"], f"{e['action']} · {e['objet']}") for e in journal_service.entries(limite=8)]
    ia, ia_txt = _ia_status()
    ocr, ocr_txt = _ocr_status()
    services = [("Base de données", "OK" if _db_ok() else "ERREUR", None), ("Lecture OCR", ocr, ocr_txt), ("Correction par IA", ia, ia_txt)]
    return {"stats": stats, "actions": actions, "services": services, "pending": len(pending)}
