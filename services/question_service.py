"""Questions de l'examen et barème saisi À LA MAIN par l'enseignant. Aucun SQL ici.
(Corrigé de référence et critères proposés par l'IA : viendront avec la correction automatique.)"""
from decimal import Decimal, InvalidOperation

from sqlalchemy.exc import SQLAlchemyError

import db
from models import bareme, examen
from services import journal_service

TYPES = {"QCM": "QCM", "COURTE": "Réponse courte", "OUVERTE": "Ouverte"}
TYPE_CODES = {v: k for k, v in TYPES.items()} | {k: k for k in TYPES}
MAX_ENONCE = 5000


def parse_points(raw):
    try:
        v = Decimal(str(raw).strip().replace(",", ".")).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None
    return v if 0 < v <= 1000 else None


def list_questions(exam_id):
    """Contrat de la page : [{id, n, type, pts, etat, enonce, a_verifier, origine, criteres:[{id, libelle, points}]}]"""
    crit, corr = bareme.criteres_by_question(exam_id), bareme.corriges_by_question(exam_id)
    exos = {e.id: e for e in bareme.list_exercices(exam_id)}
    out = []
    for q in bareme.list_questions(exam_id):
        e = exos.get(q.exercice_id)
        cs = crit.get(q.id, [])
        total = float(sum(c.points for c in cs))
        k = corr.get(q.id)
        attendu = (k.reponse_attendue or "").strip() if k else ""
        ref = q.reference or str(q.numero)
        out.append({"id": q.id, "n": q.numero, "ref": ref, "exercice_id": q.exercice_id, "ex_n": e.numero if e else None,
                    "ex_titre": e.titre if e else "", "label": label(e.numero if e else None, ref),
                    "type": TYPES.get(q.type, q.type), "pts": total,
                    "etat": "À vérifier" if q.a_verifier else ("Barème à définir" if not cs else ("Corrigé manquant" if not attendu else "Complète")),
                    "enonce": q.enonce, "a_verifier": bool(q.a_verifier), "origine": q.origine,
                    "criteres": [{"id": c.id, "libelle": c.libelle, "points": float(c.points)} for c in cs],
                    "attendu": attendu, "cles": (k.elements_cles or "") if k else "", "consignes": (k.consignes_ia or "") if k else "",
                    "source": k.source if k else None})
    return out


def label(ex_n, ref):
    """« Exercice 2 · question 3 » (ou « Question 3 » pour une question hors exercice)."""
    return f"Exercice {ex_n} · question {ref}" if ex_n else f"Question {ref}"


def structure(exam_id):
    """Les questions groupées par exercice, dans l'ordre du sujet :
    [{id, n, titre, consigne, points, pts, ecart, questions:[...]}]. Une question sans exercice (anciennes données) va
    dans un groupe « Questions » (id None)."""
    qs = list_questions(exam_id)
    groups = [{"id": e.id, "n": e.numero, "titre": e.titre, "consigne": e.consigne or "",
               "points": float(e.points) if e.points is not None else None, "questions": []}
              for e in bareme.list_exercices(exam_id)]
    by_id = {g["id"]: g for g in groups}
    for q in qs:
        g = by_id.get(q["exercice_id"])
        if g is None:
            g = by_id.setdefault(None, {"id": None, "n": None, "titre": "Questions", "consigne": "", "points": None, "questions": []})
            if g not in groups:
                groups.append(g)
        g["questions"].append(q)
    for g in groups:
        g["pts"] = sum(q["pts"] for q in g["questions"])
        g["ecart"] = g["points"] is not None and abs(g["pts"] - g["points"]) > 0.001
    return groups


def _editable(teacher_id, exam_id):
    ex = examen.get_owned(exam_id, teacher_id)
    if ex is None:
        return None, "Examen introuvable."
    if ex.statut == "PUBLIE":
        return None, "Les résultats sont publiés : les questions ne sont plus modifiables."
    return ex, None


def _structure_locked(exam_id):
    return bareme.has_responses(exam_id)


def _commit(teacher_id, action, exam_id, detail=None):
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        return False, "Enregistrement impossible."
    journal_service.log(teacher_id, action, "examen", exam_id, apres=detail)
    return True, None


def create_blank(teacher_id, exam_id, exercice_id=None):
    """Ajoute une question vide à la fin de l'exercice (le dernier par défaut ; l'exercice 1 est créé au besoin).
    -> (True, numéro_global) | (False, message)"""
    ex, err = _editable(teacher_id, exam_id)
    if err:
        return False, err
    exos = bareme.list_exercices(exam_id)
    if exercice_id is not None:
        e = bareme.get_exercice(exam_id, exercice_id)
        if e is None:
            return False, "Exercice introuvable."
    elif exos:
        e = exos[-1]
    else:
        e = bareme.add_exercice(exam_id, "Exercice 1")
    ref = str(len(bareme.questions_of(e.id)) + 1)
    q = bareme.add_question(exam_id, bareme.next_numero(exam_id), "(Nouvelle question — saisissez l'énoncé)", "OUVERTE",
                            exercice_id=e.id, reference=ref)
    q.a_verifier = True
    bareme.renumber(exam_id)                                  # la place dans l'examen suit l'exercice
    ok, err = _commit(teacher_id, "QUESTION_AJOUTEE", exam_id, f"{label(e.numero, ref)}")
    return (True, q.numero) if ok else (False, err)


def create_exercice(teacher_id, exam_id, titre=None):
    """Ajoute un exercice vide à la fin. -> (True, id) | (False, message)"""
    ex, err = _editable(teacher_id, exam_id)
    if err:
        return False, err
    n = len(bareme.list_exercices(exam_id)) + 1
    titre = (titre or "").strip()[:255] or f"Exercice {n}"
    e = bareme.add_exercice(exam_id, titre)
    ok, err = _commit(teacher_id, "EXERCICE_AJOUTE", exam_id, titre)
    return (True, e.id) if ok else (False, err)


def save_exercice(teacher_id, exam_id, exercice_id, form):
    """Titre, énoncé commun et barème annoncé de l'exercice. -> (ok, message)"""
    ex, err = _editable(teacher_id, exam_id)
    if err:
        return False, err
    e = bareme.get_exercice(exam_id, exercice_id)
    if e is None:
        return False, "Exercice introuvable."
    titre = (form.get("titre") or "").strip()
    consigne = (form.get("consigne") or "").strip()
    if not titre or len(titre) > 255:
        return False, "Le titre de l'exercice est obligatoire (255 caractères maximum)."
    if len(consigne) > MAX_ENONCE:
        return False, f"Énoncé commun trop long ({MAX_ENONCE} caractères maximum)."
    raw = (form.get("points") or "").strip()
    pts = parse_points(raw) if raw not in ("", "0") else None
    if raw not in ("", "0") and pts is None:
        return False, "Les points de l'exercice doivent être un nombre supérieur à 0 (ou vides)."
    e.titre, e.consigne, e.points = titre, consigne or None, pts
    ok, err = _commit(teacher_id, "EXERCICE_MODIFIE", exam_id, titre)
    return (True, "Exercice enregistré.") if ok else (False, err)


def delete_exercice(teacher_id, exam_id, exercice_id):
    ex, err = _editable(teacher_id, exam_id)
    if err:
        return False, err
    e = bareme.get_exercice(exam_id, exercice_id)
    if e is None:
        return False, "Exercice introuvable."
    if _structure_locked(exam_id):
        return False, "Des copies ont déjà été lues pour cet examen : la structure ne peut plus changer."
    titre = e.titre
    bareme.delete_exercice(e)
    bareme.renumber(exam_id)
    ok, err = _commit(teacher_id, "EXERCICE_SUPPRIME", exam_id, titre)
    return (True, "Exercice supprimé avec ses questions.") if ok else (False, err)


def save(teacher_id, exam_id, question_id, form):
    """Enregistre énoncé, type et — tant qu'aucun critère n'existe — les points (critère unique « Réponse complète »)."""
    ex, err = _editable(teacher_id, exam_id)
    if err:
        return False, err
    q = bareme.get_question(exam_id, question_id)
    if q is None:
        return False, "Question introuvable."
    enonce = (form.get("enonce") or "").strip()
    if not enonce or len(enonce) > MAX_ENONCE:
        return False, f"L'énoncé est obligatoire ({MAX_ENONCE} caractères maximum)."
    type_q = TYPE_CODES.get(form.get("type", ""))
    if type_q is None:
        return False, "Type de question inconnu."
    q.enonce, q.type, q.a_verifier = enonce, type_q, False  # relue et enregistrée par l'enseignant
    if "ref" in form:
        ref = (form.get("ref") or "").strip()
        if len(ref) > 20:
            db.rollback()
            return False, "Le numéro de la question est trop long (20 caractères maximum)."
        q.reference = ref or q.reference
    try:
        cible = int(form.get("exercice_id") or 0)
    except (TypeError, ValueError):
        cible = 0
    if cible and cible != q.exercice_id:                      # déplacement vers un autre exercice
        e = bareme.get_exercice(exam_id, cible)
        if e is None:
            db.rollback()
            return False, "Exercice introuvable."
        q.exercice_id, q.numero = e.id, bareme.next_numero(exam_id)
        db.get_session().flush()
        bareme.renumber(exam_id)
    if not bareme.criteres_by_question(exam_id).get(q.id) and (form.get("pts") or "").strip():
        pts = parse_points(form["pts"])
        if pts is None:
            db.rollback()
            return False, "Les points doivent être un nombre supérieur à 0."
        bareme.add_critere(q.id, "Réponse complète", pts)
    attendu, cles, consignes = (form.get(k, "").strip() for k in ("attendu", "cles", "consignes"))
    if "attendu" in form:  # le corrigé fait partie du même formulaire
        if max(len(attendu), len(cles), len(consignes)) > MAX_ENONCE:
            db.rollback()
            return False, f"Corrigé trop long ({MAX_ENONCE} caractères maximum par champ)."
        bareme.save_corrige(q.id, attendu or None, cles or None, consignes or None)
    ok, err = _commit(teacher_id, "QUESTION_MODIFIEE", exam_id, f"Q{q.numero}")
    return (True, "Question enregistrée.") if ok else (False, err)


def delete(teacher_id, exam_id, question_id):
    ex, err = _editable(teacher_id, exam_id)
    if err:
        return False, err
    q = bareme.get_question(exam_id, question_id)
    if q is None:
        return False, "Question introuvable."
    if _structure_locked(exam_id):
        return False, "Des copies ont déjà été lues pour cet examen : la structure ne peut plus changer."
    n = q.numero
    bareme.delete_question(q)
    bareme.renumber(exam_id)
    ok, err = _commit(teacher_id, "QUESTION_SUPPRIMEE", exam_id, f"Q{n}")
    return (True, "Question supprimée.") if ok else (False, err)


def add_critere(teacher_id, exam_id, question_id, libelle, points):
    ex, err = _editable(teacher_id, exam_id)
    if err:
        return False, err
    q = bareme.get_question(exam_id, question_id)
    if q is None:
        return False, "Question introuvable."
    libelle = (libelle or "").strip()
    pts = parse_points(points)
    if not libelle or len(libelle) > 1000:
        return False, "Le libellé du critère est obligatoire."
    if pts is None:
        return False, "Les points doivent être un nombre supérieur à 0."
    bareme.add_critere(q.id, libelle, pts)
    ok, err = _commit(teacher_id, "CRITERE_AJOUTE", exam_id, f"Q{q.numero}: {libelle[:80]} ({pts})")
    return (True, "Critère ajouté.") if ok else (False, err)


def update_critere(teacher_id, exam_id, question_id, critere_id, libelle, points):
    ex, err = _editable(teacher_id, exam_id)
    if err:
        return False, err
    q = bareme.get_question(exam_id, question_id)
    c = bareme.get_critere(question_id, critere_id) if q else None
    if c is None:
        return False, "Critère introuvable."
    pts = parse_points(points)
    libelle = (libelle or "").strip()
    if not libelle or pts is None:
        return False, "Libellé et points (supérieurs à 0) obligatoires."
    c.libelle, c.points = libelle, pts
    ok, err = _commit(teacher_id, "CRITERE_MODIFIE", exam_id, f"Q{q.numero}")
    return (True, "Critère modifié.") if ok else (False, err)


def delete_critere(teacher_id, exam_id, question_id, critere_id):
    ex, err = _editable(teacher_id, exam_id)
    if err:
        return False, err
    q = bareme.get_question(exam_id, question_id)
    c = bareme.get_critere(question_id, critere_id) if q else None
    if c is None:
        return False, "Critère introuvable."
    if _structure_locked(exam_id):
        return False, "Des copies ont déjà été lues pour cet examen : le barème ne peut plus changer."
    bareme.delete_critere(c)
    ok, err = _commit(teacher_id, "CRITERE_SUPPRIME", exam_id, f"Q{q.numero}")
    return (True, "Critère supprimé.") if ok else (False, err)


def completeness(exam_id, note_sur):
    """L'examen est « prêt » quand tout est rempli. -> {"complet": bool, "problemes": [str]}"""
    groups = structure(exam_id)
    qs = [q for g in groups for q in g["questions"]]
    pb = []
    if not qs:
        pb.append("Aucune question : ajoutez-en ou importez l'épreuve.")
    for g in groups:
        if g["id"] is not None and not g["questions"]:
            pb.append(f"{g['titre']} : aucune question (ajoutez-en ou supprimez l'exercice).")
        elif g["ecart"]:
            pb.append(f"{g['titre']} : le barème annoncé ({g['points']:g}) ne correspond pas à la somme des questions ({g['pts']:g}).")
    for q in qs:
        nom = q["label"]
        if q["a_verifier"] or not q["enonce"].strip():
            pb.append(f"{nom} : énoncé à relire et à enregistrer.")
        if not q["criteres"]:
            pb.append(f"{nom} : aucun critère de barème.")
        if not q["attendu"]:
            pb.append(f"{nom} : corrigé de référence (réponse attendue) manquant.")
    if qs:
        total = sum(q["pts"] for q in qs)
        if abs(total - float(note_sur)) > 0.001:
            pb.append(f"Le total du barème ({total:g}) doit être égal à la note maximale de l'examen ({float(note_sur):g}).")
    return {"complet": not pb, "problemes": pb}
