"""Statistiques d'un examen et export CSV (ouvrable dans Excel). Aucun SQL ici. PDF : impression du navigateur."""
from models import copie, correction, examen
from services import copy_service, exam_service

fmt = copy_service.fmt


def get(teacher_id, exam_id=None):
    exams = [e for e in exam_service.list_exams(teacher_id) if e["copies"]]
    exam = next((e for e in exams if e["id"] == exam_id), exams[0] if exams else None)
    if exam is None:
        return None
    ex = examen.get_owned(exam["id"], teacher_id)
    note_sur = float(ex.note_sur)
    stats, bareme = correction.copy_stats(ex.id), correction.bareme_total(ex.id)
    notes = [copy_service._scaled(stats[c.id]["fin"], bareme, note_sur) for c in copie.list_by_exam(ex.id)
             if c.statut in ("VALIDE", "PUBLIE") and c.id in stats and stats[c.id]["fin"] is not None]
    q = correction.quality_stats(ex.id)
    n = len(notes)
    moy = sum(notes) / n if n else None
    taux = sum(1 for x in notes if x >= note_sur / 2) * 100 / n if n else None
    hist = []
    if notes:
        largeur = note_sur / 5
        for i in range(5):
            lo, hi = i * largeur, (i + 1) * largeur
            eff = sum(1 for x in notes if lo <= x < hi or (i == 4 and x == note_sur))
            hist.append((f"{fmt(lo)}-{fmt(hi)}", eff))
    pct = lambda a: f"{round(a * 100 / q['n'])} %" if q["n"] else "—"
    return {"exam": exam, "moyenne": fmt(moy), "taux": f"{round(taux)} %" if taux is not None else "—",
            "kpis": [("Copies", exam["copies"], f"{n} notes validées", ""), ("Moyenne", fmt(moy), f"sur {fmt(note_sur)}", ""),
                     ("Taux de réussite", f"{round(taux)} %" if taux is not None else "—", f"note ≥ {fmt(note_sur / 2)}", ""),
                     ("Meilleure / plus basse", f"{fmt(max(notes))} / {fmt(min(notes))}" if notes else "—", "", "")],
            "hist": hist,
            "quality": [("Réponses lues", q["n"]), ("Lecture fiable", pct(q["lues"])), ("Lecture à vérifier", pct(q["a_verifier"])),
                        ("Confiance OCR moyenne", f"{fmt(q['confiance'])} %" if q["confiance"] is not None else "—"),
                        ("Réponses à revoir", pct(q["a_revoir"])), ("Corrigées par l'enseignant", pct(q["manuelles"])),
                        ("Écart moyen IA / final", f"{fmt(q['ecart'], 2)} pt" if q["ecart"] is not None else "—")],
            "choices": [{"id": e["id"], "titre": e["titre"]} for e in exams]}


def export_rows(teacher_id, exam_id):
    """(titre, [en-têtes], [lignes]) du détail des notes d'un examen, ou None. Les notes ne sont exportées qu'une fois validées."""
    ex = examen.get_owned(exam_id, teacher_id)
    if ex is None:
        return None
    rows = []
    for c in copy_service.copies_of_exam(exam_id, teacher_id):
        if c["statut"] in ("VALIDE", "PUBLIE"):
            rows.append([c["code"], c["etudiant"] if c["identifie"] else "", c["final"].replace(" / ", "/") if c["final"] != "—" else "", c["statut"]])
    return ex.titre, ["Copie", "Étudiant", "Note", "Statut"], rows
