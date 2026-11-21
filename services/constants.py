"""Constantes de l'application (pas des données : libellés et codes du cahier des charges §10)."""

def copie_verrouillee(copie_statut, examen_statut):
    """Une copie n'est plus modifiable une fois publiée (copie ou examen), SAUF si l'enseignant a accepté une demande de recorrection :
    elle est alors rouverte (« EN_RECORRECTION ») jusqu'à ce qu'il termine la recorrection."""
    if copie_statut == "EN_RECORRECTION":
        return False
    return copie_statut == "PUBLIE" or examen_statut == "PUBLIE"


ROLES = {"administrateur": "Administrateur", "enseignant": "Enseignant", "etudiant": "Étudiant"}

# Code de statut stocké en base -> (libellé affiché, couleur Bootstrap)
STATUS = {
    "BROUILLON": ("Brouillon", "secondary"), "EN_CORRECTION": ("En correction", "warning"), "PUBLIE": ("Publié", "success"),
    "IMPORTE": ("Importée", "secondary"), "OCR_TERMINE": ("OCR terminée", "info"), "CORRIGE": ("Corrigée", "primary"),
    "VALIDE": ("Validée", "success"),
    "A_VERIFIER": ("À vérifier", "warning"), "PROPOSEE": ("Proposée", "primary"), "A_REVOIR": ("À revoir", "danger"),
    "VALIDEE": ("Validée", "success"),
    "ACTIF": ("Actif", "success"), "DESACTIVE": ("Désactivé", "secondary"),
    "OK": ("Opérationnel", "success"), "ERREUR": ("Erreur", "danger"), "EN_RECORRECTION": ("En recorrection", "warning"),
    "EN_ATTENTE": ("En attente", "warning"), "ACCEPTEE": ("Acceptée", "success"), "REFUSEE": ("Refusée", "danger"),
    "EN_COURS": ("En cours", "primary"), "TERMINE": ("Terminé", "success"), "RECORRECTION": ("Recorrection demandée", "warning"),
}
