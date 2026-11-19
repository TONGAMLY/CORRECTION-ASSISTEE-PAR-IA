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
```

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
