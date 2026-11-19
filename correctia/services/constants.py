"""Constantes de l'application (pas des données : libellés et codes du cahier des charges §10)."""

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
