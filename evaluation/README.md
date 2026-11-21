# Évaluation de la correction IA (P4.2)

Mesure l'accord entre l'IA et un enseignant sur un jeu de réponses notées : écart moyen, biais, corrélation (Pearson, Spearman), taux d'accord.

## Lancer
    flask --app app evaluer-ia evaluation/jeu_synthetique.json [--limite 5] [--tolerance 0.5] [--comparer evaluation/resultats/ANCIEN.json]

Nécessite une clé IA dans `.env`. Le rapport JSON (sans texte des réponses) est écrit dans `evaluation/resultats/` avec la version des prompts dans son nom.
Code de sortie 2 si le rejeu a été interrompu (quota, clé, réseau).

## Format du jeu (JSON)
- `meta` : `nom`, `nature` (`synthetique` ou `reel_anonymise`).
- `questions` : `id`, `enonce`, `consigne`, `type`, `criteres` [`libelle`, `points`], `corrige` {`reponse_attendue`, `elements_cles`, `consignes`}.
- `reponses` : `id`, `copie`, `question`, `texte`, `enseignant` (une note par critère, entre 0 et le max).

## Jeu fourni
`jeu_synthetique.json` : 30 réponses fictives (10 copies, 3 questions), dont des cas pièges (vide, `[?]`, injection de prompt). Les notes « enseignant » sont fixées par application stricte du corrigé : elles servent de test de non-régression, **pas** à mesurer l'accord avec un vrai correcteur.

## Jeu réel
Placez-le dans `evaluation/jeux_prives/` (ignoré par git). Anonymisez : aucun nom, matricule, e-mail. Le texte est envoyé à Groq/Gemini pendant le rejeu. Visez 30 à 50 copies notées par l'enseignant.
