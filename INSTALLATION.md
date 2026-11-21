# AICIA — Installation complète (de zéro)

AICIA (Assisting In Correction IA) : plateforme Flask + MySQL de correction d'examens assistée par IA.

## 1. Prérequis
| Outil | Version | Rôle |
|---|---|---|
| Python | 3.10 ou plus | exécute l'application |
| MySQL Server | 8.0.16 ou plus | base de données `correction_ia` |
| Git | récent | récupérer le projet |
| Clé API Groq (gratuite) | — | lecture des copies manuscrites et correction IA ([console.groq.com](https://console.groq.com)) |
| Tesseract OCR | facultatif | secours pour lire des sujets scannés |

## 2. Récupérer le projet
```bash
git clone https://github.com/TONGAMLY/CORRECTION-ASSISTEE-PAR-IA.git
cd CORRECTION-ASSISTEE-PAR-IA
```

## 3. Environnement Python
Windows (PowerShell) :
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install pytest
```
Si PowerShell refuse l'activation (« l'exécution de scripts est désactivée ») : `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, puis relancez la commande.

Linux / macOS :
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install pytest
```

## 4. Configuration (fichier `.env`, jamais publié)
```bash
copy .env.example .env        # Windows   (Linux/macOS : cp .env.example .env)
```
Ouvrez `.env` et renseignez :
- `SECRET_KEY` : une longue chaîne aléatoire (`python -c "import secrets; print(secrets.token_hex(32))"`)
- `DATABASE_URL=mysql+pymysql://root:MOT_DE_PASSE@localhost:3306/correction_ia?charset=utf8mb4`
- `GROQ_API_KEY=` votre clé Groq (ou `GEMINI_API_KEY` pour Gemini)
- `TESSERACT_CMD=` chemin de tesseract.exe (seulement si installé)

## 5. Créer la base de données
Le fichier `database/schema.sql` crée la base `correction_ia`, toutes les tables, règles, déclencheurs et données de départ (types d'examen). Il contient déjà les migrations : ne rejouez pas `database/migrations/*`.
```bash
mysql -u root -p < database/schema.sql
```
PowerShell n'accepte pas `<` : utilisez `cmd /c "mysql -u root -p < database\schema.sql"` ou importez le fichier avec MySQL Workbench (File > Run SQL Script).

## 6. Créer le premier compte administrateur
Aucun mot de passe par défaut n'est fourni.
```bash
flask --app app creer-admin
```
Répondez aux questions (e-mail, nom, prénom, mot de passe).

## 7. Lancer l'application
```bash
flask --app app run --debug
```
Ouvrez http://127.0.0.1:5000 et connectez-vous avec le compte administrateur.

## 8. Premiers pas dans l'application
1. **Administrateur** : créer les matières, les types d'examen, les comptes enseignants et étudiants, affecter les matières aux enseignants.
2. **Enseignant** : *Mes examens* > *Nouvel examen* > importer l'épreuve PDF (exercices et questions détectés) > barème et corrigés (corrigés proposables par l'IA) > *Importer des copies* > *Correction IA* > valider > *Publier*.
3. **Étudiant** : consulte ses résultats publiés et peut demander une recorrection.

## 9. Vérifier l'installation
```bash
python -m pytest tests
```

## 10. Mise à jour d'une base existante
Si vous aviez installé une ancienne version, appliquez les migrations manquantes dans l'ordre :
```bash
python database/appliquer_sql.py database/migrations/004_identification_auto.sql
python database/appliquer_sql.py database/migrations/005_exercices.sql
python database/appliquer_sql.py database/migrations/006_sessions_par_type.sql
python database/appliquer_sql.py database/migrations/007_travaux_et_limitation.sql
```
La migration 007 ajoute `travail_ia` (suivi persistant des travaux IA) et `tentative_ip` (limitation par adresse IP). Sans elle, la correction IA et la connexion échouent.

## 11. Problèmes fréquents
| Symptôme | Cause / solution |
|---|---|
| `Access denied for user` | mauvais mot de passe dans `DATABASE_URL` |
| `Unknown database correction_ia` | l'étape 5 n'a pas été faite |
| Erreur 403 de Groq ou « clé refusée » | clé absente ou invalide dans `.env` |
| « Quota Groq atteint » | limite du forfait gratuit : patienter ou réduire `GROQ_PARALLEL` |
| PDF scanné illisible | installer Tesseract et renseigner `TESSERACT_CMD` |
| Mot de passe oublié | `python database/definir_mdp.py email@exemple.com "NouveauMdp@2026"` |

## 12. Confidentialité
Le texte des copies est envoyé au service d'IA configuré (Groq ou Gemini). N'importez que des copies pour lesquelles c'est autorisé. Ne publiez jamais `.env`, les fichiers `database/*.sql` contenant des comptes, ni le dossier `uploads/`.

## Mise en production
Ne lancez jamais `python app.py` ni `flask run` en production (serveur de développement).
- `.env` : `APP_ENV=production`, `SECRET_KEY` de 32 caractères minimum (l'application refuse de démarrer avec la valeur d'exemple ou une clé courte), pas de `FLASK_DEBUG`.
- Linux : `gunicorn -w 2 -b 0.0.0.0:8000 app:app`
- Windows : `waitress-serve --listen=0.0.0.0:8000 app:app`
- `MAX_UPLOAD_MB` (200 par défaut) limite la taille d'un envoi ; au-delà, l'utilisateur reçoit l'erreur 413.
- Placez un serveur HTTPS (nginx, IIS) devant : le cookie de session est en `Secure` en production.
- **Derrière un proxy inverse** (nginx, IIS) : réglez `TRUSTED_PROXY_HOPS=1` (nombre de proxys de confiance). Sans cela, la limitation par adresse IP voit l'adresse du proxy pour tout le monde. Ne le réglez PAS si l'application est exposée directement : l'en-tête `X-Forwarded-For` serait alors falsifiable.
- **Limitation de débit** : `AUTH_IP_MAX_ECHECS` (20 échecs de connexion par adresse et par `AUTH_IP_FENETRE_MIN` = 15 min), `AUTH_IP_MAX_RESETS` (10 demandes « mot de passe oublié » par heure). `0` désactive. Un campus derrière une seule adresse (NAT) peut demander une valeur plus haute.
- **Travaux IA** : l'avancement est en base. Après un redémarrage, les travaux interrompus reprennent d'eux-mêmes au démarrage (`TRAVAUX_REPRISE_AU_DEMARRAGE=0` pour l'empêcher) ou avec `flask --app app reprendre-travaux`. Un travail dont le propriétaire est muet depuis `TRAVAIL_PERIME_S` (600 s) est repris dès qu'on consulte son suivi.
- **Purge des copies** : la durée de conservation (Paramètres > Confidentialité, en mois) n'agit que si vous planifiez la commande. Elle supprime les copies d'examens publiés plus anciennes que la durée (base + fichiers de `uploads/`), définitivement :
  - essai à blanc : `flask --app app purger-copies --simuler`
  - Linux (cron, chaque nuit à 3 h) : `0 3 * * * cd /chemin/aicia && .venv/bin/flask --app app purger-copies --oui`
  - Windows (Planificateur de tâches, action « Démarrer un programme ») : `C:\chemin\aicia\.venv\Scripts\flask.exe --app app purger-copies --oui`, dossier de départ = celui du projet.
  - `--inclure-non-publiees` : traite aussi les examens jamais publiés (à utiliser avec précaution).
- **Exemples de correction (few-shot)** : `IA_FEWSHOT_N` (2 par défaut, 0 à 3) réponses déjà validées par l'enseignant pour la même question sont jointes au prompt, anonymisées (e-mails, numéros, liens retirés ; aucun nom ni code de copie). Elles sont envoyées au service d'IA comme le reste du texte des copies. `IA_FEWSHOT_CHARS` limite leur longueur.

## Base de données : MySQL, un seul moteur
Décision : **MySQL 8 est le seul moteur pris en charge** (`database/schema.sql`, avec contraintes et déclencheurs). SQLite ne sert qu'à la suite de tests rapide, qui ne recrée pas les déclencheurs. Pour exécuter les tests sur MySQL (base temporaire créée depuis `schema.sql`, supprimée à la fin) :
```bash
TEST_MYSQL_URL="mysql+pymysql://root:MOT_DE_PASSE@localhost:3306/" python -m pytest tests -q
```
(PowerShell : `$env:TEST_MYSQL_URL="mysql+pymysql://root:...@localhost:3306/"; python -m pytest tests -q`). Voir `ECARTS_CAHIER_DES_CHARGES.md` pour l'alignement du cahier des charges.
