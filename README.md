<p align="center"><img src="static/img/aicia-logo.png" alt="AICIA" width="260"></p>

# AICIA — Front-end (Flask + Jinja2 + Bootstrap 5)

Front complet des 4 espaces (connexion, administrateur, enseignant, étudiant) du cahier des charges, sans données : tout vient de `services/repository.py`.
Respecte l'architecture MVC du projet : les contrôleurs sont déjà en place, il reste à brancher `services/repository.py` sur la base.

## Lancer
> Installation complète pas à pas : voir [INSTALLATION.md](INSTALLATION.md).

```bash
pip install -r requirements.txt
flask --app app run --debug        # http://127.0.0.1:5000
python -m pytest tests             # tests de fumée sur les pages vides (200 / 404 / 403)
```
La connexion fonctionne dès que `repository.authenticate` est implémentée.
Bootstrap est fourni en local (`static/vendor/`) : aucun CDN, fonctionne hors ligne.

## Structure
```
app.py                  fabrique Flask, menu par rôle (NAV), filtre « fr », pages d'erreur
config.py               paramètres (extensions, taille, seuil OCR) — secrets dans .env
controllers/            1 blueprint par rôle ; _guards.py = droits par rôle + route générique POST /action/<nom>
services/repository.py  SEUL fichier à brancher sur la base : fonctions vides + forme des données (docstrings)
services/constants.py   rôles et statuts (libellés/couleurs)
templates/              base.html (layout) · _macros.html (badge, stat, header, pager…) · auth/ admin/ enseignant/ etudiant/
static/css/app.css      thème (variables en tête de fichier) · static/js/app.js (comportements data-*)
tests/test_front.py
```

## Brancher la base de données (marche à suivre)
Il n'y a **plus aucune donnée fictive**. Tant que `services/repository.py` est vide, toutes les pages s'affichent en « état vide ».
1. Ouvrez `services/repository.py` : chaque fonction décrit en docstring la forme exacte attendue (clés des dictionnaires).
2. Commencez par `authenticate(email, password)` (hash du mot de passe) : sans elle personne ne peut se connecter. Puis `get_badges`, et les fonctions de l'espace voulu.
3. Remplacez le corps de chaque fonction par votre requête, **en gardant le nom et les clés** : contrôleurs et templates ne changent pas. Une fonction qui renvoie `None` pour un objet précis => page 404.
4. Mettez les identifiants de la base dans un `.env` (jamais dans le code) et lisez-les dans `config.py`.
5. Les formulaires : voir le tableau ci-dessous (route générique à remplacer action par action).

### Actions (formulaires) à implémenter
| Rôle | Action | Règles |
|---|---|---|
| admin | `enregistrer_utilisateur`, `affecter_enseignant`, `enregistrer_parametres` | R12 (seuil OCR) |
| enseignant | `creer_examen`, `enregistrer_examen`, `supprimer_examen` | R11 confirmation |
| enseignant | `enregistrer_question`, `proposer_corrige_ia`, `importer_epreuve` | R6 |
| enseignant | `importer_copies`, `lancer_correction_ia` | F4, R5 |
| enseignant | `corriger_texte_ocr`, `valider_note`, `enregistrer_note`, `rejeter_note`, `valider_copie` | R3, R7, R9, R10, R14 |
| enseignant | `publier_resultats` | R8 (refus si une note non validée) |
| étudiant | `demander_recorrection`, `changer_mot_de_passe` | motif obligatoire |

Autre contrat : `GET /enseignant/lots/<n>/statut` renvoie `{percent, done, total, steps:[[libellé, done|running|waiting]]}` (suivi d'un lot, interrogé toutes les 2 s). Les statuts (`CORRIGE`, `A_VERIFIER`…) sont ceux du §10, centralisés dans `STATUS`.

## Ce que fait déjà le front (à doubler côté serveur)
Contrôle des fichiers (extension/taille/nombre), note bornée 0…max et totaux recalculés en direct (R3, R14), motif obligatoire au rejet (R7) et à la recorrection, confirmation avant toute suppression (R11), blocage du bouton Publier tant que tout n'est pas validé (R8), filtres de tableaux. **Toute règle doit être revérifiée côté serveur.**

## Points à savoir
- L'image de la copie scannée est simulée en CSS (`.scan` dans `enseignant/copy.html`) : remplacer par `<img>`.
- Pagination et exports PDF/Excel : boutons/maquettes seulement (F15, A4 à faire).
- Boutons « Copie précédente / suivante » : liens vides (`#`) à relier à la copie voisine.

## OCR des épreuves (détection des questions)
`pip install -r requirements.txt` installe PyMuPDF, pytesseract et Pillow. Un PDF contenant du texte est lu directement ;
un PDF scanné nécessite **Tesseract** : Windows → installateur UB-Mannheim (cocher la langue *French*), puis dans `.env` :
`TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe` (et éventuellement `OCR_LANG=fra+eng`).

## Lecture des copies
Chaque fichier importé (PNG, JPG ou PDF) est une copie. En arrière-plan : pages → OCR (Tesseract) → découpage par
repères « Question N » / « N) » → une réponse par question, avec sa confiance (seuil `OCR_THRESHOLD`, 65 %).
Examen anonyme : le haut de la page 1 (`ANON_MASK_PCT`, 18 %) est masqué avant l'OCR et seule l'image masquée est servie.
Variables `.env` utiles : `OCR_ENABLED=0` (désactive la lecture), `OCR_ASYNC=0` (lecture dans la requête), `OCR_DPI`.

## Lecture des copies manuscrites avec Groq
1. Créez une clé sur console.groq.com puis ajoutez dans `.env` : `GROQ_API_KEY=...` (jamais dans le code ni sur GitHub).
   Avec `OCR_ENGINE=auto` (défaut), l'appli utilise Groq si `GROQ_API_KEY` est présente, sinon Gemini si `GEMINI_API_KEY` l'est, sinon Tesseract.
2. Modèle : `GROQ_MODEL=qwen/qwen3.8-27b` (défaut, en préversion) — modèle vision de Groq ouvert à tous les comptes ; Llama 4 Scout/Maverick sont arrêtés et Qwen 3.6 est réservé à certains comptes. Si le modèle est introuvable pour votre clé, l'appli essaie les autres (`GROQ_FALLBACK=0` pour l'interdire). `python database/lister_modeles_groq.py` liste les modèles autorisés pour votre clé.
   Réglages : `GROQ_PAGES_PER_CALL` (1 à 3 pages par requête), `GROQ_MAX_SIDE` (taille des images envoyées, 1400 px), `GROQ_RETRIES`
   (nouveaux essais sur 429/5xx, en attendant le délai demandé par Groq), `GROQ_REASONING_EFFORT` (`none` = rapide), `GROQ_TEXT_MODEL`
   (modèle du rattachement aux questions, par défaut le même), `OCR_FALLBACK=tesseract` (secours si Groq échoue).
3. Chaque copie : identité (en-tête de la page 1) → transcription page par page en blocs → rattachement des blocs aux questions
   par exercice (appel texte seul : le modèle renvoie des numéros de blocs, il ne recopie rien).
4. **Limites du forfait gratuit** : ~8 000 jetons par minute et ~200 000 par jour pour Qwen (valeurs à vérifier sur console.groq.com) :
   comptez 10 à 15 copies par jour, avec des pauses automatiques entre les pages. Une limite journalière atteinte est signalée sur la copie.
5. **Confidentialité** : les pages de copies sont envoyées à Groq ; vérifiez ses conditions d'utilisation avant d'envoyer de vraies copies.
   Pour un examen anonyme, l'image envoyée est déjà masquée (en-tête de la page 1).

## Lecture des copies manuscrites avec Gemini (alternative)
1. Créez une clé sur Google AI Studio puis ajoutez dans `.env` : `GEMINI_API_KEY=...` (jamais dans le code ni sur GitHub).
2. Optionnel : `GEMINI_MODEL=gemini-2.5-flash` (défaut), `GEMINI_RETRIES=1` (nouveaux essais sur erreur temporaire 503/429), `GEMINI_FALLBACK=1` (essaie `gemini-3.8-flash`, `gemini-3.6-flash`… si le modèle choisi est introuvable ou surchargé ; désactivé par défaut), `OCR_FALLBACK=tesseract` (secours si Gemini échoue), `OCR_ENGINE=auto|groq|gemini|tesseract`.
3. **Confidentialité** : sur l'offre gratuite de l'API, Google peut utiliser les contenus envoyés pour améliorer ses produits ;
   l'offre payante (compte de facturation lié) ne le fait pas. Pour de vraies copies, préférez l'offre payante.
   Pour un examen anonyme, l'image envoyée est déjà masquée (en-tête de la page 1).

## Lecture directe par Gemini et reconnaissance de l'étudiant
Avec une clé `GEMINI_API_KEY`, chaque copie fait deux appels : (1) le haut de la page 1 → nom, prénom, matricule ;
(2) toutes les pages + la liste des questions de l'examen → une réponse par question, même si l'étudiant numérote autrement.
L'étudiant est reconnu **à la publication** (et non à la lecture ni à la correction) en comparant « nom + prénom » (insensible à la casse,
aux accents et à l'ordre) aux comptes étudiants (il n'y a pas d'inscription à une matière) ; en cas de doute ou d'ambiguïté la copie reste « à identifier » (page Identifier les copies).
Examen anonyme : le nom n'est lu que pour remplir `correspondance_anonyme` ; l'enseignant ne le voit jamais.
**Migration à appliquer** : `python database/appliquer_sql.py database/migrations/004_identification_auto.sql`
(autorise la valeur `AUTO` pour `copie.mode_identification`). Sans elle, la lecture marche mais l'identification automatique est ignorée.

## Exercices et questions
Une épreuve est découpée en **exercices** (table `exercice`), chacun avec son énoncé commun, son barème annoncé et ses
questions ; la numérotation des questions repart à 1 dans chaque exercice (`question.reference` = numéro imprimé,
`question.numero` = rang interne dans l'examen). Le parseur (`services/subject_parser.py`) reconnaît « Exercice 2 »,
« Exo », « Problème », « Partie A » (sous-partie d'un exercice) puis les questions « 1. », « 2) », « 1.1 », « Question 3 » ;
une question numérotée n'est acceptée que si elle suit la logique du groupe, donc deux exercices ne se mélangent plus.
À la lecture des copies, Gemini reçoit la structure par exercice et la segmentation Tesseract suit les en-têtes
« Exercice N » (ou la numérotation qui repart à 1). Écran « Questions et barème » : exercices et questions à gauche,
édition d'un exercice (titre, énoncé commun, barème annoncé) ou d'une question à droite.
**Migration à appliquer** : `python database/appliquer_sql.py database/migrations/005_exercices.sql`
(rejouable ; les examens existants reçoivent un « Exercice 1 » qui contient toutes leurs questions).

## Correction IA (à brancher par le module dédié)
Le bouton « Lancer la correction IA » de la page « Copies à valider » envoie `POST /enseignant/action/lancer_correction_ia`
(champ `examen` si un examen est filtré). Il est simulé : le contrôleur générique répond par un message d'information.
À remplacer par une vraie route qui traite les copies `OCR_TERMINE` (réponses dans `reponse_etudiant`, barème dans
`critere_bareme`, corrigés dans `corrige_reference`) et passe la copie à `CORRIGE`.


## Correction par l'IA

L'IA **propose**, l'enseignant **décide** : aucune note n'est finale tant qu'elle n'est pas validée.

- **Corrigés** (onglet « Questions et barème ») : « ✦ Proposer un corrigé (IA) » rédige la réponse attendue et les éléments clés d'une question ;
  « ✦ Proposer les corrigés manquants » le fait pour toutes les questions qui n'en ont pas (en arrière-plan). Un corrigé proposé est
  signalé « Proposé par l'IA » jusqu'à ce que vous l'enregistriez. Aucun corrigé existant n'est remplacé sans confirmation.
- **Correction** : « ✦ Lancer la correction IA » (en-tête de l'examen) note chaque réponse, critère par critère, avec un commentaire
  et une justification. Il faut un examen complet (questions, barème, corrigés) et des copies lues. Le travail tourne en arrière-plan ;
  on peut quitter la page. « Recorriger tout (IA) » (onglet Copies) reprend aussi les propositions non validées.
  Sur une copie : « Corriger la copie (IA) », « Recorriger (IA) » par réponse.
- **Relecture** : sur la page d'une copie, modifiez les points et commentaires, puis « Valider la réponse » ; « Valider les propositions
  fiables » valide d'un coup tout sauf les réponses « À revoir » (confiance de l'IA < 60 %, lecture à confirmer, texte modifié après la correction).
  Une réponse validée peut être rouverte. Une copie dont toutes les réponses sont validées passe à « Validée ».
- Une réponse vide reçoit 0 sans appel à l'IA. Une réponse validée n'est jamais recorrigée par l'IA.
- Chaque appel est conservé (table `evaluation_ia` : prompt, réponse, modèle) et chaque modification de note par l'enseignant est
  historisée (`version_note`) ; les actions sont inscrites au journal.
- Moteur : `IA_ENGINE=auto` (Groq si `GROQ_API_KEY`, sinon Gemini). Le modèle est `GROQ_TEXT_MODEL` (sinon `GROQ_MODEL`).
  Les textes des réponses et des énoncés sont envoyés au fournisseur choisi : vérifiez sa politique de confidentialité.
  Le forfait gratuit de Groq limite les jetons par minute et par jour : une grosse promotion peut être ralentie ou s'arrêter sur un message de quota
  (relancez ensuite : seules les réponses non corrigées sont reprises).

### Identification de l'étudiant, publication et espace étudiant

- **Identification, à la publication** : ni la lecture ni la correction n'affectent plus la copie à un étudiant. Quand l'enseignant clique sur
  « Publier les résultats », l'application lit le nom et le prénom (ou le matricule) de l'en-tête de la page 1 de chaque copie pas encore
  rattachée, les compare aux comptes étudiants actifs (insensible aux accents, à la casse et à l'ordre nom/prénom) et affecte la copie à
  l'étudiant reconnu — seulement si la correspondance est sûre et si cet étudiant n'a pas déjà une autre copie. Examen anonyme : le lien est
  d'abord écrit dans la table de correspondance (l'enseignant ne voit jamais le nom), puis la copie est désanonymisée. Si une copie ne peut pas
  être rattachée, **rien n'est publié** : le message liste les codes de ces copies ; l'enseignant les identifie à la main (page « Identifier les
  copies », par matricule) puis relance la publication. Avec beaucoup de copies, le rattachement tourne en arrière-plan et la page se met à jour.
- **Publication** (menu « Publication ») : possible quand toutes les copies sont sans erreur et toutes les réponses validées.
  La publication rattache les copies aux étudiants, les désanonymise et rend les notes visibles.
- **Anonymat et types d'examen** : l'option « Examen anonyme » n'est active que pour les types sans session (CC, TP… : voir migration 006) ;
  pour les types à session normale/rattrapage elle reste visible mais désactivée.
- **Espace étudiant** : l'étudiant voit uniquement ses notes publiées (note sur le barème de l'examen, détail par question avec les points
  par critère et les commentaires) et peut demander la recorrection d'une question (motif obligatoire, une demande en cours par question) ;
  l'enseignant la traite dans « Recorrections ».
