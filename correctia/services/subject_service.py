"""Matières, types d'examen et affectations (administration). Aucun SQL ici."""
import csv
import io
import re
from datetime import date

from sqlalchemy.exc import IntegrityError

import db
from models import cours, type_examen, utilisateur
from services import journal_service


def academic_years():
    """Années proposées : précédente, en cours, suivante (l'année scolaire commence en septembre)."""
    t = date.today()
    start = t.year if t.month >= 9 else t.year - 1
    return [f"{y}-{y + 1}" for y in (start - 1, start, start + 1)], f"{start}-{start + 1}"


def _short(u):
    return f"{u.prenom} {u.nom}"


def list_teachers():
    return [{"id": u.id, "nom": f"{u.nom} {u.prenom}"} for u in utilisateur.list_by_role("ENSEIGNANT")]


def list_subjects():
    teachers = {u.id: u for u in utilisateur.list_by_role("ENSEIGNANT")}
    out = []
    for c in cours.list_all():
        profs = ", ".join(_short(teachers[i]) for i in cours.user_ids(c.id) if i in teachers)
        out.append({"id": c.id, "code": c.code, "nom": c.intitule, "annee": c.annee_academique or "", "profs": profs or "—"})
    return out


def get_subject(cours_id):
    c = cours.get(cours_id)
    if c is None:
        return None
    ids = cours.user_ids(c.id)
    teachers = {u.id for u in utilisateur.list_by_role("ENSEIGNANT")}
    students = [i for i in ids if i not in teachers]
    return {"id": c.id, "code": c.code, "nom": c.intitule, "annee": c.annee_academique or "",
            "teacher_ids": [i for i in ids if i in teachers], "nb_etudiants": len(students)}


def _enrol_students(cours_id, csv_file, matricules_text):
    """Inscrit les étudiants existants (par matricule) : CSV « matricule ; nom ; prénom » et/ou saisie manuelle."""
    found = set()
    if csv_file is not None and csv_file.filename:
        texte = csv_file.stream.read().decode("utf-8-sig", errors="replace")
        for row in csv.reader(io.StringIO(texte), delimiter=";" if ";" in texte.splitlines()[0] else ","):
            if row and row[0].strip() and row[0].strip().lower() != "matricule":
                found.add(row[0].strip())
    found.update(m for m in re.split(r"[\s,;]+", matricules_text or "") if m)
    ok, unknown = 0, []
    for mat in sorted(found):
        u = utilisateur.get_by_matricule(mat)
        if u is not None and u.role == "ETUDIANT":
            cours.assign(u.id, cours_id)
            ok += 1
        else:
            unknown.append(mat)
    return ok, unknown


def save_subject(auteur_id, cours_id, form, teacher_ids, csv_file=None):
    """Crée (cours_id None) ou modifie une matière. Renvoie (ok, message)."""
    code = (form.get("code") or "").strip().upper()
    intitule = (form.get("intitule") or "").strip()
    annee = (form.get("annee") or "").strip() or None
    if not re.fullmatch(r"[A-Z0-9_-]{2,50}", code):
        return False, "Code invalide (lettres, chiffres, tiret ; ex. INF301)."
    if not intitule:
        return False, "L'intitulé est obligatoire."
    if annee and not re.fullmatch(r"\d{4}-\d{4}", annee):
        return False, "Année académique invalide."
    try:
        if cours_id is None:
            c = cours.create(code, intitule, annee)
        else:
            c = cours.get(cours_id)
            if c is None:
                return False, "Matière introuvable."
            cours.update(c, code, intitule, annee)
        valid = {u.id for u in utilisateur.list_by_role("ENSEIGNANT")}
        wanted = {i for i in teacher_ids if i in valid}
        for uid in wanted:
            cours.assign(uid, c.id)
        for uid in set(cours.user_ids(c.id)) & valid - wanted:  # enseignants retirés (leurs examens restent)
            cours.unassign(uid, c.id)
        ok, unknown = _enrol_students(c.id, csv_file, form.get("matricules"))
        db.commit()
    except IntegrityError:
        db.rollback()
        return False, "Ce code de matière existe déjà."
    journal_service.log(auteur_id, "MATIERE_CREEE" if cours_id is None else "MATIERE_MODIFIEE", "cours", c.id, apres=f"{code} – {intitule}")
    msg = "Matière enregistrée."
    if ok:
        msg += f" {ok} étudiant(s) inscrit(s)."
    if unknown:
        msg += " Matricules inconnus ignorés : " + ", ".join(unknown[:8]) + ("…" if len(unknown) > 8 else "")
    return True, msg


def list_types():
    return [{"id": t.id, "nom": t.libelle, "description": t.description or "", "actif": bool(t.actif)} for t in type_examen.list_all()]


def save_type(auteur_id, type_id, libelle, description, actif):
    libelle = (libelle or "").strip()
    if not libelle:
        return False, "Le libellé est obligatoire."
    try:
        if type_id is None:
            t = type_examen.create(libelle, (description or "").strip() or None, actif, auteur_id)
        else:
            t = type_examen.get(type_id)
            if t is None:
                return False, "Type introuvable."
            avant = "actif" if t.actif else "désactivé"
            t.libelle, t.description, t.actif = libelle, (description or "").strip() or None, actif
        db.commit()
    except IntegrityError:
        db.rollback()
        return False, "Ce type existe déjà."
    journal_service.log(auteur_id, "TYPE_EXAMEN_CREE" if type_id is None else "TYPE_EXAMEN_MODIFIE", "type_examen", t.id,
                        avant=None if type_id is None else avant, apres="actif" if actif else "désactivé")
    return True, "Type d'examen enregistré."


def assign_teacher(auteur_id, teacher_id, cours_id):
    u, c = utilisateur.get_by_id(teacher_id), cours.get(cours_id)
    if u is None or u.role != "ENSEIGNANT" or c is None:
        return False, "Enseignant ou matière introuvable."
    cours.assign(u.id, c.id)
    db.commit()
    journal_service.log(auteur_id, "AFFECTATION", "cours", c.id, apres=f"{u.email} -> {c.code}")
    return True, "Enseignant affecté."
