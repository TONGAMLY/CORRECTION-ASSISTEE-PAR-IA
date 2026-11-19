"""ACCÈS AUX DONNÉES — seul fichier à brancher sur la base.

Chaque fonction est vide : elle renvoie [] / None / {} et les pages s'affichent alors en « état vide ».
Remplacez le corps de chaque fonction par votre requête SQL ; gardez le NOM de la fonction et les CLÉS du résultat
(décrites dans la docstring) : contrôleurs et templates n'ont alors rien à changer.
Une fonction qui renvoie None pour un objet précis => la page répond 404.

Conventions : les dates/heures sont déjà formatées en texte (« 28/10/2026 »), les notes sont des float,
les statuts sont des codes de services/constants.py (STATUS).
"""

# ───────────────────────── Authentification ─────────────────────────

def authenticate(email, password):
    """F1. Vérifie e-mail + mot de passe (hash !). Compte désactivé => None.
    Renvoie un dict : {id, nom, court, initials, email, role, rattachement}
      role ∈ "administrateur" | "enseignant" | "etudiant" ; court = nom affiché en haut (« M. Ngono ») ;
      initials = « MN » (avatar). Ce dict est stocké tel quel en session."""
    from services import auth_service  # façade : la logique est dans services/auth_service.py
    return auth_service.authenticate(email, password)


def get_badges(user):
    """Pastilles rouges du menu : {"to_validate", "recorrections", "regrades"} (absent ou 0 = pas de pastille)."""
    from models import correction
    from services import exam_service
    if user["role"] == "enseignant":
        return exam_service.badges(user["id"])
    if user["role"] == "etudiant":
        return {"regrades": correction.pending_regrades_count_student(user["id"])}
    return {}


# ───────────────────────── Administrateur ─────────────────────────

def get_admin_dashboard():
    """{stats: [(libellé, valeur, sous-texte, classe_css_ou_"")],
        actions: [(heure, auteur, texte)],
        services: [(nom, code_statut_ou_None, texte_libre_ou_None)]}"""
    from services import admin_service
    return admin_service.dashboard()


def list_users():
    """[{id, nom, email, role, rattachement, last (dernière connexion, texte), actif (bool)}]"""
    from services import user_service  # façade : la logique est dans services/user_service.py
    return user_service.list_users()


def list_teachers():
    """Enseignants : [{id, nom}]"""
    from services import subject_service
    return subject_service.list_teachers()


def list_subjects():
    """[{id, code, nom, annee, profs}]"""
    from services import subject_service
    return subject_service.list_subjects()


def list_exam_types():
    """[{id, nom, description, actif}]"""
    from services import subject_service
    return subject_service.list_types()


def get_settings():
    """{seuil (0-100), moteur, secours, ext (liste : ["PDF","PNG","JPG"]), taille (Mo), lot, modele, prompt,
        retries, conservation (mois), informer (bool)}"""
    from services import settings_service
    return settings_service.get()


def list_journal():
    """[{date, auteur, action, objet, avant, apres}] (récent d'abord)"""
    from services import journal_service
    return journal_service.entries()


# ───────────────────────── Enseignant ─────────────────────────
# Un exam est : {id, titre, domaine, session, statut (BROUILLON|EN_CORRECTION|PUBLIE), copies (int),
#                avancement (0-100), anonyme (bool), date}

def get_teacher_dashboard(teacher_id):
    """{stats: [(libellé, valeur, sous-texte, classe_css)],
        todo: [(titre, sous-titre, libellé_bouton, endpoint_flask)],   ex. ("18 réponses à vérifier", "OCR peu fiable", "Vérifier", "enseignant.to_validate")
        exams: [exam]  (5 derniers),
        batch: {lot, percent, detail} ou None   (traitement en cours, None = carte masquée)}"""
    from services import exam_service
    return exam_service.dashboard(teacher_id)


def list_exams(teacher_id):
    """[exam] de cet enseignant."""
    from services import exam_service
    return exam_service.list_exams(teacher_id)


def get_exam(exam_id, teacher_id):
    """exam ou None (None aussi si l'examen n'appartient pas à cet enseignant)."""
    from services import exam_service
    return exam_service.get_exam(exam_id, teacher_id)


def list_assignable_subjects(teacher_id):
    """Matières affectées à l'enseignant : [{id, code, nom}]"""
    from services import exam_service
    return exam_service.assignable_subjects(teacher_id)


def list_active_exam_types():
    """Types d'examen actifs : [{id, nom}]"""
    from services import exam_service
    return exam_service.active_types()


def list_questions(exam_id):
    """Voir services/question_service.list_questions."""
    from services import question_service
    return question_service.list_questions(exam_id)


def list_copies(exam_id):
    """[{code, statut (IMPORTE|OCR_TERMINE|CORRIGE|VALIDE), reponses (texte), ia (« 14,5 / 20 » ou « — »), final}]"""
    return []


def get_copies_overview(teacher_id):
    """Page « Copies à valider » : {exam: exam|None, copies: [copie, voir list_copies], total, corrigees,
                                     en_attente, ia_en_cours (bool)}"""
    return {"exam": None, "copies": [], "total": 0, "corrigees": 0, "en_attente": 0, "ia_en_cours": False}


def get_detected_questions(exam_id, teacher_id):
    """Analyse de l'épreuve PDF (cache) : voir services/epreuve_service.analysis."""
    from services import epreuve_service
    return epreuve_service.analysis(teacher_id, exam_id)


def get_batch_status(lot):
    """Suivi d'un lot importé (appelé toutes les 2 s par le JS). None => 404.
       {percent (0-100), done, total, steps: [(libellé, "done"|"running"|"waiting")]}"""
    return None


def get_copy(code):
    """Une copie à corriger, ou None :
       {anonyme (bool), pages (int), total_pts, exam_id, exam_titre,
        questions: [{n, type, pts, enonce, statut (VALIDEE|A_VERIFIER|PROPOSEE|A_REVOIR), conf (0-100, confiance OCR),
                     page (page du scan), ocr (texte lu), modele, prompt, tentative,
                     criteres: [(libellé, max, note_ia, note_enseignant, justification_ia)]}]}"""
    return None


def get_publication(teacher_id, exam_id=None):
    """Page de publication, ou None s'il n'y a aucun examen à publier :
       {exam, ready (bool : plus rien de bloquant),
        checks: [(libellé, ok (bool), bloquant (bool))],
        blocked: [(code_copie, motif, code_statut)],
        resume: [(libellé, valeur)]}"""
    return None


def get_report(teacher_id, exam_id=None):
    """Rapports, ou None :
       {exam, moyenne (« 12,8 »), taux (« 71 % »), kpis: [(libellé, valeur, sous-texte)],
        hist: [(tranche « 0-3 », effectif)], quality: [(libellé, valeur)]}"""
    return None


# ───────────────────────── Étudiant ─────────────────────────

def list_student_results(student_id):
    """Notes PUBLIÉES uniquement : [{id, matiere, titre, session, date, note (float), sur, note20, statut (PUBLIE|RECORRECTION)}]"""
    from services import student_service
    return student_service.list_results(student_id)


def get_student_result(student_id, exam_id):
    """Un élément de list_student_results ou None."""
    from services import student_service
    return student_service.get_result(student_id, exam_id)


def list_student_questions(student_id, exam_id):
    """[{id, label, type, note, max, commentaire, pending}]"""
    from services import student_service
    return student_service.list_questions(student_id, exam_id)


def list_regrades(student_id):
    """[{exam, q, date, motif, statut, reponse}]"""
    from services import student_service
    return student_service.list_regrades(student_id)
