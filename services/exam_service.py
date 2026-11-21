"""Règles métier des examens (création, lecture) et stockage du PDF de l'épreuve. Aucun SQL ici."""
import uuid
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from flask import current_app
from sqlalchemy import null
from sqlalchemy.exc import SQLAlchemyError

import db
from models import copie, correction, cours, examen, type_examen
from services import journal_service

SESSIONS = {"NORMALE": "Session normale", "RATTRAPAGE": "Rattrapage"}


def session_label(code):
    return SESSIONS.get(code, "Sans session")


def allowed_sessions(t):
    """Sessions acceptées par un type d'examen : [] (aucune), ['NORMALE'], ['RATTRAPAGE'] ou les deux."""
    return [x for x in (t.sessions or "NORMALE,RATTRAPAGE").split(",") if x in SESSIONS]


def resolve_session(t, demandee, actuelle=None):
    """Session à enregistrer pour ce type. Renvoie (ok, code_ou_None | message)."""
    ok = allowed_sessions(t)
    if not ok:
        return True, None                     # CC, TP… : pas de session
    if len(ok) == 1:
        return True, ok[0]
    if demandee in ok:
        return True, demandee
    if demandee is None or demandee == "":
        return True, ok[0]
    if demandee == actuelle:                  # donnée ancienne, déjà enregistrée : on ne la bloque pas
        return True, actuelle
    return False, "Session non autorisée pour ce type d'examen."


def can_anonymise(t):
    """L'anonymat des copies n'est proposé que pour les types SANS session (CC, TP…)."""
    return not allowed_sessions(t)


def assignable_subjects(teacher_id):
    return [{"id": c.id, "code": c.code, "nom": c.intitule} for c in cours.list_for_user(teacher_id)]


def active_types():
    return [{"id": t.id, "nom": t.libelle, "sessions": allowed_sessions(t)} for t in type_examen.list_active()]


def _fmt_date(d):
    return d.strftime("%d/%m/%Y") if d else "—"


def _exam_dict(row, counts=None):
    e, type_libelle, code, intitule = row
    counts = counts or {}
    total = sum(counts.values())
    done = counts.get("VALIDE", 0) + counts.get("PUBLIE", 0)
    return {
        "id": e.id, "titre": e.titre, "domaine": type_libelle, "type": type_libelle,
        "session": session_label(e.type_session), "statut": e.statut,
        "copies": total, "avancement": round(done * 100 / total) if total else 0, "a_valider": counts.get("CORRIGE", 0),
        "publie": e.statut == "PUBLIE", "date_pub": _fmt_date(e.date_publication), "id_cours": e.cours_id,
        "anonyme": bool(e.anonyme), "date": _fmt_date(e.date_examen),
        "date_iso": e.date_examen.strftime("%Y-%m-%d") if e.date_examen else "", "session_code": e.type_session or "",
        "sessions_ok": allowed_sessions(type_examen.get(e.type_examen_id)),
        "matiere": f"{code} – {intitule}", "description": e.description or "",
        "note_sur": float(e.note_sur), "chemin_epreuve": e.chemin_epreuve,
    }


def list_exams(teacher_id):
    counts = copie.status_counts(teacher_id)
    return [_exam_dict(r, counts.get(r[0].id)) for r in examen.list_by_teacher(teacher_id)]


def get_exam(exam_id, teacher_id):
    row = examen.get_for_teacher(exam_id, teacher_id)
    return _exam_dict(row, copie.status_counts(teacher_id).get(exam_id)) if row else None


def _save_pdf(fichier):
    """Valide puis enregistre le PDF sous un nom généré par le serveur. Renvoie (chemin_relatif, erreur)."""
    if fichier is None or not fichier.filename:
        return None, None  # l'épreuve est facultative
    cfg = current_app.config
    if not fichier.filename.lower().endswith(".pdf"):
        return None, "L'épreuve doit être un fichier PDF."
    flux = fichier.stream
    entete = flux.read(5)
    flux.seek(0, 2)
    taille = flux.tell()
    flux.seek(0)
    if entete != b"%PDF-":
        return None, "Le fichier n'est pas un PDF valide."
    if taille > cfg["MAX_FILE_MB"] * 1024 * 1024:
        return None, f"Le PDF dépasse {cfg['MAX_FILE_MB']} Mo."
    relatif = f"epreuves/{uuid.uuid4().hex}.pdf"  # jamais le nom d'origine
    destination = Path(cfg["UPLOAD_DIR"]) / relatif
    destination.parent.mkdir(parents=True, exist_ok=True)
    fichier.save(destination)
    return relatif, None


def create_exam(teacher_id, form, fichier=None):
    """Crée l'examen en BROUILLON. Renvoie (True, exam_id) ou (False, message)."""
    titre = (form.get("titre") or "").strip()
    if not titre or len(titre) > 255:
        return False, "Le titre est obligatoire (255 caractères maximum)."
    try:
        cours_id = int(form.get("matiere", ""))
        type_id = int(form.get("type", ""))
    except ValueError:
        return False, "Choisissez une matière et un type d'examen."
    if not cours.is_assigned(teacher_id, cours_id):
        return False, "Cette matière ne vous est pas affectée."
    t = type_examen.get(type_id)
    if t is None or not t.actif:
        return False, "Ce type d'examen n'est pas disponible."
    ok_session, session_code = resolve_session(t, form.get("session"))
    if not ok_session:
        return False, session_code
    try:
        note_sur = Decimal((form.get("note_sur") or "20").replace(",", "."))
    except InvalidOperation:
        return False, "La note maximale doit être un nombre."
    if note_sur <= 0 or note_sur > 1000:
        return False, "La note maximale doit être supérieure à 0."
    date_examen = None
    if form.get("date"):
        try:
            date_examen = datetime.strptime(form["date"], "%Y-%m-%d")
        except ValueError:
            return False, "Date invalide."

    chemin, erreur = _save_pdf(fichier)
    if erreur:
        return False, erreur
    try:
        ex = examen.create(cours_id=cours_id, enseignant_id=teacher_id, type_examen_id=type_id, titre=titre,
                           description=(form.get("description") or "").strip() or None, chemin_epreuve=chemin,
                           date_examen=date_examen, type_session=session_code or null(), note_sur=note_sur,      # null() : sinon la valeur par défaut « NORMALE » serait écrite
                           anonyme=bool(form.get("anonyme")) and can_anonymise(t), statut="BROUILLON")
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        if chemin:
            (Path(current_app.config["UPLOAD_DIR"]) / chemin).unlink(missing_ok=True)
        return False, "Création impossible : vérifiez vos affectations."
    journal_service.log(teacher_id, "EXAMEN_CREE", "examen", ex.id, apres=titre)
    return True, ex.id


def my_subjects(teacher_id):
    """« Mes matières » : [{id, code, nom, examens, copies, a_valider}]"""
    exams = list_exams(teacher_id)
    out = []
    for c in cours.list_for_user(teacher_id):
        mine = [e for e in exams if e["id_cours"] == c.id]
        out.append({"id": c.id, "code": c.code, "nom": c.intitule, "examens": len(mine),
                    "copies": sum(e["copies"] for e in mine), "a_valider": sum(e["a_valider"] for e in mine)})
    return out


def delete_exam(teacher_id, exam_id, depuis_historique=False):
    """Supprime l'examen et tout ce qui en dépend (copies, notes, recorrections) ainsi que les fichiers.
    Un examen publié n'est supprimable que depuis l'Historique. Renvoie (ok, message)."""
    ex = examen.get_owned(exam_id, teacher_id)
    if ex is None:
        return False, "Examen introuvable."
    if ex.statut == "PUBLIE" and not depuis_historique:
        return False, "Un examen publié ne peut être supprimé que depuis l'Historique."
    titre, nb = ex.titre, len(copie.files_of_exam(exam_id))
    fichiers = copie.files_of_exam(exam_id) + ([ex.chemin_epreuve, ex.chemin_epreuve + ".analyse.json"] if ex.chemin_epreuve else [])
    try:
        correction.delete_exam_data(exam_id)  # supprime aussi questions et critères
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        return False, "Suppression impossible : l'examen est lié à d'autres données."
    root = Path(current_app.config["UPLOAD_DIR"])
    for rel in fichiers:  # après le commit : un échec disque ne doit pas annuler la base
        try:
            (root / rel).unlink(missing_ok=True)
        except OSError:
            pass
    journal_service.log(teacher_id, "EXAMEN_SUPPRIME", "examen", exam_id, avant=f"{titre} ({nb} copie(s))")
    return True, f"Examen « {titre} » supprimé."


def update_exam(teacher_id, exam_id, form):
    """Onglet « Informations » : titre, session, date, description, anonymat, note maximale. Renvoie (ok, message)."""
    ex = examen.get_owned(exam_id, teacher_id)
    if ex is None:
        return False, "Examen introuvable."
    titre = (form.get("titre") or "").strip()
    if not titre or len(titre) > 255:
        return False, "Le titre est obligatoire (255 caractères maximum)."
    ok_session, session_code = resolve_session(type_examen.get(ex.type_examen_id), form.get("session"), ex.type_session)
    if not ok_session:
        return False, session_code
    date_examen = None
    if form.get("date"):
        try:
            date_examen = datetime.strptime(form["date"], "%Y-%m-%d")
        except ValueError:
            return False, "Date invalide."
    champs = {"titre": titre, "type_session": session_code, "date_examen": date_examen,
              "description": (form.get("description") or "").strip() or None}
    nb_copies = sum(copie.status_counts(teacher_id).get(exam_id, {}).values())
    if ex.statut != "PUBLIE":  # après publication, les notes affichées ne doivent plus bouger
        try:
            note_sur = Decimal((form.get("note_sur") or str(ex.note_sur)).replace(",", "."))
        except InvalidOperation:
            return False, "La note maximale doit être un nombre."
        if note_sur <= 0 or note_sur > 1000:
            return False, "La note maximale doit être supérieure à 0."
        champs["note_sur"] = note_sur
        if not nb_copies:  # l'anonymat se décide avant l'import des copies
            champs["anonyme"] = bool(form.get("anonyme")) and can_anonymise(type_examen.get(ex.type_examen_id))
    avant = f"{ex.titre} | {ex.type_session} | sur {ex.note_sur} | anonyme={bool(ex.anonyme)}"
    for k, v in champs.items():
        setattr(ex, k, v)
    db.commit()
    journal_service.log(teacher_id, "EXAMEN_MODIFIE", "examen", ex.id, avant=avant,
                        apres=f"{ex.titre} | {ex.type_session} | sur {ex.note_sur} | anonyme={bool(ex.anonyme)}")
    return True, "Informations enregistrées."


def dashboard(teacher_id):
    """Contrat de repository.get_teacher_dashboard."""
    from services import ia_service
    exams = list_exams(teacher_id)
    badges_ = badges(teacher_id)
    copies = sum(e["copies"] for e in exams)
    erreurs = 0
    for st in copie.status_counts(teacher_id).values():
        erreurs += st.get("ERREUR", 0)
    en_cours = [e for e in exams if e["statut"] != "PUBLIE"]
    stats = [("Examens", len(exams), f"{len(en_cours)} non publié(s)", ""),
             ("Copies importées", copies, f"{sum(e['avancement'] * e['copies'] for e in exams) // copies if copies else 0} % validées", ""),
             ("À valider", badges_["to_validate"], "réponse(s) proposées par l'IA", "warning" if badges_["to_validate"] else ""),
             ("Recorrections", badges_["recorrections"], "demande(s) d'étudiants", "warning" if badges_["recorrections"] else "")]
    todo = []
    if badges_["to_validate"]:
        todo.append((f"{badges_['to_validate']} réponse(s) à valider", "Notes proposées par l'IA ou à revoir", "Valider", "enseignant.to_validate"))
    if badges_["recorrections"]:
        todo.append((f"{badges_['recorrections']} demande(s) de recorrection", "Des étudiants contestent une note", "Répondre", "enseignant.recorrections"))
    if erreurs:
        todo.append((f"{erreurs} copie(s) en erreur", "Lecture impossible : à relancer", "Voir", "enseignant.to_validate"))
    prets = [e for e in exams if e["statut"] != "PUBLIE" and e["copies"] and e["avancement"] == 100]
    if prets:
        todo.append((f"{len(prets)} examen(s) prêt(s) à publier", "Toutes les copies sont validées", "Publier", "enseignant.publication"))
    batch = None
    for e in exams:
        job = ia_service.status(e["id"])["correction"]
        if job and job["etat"] == "running":
            total = job["total"] or 1
            batch = {"lot": e["titre"], "percent": round(job["done"] * 100 / total), "detail": f"Correction IA : {job['done']} / {job['total']}"}
            break
    return {"stats": stats, "todo": todo, "exams": exams[:5], "batch": batch}


def history(teacher_id):
    """Tous les examens, récents d'abord, avec date de création et de publication."""
    return list_exams(teacher_id)


def badges(teacher_id):
    return {"to_validate": correction.to_validate_count(teacher_id),
            "recorrections": correction.pending_regrades_count_teacher(teacher_id)}
