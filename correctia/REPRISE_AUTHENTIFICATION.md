# REPRISE — Développer l'authentification (CorrectIA)

> Document de passation. Il décrit **ce qui existe déjà** dans le projet, **ce qui manque** et **comment implémenter l'authentification en respectant la structure actuelle**. Rien n'a été codé : c'est un guide.
> Dossier analysé : `correctia_1/correctia` (Flask 3.1.3, Jinja2, Bootstrap 5 local). Langue du projet : français.

---

## 1. Ce qui existe déjà (analyse)

### 1.1 Architecture réelle

```
app.py                  fabrique Flask, menu par rôle (NAV), context_processor, pages 403/404
config.py               Config : SECRET_KEY (défaut "dev-change-me"), extensions, taille, seuil OCR
controllers/
  _guards.py            role_blueprint(name, prefix, role) : before_request (session["user"] + rôle)
                        + route générique POST /action/<name> (SIMULATION : flash puis redirect)
  auth.py               /  /connexion  /mot-de-passe-oublie  /deconnexion
  admin.py enseignant.py etudiant.py   1 blueprint par rôle
services/
  repository.py         SEUL point d'accès aux données — toutes les fonctions sont VIDES
  constants.py          ROLES, STATUS
templates/auth/login.html, forgot.html (désactivée), base.html, _macros.html, etudiant/profile.html, admin/users.html
tests/test_front.py     tests de fumée (session injectée via session_transaction)
requirements.txt        Flask==3.1.3 (rien d'autre)
```

**Il n'y a pas** : de base de données, de `models/`, de `schema.sql`, de `.env`, de dépôt Git visible, de protection CSRF, de couche `utils/`. Le projet est un **front complet branché sur un repository vide** (voir `README.md`, section « Brancher la base de données »).

### 1.2 Ce que l'authentification fait déjà côté front

| Élément | Où | État |
|---|---|---|
| Formulaire de connexion (e-mail, mot de passe, case « Se souvenir de moi », lien « oublié ») | `templates/auth/login.html` | Fait. Le champ `remember` est envoyé mais **jamais lu** |
| Route de connexion | `controllers/auth.py` → `login()` | Fait : met l'e-mail en minuscules, appelle `repository.authenticate(email, password)`, stocke le résultat dans `session["user"]`, redirige selon `HOME[role]`. Échec => `error=True` (message générique) |
| Déconnexion | `auth.logout` (GET) | Fait : `session.clear()` |
| Accès par rôle | `_guards.role_blueprint` | Fait : pas de session => redirection `/connexion` ; mauvais rôle => `abort(403)` |
| Redirection d'accueil | `auth.index` (`/`) | Fait |
| Menu / avatar / badges | `app.py` `inject_layout` + `base.html` | Fait : lit `session["user"]` (`court`, `initials`, `role`) et appelle `repository.get_badges(user)` |
| Page 403 | `app.py` | Fait |
| Changement de mot de passe (étudiant) | `etudiant/profile.html` → `POST /etudiant/action/changer_mot_de_passe` (champs `ancien`, `nouveau`) | Formulaire fait, **traitement simulé** par la route générique |
| Création d'utilisateur (admin) | `admin/users.html` → `POST /admin/action/enregistrer_utilisateur` (champs `nom, prenom, email, role, rattachement, actif`) | Formulaire fait, traitement simulé |
| Mot de passe oublié | `auth/forgot.html` | Page statique, bouton `disabled` |
| Tests | `tests/test_front.py` | Passent avec un repository vide |

### 1.3 Le contrat existant (à NE PAS casser)

- `repository.authenticate(email, password)` doit renvoyer **`None`** (échec ou compte désactivé) ou un dict :
  `{id, nom, court, initials, email, role, rattachement}` avec `role ∈ "administrateur" | "enseignant" | "etudiant"`.
- Ce dict est stocké **tel quel** dans `session["user"]`. Tout le code lit `session["user"]["id"]` et `session["user"]["role"]`.
- `repository.get_badges(user)` renvoie `{"to_validate": int, "regrades": int}`.
- Les templates utilisent : `user.nom`, `user.court`, `user.initials`, `user.email`, `user.rattachement`, `user.role` (+ `ROLES[user.role]`).

---

## 2. Écarts et pièges repérés (à régler AVANT de coder)

1. **Rôles : deux écritures différentes.**
   Le front utilise `administrateur / enseignant / etudiant` (minuscules, `constants.ROLES`).
   Le `schema.sql` de l'équipe impose `'ADMIN' / 'ENSEIGNANT' / 'ETUDIANT'` (colonne `utilisateur.role`, CHECK).
   => faire la conversion **à un seul endroit** (dans l'authentification), pas dans les templates :
   `ROLE_BASE_VERS_APP = {"ADMIN": "administrateur", "ENSEIGNANT": "enseignant", "ETUDIANT": "etudiant"}` (et l'inverse pour la création d'utilisateur).
2. **Aucun accès base dans le projet.** Il faut décider où vit la connexion SQLite (voir 3.1). Le schéma de l'équipe fournit déjà `utilisateur(id, nom, prenom, email UNIQUE en minuscules, mot_de_passe_hash, role, matricule, actif, date_creation)` : tout ce qu'il faut pour se connecter, sauf le verrouillage anti force brute et la réinitialisation par e-mail.
3. **Formulaire d'ajout d'utilisateur incomplet par rapport au schéma.** `users.html` n'a **ni champ matricule** (obligatoire en base pour un ÉTUDIANT : `CHECK (role <> 'ETUDIANT' OR matricule IS NOT NULL)`), **ni mot de passe initial**.
4. **Pas de protection CSRF.** Tous les formulaires `POST` (login, `/action/...`) sont sans jeton. À ajouter (voir 3.7).
5. **`SECRET_KEY` par défaut `"dev-change-me"`** et aucun `.env` : n'importe qui peut forger un cookie de session si cette valeur reste en production.
6. **Un utilisateur désactivé reste connecté** tant que son cookie est valide : `check_role()` ne relit pas la base. À corriger (voir 3.5).
7. **Accès aux objets non protégé partout** : `repo.get_exam(exam_id, teacher_id)` filtre bien par enseignant, mais `repo.get_copy(code)` et `repo.get_batch_status(lot)` **ne reçoivent pas l'enseignant** => un enseignant pourrait lire la copie ou le lot d'un collègue en devinant le code. À corriger à l'implémentation (ajouter `teacher_id` ou vérifier l'appartenance).
8. **Déconnexion en GET** (lien dans `base.html`) : acceptable en première version, à passer en POST avec jeton CSRF ensuite.
9. **Seul l'étudiant a une page « Mon profil »** (menu `NAV`). Enseignant et admin n'ont aucun moyen de changer leur mot de passe : prévoir une page ou une entrée de menu commune.
10. **« Se souvenir de moi »** est affiché mais inactif.
11. **Le champ `court`** (« M. Ngono ») n'existe pas en base (pas de civilité) : le construire (ex. « Prénom N. » ou « M. Nom » via une règle simple) — ne pas ajouter de colonne pour ça.

---

## 3. Comment implémenter (selon la structure du projet)

Principe : **ne pas changer les templates ni les noms existants**. On remplit `repository.authenticate`, on ajoute quelques fichiers de service, on renforce `_guards.py` et `config.py`.

### 3.1 Accès à la base — `services/db.py` (nouveau)

- `sqlite3` suffit et colle au repository (SQLAlchemy est cité dans le cahier ; si l'équipe l'a choisi, garder la même idée : une seule porte d'entrée).
- Une connexion par requête, stockée dans `flask.g`, fermée via `teardown_appcontext`.
- **`PRAGMA foreign_keys = ON` à CHAQUE connexion** (sinon SQLite ignore les clés étrangères).
- `row_factory = sqlite3.Row`.
- Un `init_db()` qui exécute `database/schema.sql` (`executescript`, car `create_all` ne crée pas les triggers/vues) puis les migrations `database/migrations/*.sql`, uniquement si la table `utilisateur` n'existe pas. Chemin de la base lu dans `config.py` (`DATABASE_PATH`).
- Créer le dossier `database/` avec le `schema.sql` de l'équipe (fichier du responsable base de données : ne pas le modifier ici, passer par une migration).

### 3.2 Configuration — `config.py` + `.env`

Ajouter (valeurs lues dans l'environnement, `python-dotenv` à ajouter à `requirements.txt`) :
- `SECRET_KEY` : **obligatoire en production** (lever une erreur au démarrage si absente ou égale à `"dev-change-me"` hors mode debug).
- `SESSION_COOKIE_HTTPONLY = True`, `SESSION_COOKIE_SAMESITE = "Lax"`, `SESSION_COOKIE_SECURE = True` en production (HTTPS).
- `PERMANENT_SESSION_LIFETIME` (ex. 8 h) pour la session normale ; durée plus longue (ex. 7 jours) si « Se souvenir de moi » est coché.
- `DATABASE_PATH`.
- `.env` et `*.db` dans `.gitignore`. Fournir un `.env.example` sans secret.

### 3.3 Hachage — `services/security.py` (nouveau, petit)

- Utiliser **`werkzeug.security`** (déjà installé avec Flask) : `generate_password_hash(mdp)` (scrypt par défaut) et `check_password_hash(hash, mdp)`. **Aucune dépendance en plus.**
- Règle de mot de passe centralisée ici : `valider_mot_de_passe(mdp)` (longueur minimale ≥ 8, message d'erreur en français).
- Ne jamais journaliser ni afficher un mot de passe ou un hash.

### 3.4 Remplir `repository.authenticate(email, password)`

Étapes, dans cet ordre :
1. `email = email.strip().lower()` (déjà fait par le contrôleur, refaire par sécurité).
2. `SELECT ... FROM utilisateur WHERE email = ?` (requête **paramétrée**, jamais de concaténation).
3. Utilisateur introuvable : exécuter quand même un `check_password_hash` sur un hash factice pour que le temps de réponse ne révèle pas si l'e-mail existe ; renvoyer `None`.
4. `actif = 0` => `None` (même message d'erreur que pour un mauvais mot de passe).
5. Mot de passe faux => `None` + compter l'échec (3.6).
6. Succès => construire le dict du contrat :
   - `id` = `utilisateur.id`
   - `nom` = `"Prénom NOM"`
   - `court` et `initials` : calculés (voir piège 11)
   - `email`
   - `role` : converti avec `ROLE_BASE_VERS_APP`
   - `rattachement` : étudiant => matricule (ou cours/filière si disponible) ; enseignant => cours via la table `affectation` ; admin => `""`
7. Ne **jamais** mettre `mot_de_passe_hash` dans le dict (il part dans le cookie de session, lisible par l'utilisateur).

`get_badges(user)` peut rester `{}` tant que les autres parties ne sont pas là (il ne concerne pas l'authentification).

### 3.5 Session et gardes — `controllers/auth.py` et `controllers/_guards.py`

**`auth.login()`** (modifs minimes) :
- Avant d'écrire `session["user"]`, faire **`session.clear()`** (évite la fixation de session).
- `session.permanent = True` ; durée selon la case `remember` (lue avec `request.form.get("remember")`).
- Après succès : écrire dans le journal (3.8) et gérer un paramètre `next` **uniquement s'il commence par `/` et pas par `//`** (sinon redirection ouverte), sinon `HOME[role]`.
- Si l'utilisateur est déjà connecté et ouvre `/connexion` => rediriger vers son accueil.

**`_guards.role_blueprint.check_role()`** (à renforcer) :
- Garder la logique actuelle (pas de session => login ; mauvais rôle => 403).
- Ajouter la **revalidation** : relire en base `actif` et `role` de `session["user"]["id"]` (une requête légère par requête, ou toutes les N minutes). Si le compte est désactivé ou le rôle a changé => `session.clear()` + redirection login avec message. Mettre cette fonction dans `repository` (ex. `get_session_user(user_id)`), pour garder « un seul fichier qui parle à la base ».
- Extraire un décorateur/fonction `login_required` réutilisable (utile aux futures routes hors blueprint de rôle, ex. changement de mot de passe commun).
- La route générique `POST /action/<name>` restera pour les autres actions ; les actions d'authentification deviennent des **routes dédiées** (3.9). Werkzeug donne priorité aux routes à segment fixe sur `<name>`, donc `/etudiant/action/changer_mot_de_passe` dédiée l'emportera — **à vérifier par un test**.

### 3.6 Anti force brute

Le schéma n'a pas de colonne pour ça. Deux options :
- **Simple** : compteur en mémoire par (e-mail + IP) avec fenêtre de temps (ex. 5 échecs => attente 5 min). Suffisant pour un projet étudiant, perdu au redémarrage.
- **Durable** (recommandé) : migration `database/migrations/002_auth.sql` ajoutant à `utilisateur` : `echecs_connexion INTEGER NOT NULL DEFAULT 0` et `verrouille_jusqua TEXT`. Remise à zéro à la connexion réussie. Seuils dans la table `parametre` (clés par ex. `auth_max_echecs`, `auth_blocage_minutes`) pour rester modifiables par l'admin.
- Dans les deux cas : même message générique (« E-mail ou mot de passe incorrect »), et ne pas révéler que le compte est verrouillé à un inconnu.

### 3.7 Protection CSRF

- Soit **Flask-WTF `CSRFProtect`** (1 dépendance, fait tout), soit un mécanisme maison : jeton aléatoire dans `session["csrf"]`, fonction Jinja `csrf_token()` enregistrée dans `app.jinja_env.globals`, et un `before_request` global qui exige le jeton (champ `csrf_token` du formulaire ou en-tête `X-CSRFToken`) sur tout `POST/PUT/DELETE`.
- Côté templates : ajouter `<input type="hidden" name="csrf_token" value="{{ csrf_token() }}">` dans **tous** les formulaires `POST`. Commencer par `login.html`, `etudiant/profile.html`, `admin/users.html`, puis la macro `post_form` de `_macros.html` et les autres formulaires écrits à la main (`grep -rn 'method="post"' templates`).
- Le JS qui fait des appels `fetch` en POST devra envoyer l'en-tête `X-CSRFToken` (voir `static/js/app.js`).
- Les tests existants qui font des POST devront désactiver ou fournir le jeton (`app.config["WTF_CSRF_ENABLED"] = False` en test avec Flask-WTF).

### 3.8 Journalisation (cahier : traçabilité)

- Le schéma a `journal_activite`, protégé par triggers (insertion seule). Ajouter dans `repository` une fonction `log_activity(auteur_id, action, objet, avant=None, apres=None)` (le contrat annoncé à l'équipe est `journal_service.log`), appelée pour : connexion réussie, échec de connexion (auteur = id si l'e-mail existe, sinon vide + e-mail tronqué dans l'objet), déconnexion, changement de mot de passe, création/désactivation de compte.
- Vérifier les colonnes réelles de `journal_activite` dans `schema.sql` (ligne ~288) avant d'écrire l'INSERT.
- L'écran admin `Journal d'activité` (`repo.list_journal`) affichera alors ces lignes sans autre modification.

### 3.9 Routes à ajouter / remplacer

| Besoin | Route (nouvelle, dédiée) | Remplace |
|---|---|---|
| Changer son mot de passe | `POST /etudiant/action/changer_mot_de_passe` (puis idéalement `/profil/mot-de-passe` commune aux 3 rôles) | route générique |
| Créer / modifier un utilisateur | `POST /admin/action/enregistrer_utilisateur` | route générique |
| Désactiver / réactiver un compte | action admin (pas de suppression : on met `actif = 0`) | — |
| Réinitialiser le mot de passe d'un utilisateur (admin) | action admin qui génère un mot de passe temporaire | — |
| Déconnexion en POST | `POST /deconnexion` | lien GET dans `base.html` |
| Mot de passe oublié (facultatif, en dernier) | `POST /mot-de-passe-oublie` + `GET/POST /reinitialisation/<jeton>` | page statique `forgot.html` |

Détails :
- **Changer le mot de passe** : vérifier l'ancien (`check_password_hash`), valider le nouveau (3.3), refuser s'il est identique à l'ancien, enregistrer le hash, `flash` succès/erreur, journaliser. Le template envoie déjà `ancien` et `nouveau` (ajouter un champ de confirmation).
- **Créer un utilisateur** (formulaire actuel + 2 champs à ajouter : **matricule** affiché si rôle = étudiant, et **mot de passe initial** ou génération automatique) : e-mail en minuscules et unique (gérer l'erreur d'unicité par un message clair), conversion du rôle vers la valeur base (`ADMIN/...`), matricule obligatoire pour un étudiant, hash du mot de passe, journalisation. Idéal : colonne/flag « doit changer son mot de passe à la première connexion » (migration `002_auth.sql`) puis redirection forcée.
- **Mot de passe oublié** : table `reinitialisation_mdp(id, utilisateur_id, jeton_hash, expire_le, utilise)` ; ne stocker que le **hash** du jeton, expiration courte (≈ 30 min), usage unique, réponse identique que l'e-mail existe ou non. Nécessite l'envoi d'e-mail (SMTP) : à traiter en dernier ; en attendant, l'admin réinitialise.

### 3.10 Premier compte administrateur (amorçage)

Il faut un moyen de créer le tout premier admin sans passer par l'interface : une commande CLI Flask (ex. `flask --app app creer-admin`) qui demande e-mail / nom / mot de passe et insère l'utilisateur avec le hash. Ne **jamais** mettre un mot de passe par défaut dans `seed.sql` commité.

### 3.11 Ordre de travail conseillé

1. `config.py` + `.env` + `requirements.txt` (python-dotenv) + `.gitignore`.
2. `services/db.py` + `database/schema.sql` + `init_db()` ; commande `creer-admin`.
3. `services/security.py` (hachage + règle de mot de passe).
4. `repository.authenticate` + mapping des rôles ; test manuel de connexion des 3 rôles.
5. Durcissement de `login()` / `logout` (clear, durée de session, `next` sûr, case « se souvenir »).
6. Revalidation dans `_guards.check_role` (compte désactivé, changement de rôle).
7. CSRF sur tous les formulaires.
8. Anti force brute (migration `002_auth.sql` ou compteur mémoire).
9. Journalisation des événements d'authentification.
10. Actions : changer le mot de passe, créer/désactiver un utilisateur (ajout matricule + mot de passe initial dans `users.html`).
11. (Facultatif) page profil pour enseignant/admin, déconnexion en POST, mot de passe oublié par e-mail.
12. Tests (3.12) et mise à jour du `README.md` (section « Authentification »).

### 3.12 Tests à ajouter — `tests/test_auth.py`

Utiliser une base SQLite temporaire (fixture `tmp_path`) chargée avec le schéma, jamais la vraie base. Cas minimaux :
- connexion réussie pour chacun des 3 rôles => redirection vers la bonne page d'accueil ;
- mauvais mot de passe / e-mail inconnu / compte désactivé => même message d'erreur, pas de session ;
- e-mail saisi en majuscules => accepté ;
- accès anonyme => 302 vers `/connexion` ; mauvais rôle => 403 ;
- compte désactivé **pendant** une session => déconnecté à la requête suivante ;
- `next` externe (`//evil.com`, `https://...`) ignoré ;
- le hash n'apparaît jamais dans la session ;
- changement de mot de passe : ancien faux refusé, nouveau trop court refusé, succès => nouvel accès OK, ancien refusé ;
- blocage après N échecs ;
- POST sans jeton CSRF => refusé ;
- un enseignant ne peut pas lire la copie / le lot d'un autre enseignant (404 ou 403).
Les tests actuels de `tests/test_front.py` (session injectée) restent valables.

---

## 4. Intégration avec la partie Import et OCR (rappel)

- Le code d'exemple fourni précédemment (`ocr_import_v2`) utilisait `session["user_id"]` / `session["role"]` et des rôles en majuscules. **Dans CorrectIA, utiliser `session["user"]["id"]` et le rôle `"enseignant"`**, et se brancher sur le repository existant plutôt que sur des modèles propres.
- Le front attend pour le suivi d'un lot `GET /enseignant/lots/<n>/statut` => `{percent, done, total, steps:[[libellé, done|running|waiting]]}` (voir `repository.get_batch_status`), qui diffère du JSON de l'exemple (`pourcentage`, `etape`…). Adapter l'exemple à ce contrat.
- Les actions `importer_copies` et `importer_epreuve` passent aujourd'hui par `/enseignant/action/<name>` : elles deviendront des routes dédiées, protégées par le même garde de rôle et par le contrôle d'appartenance de l'examen.

## 5. Points de vigilance finaux

- Un seul endroit pour parler à la base : `services/repository.py` (ne pas mettre de SQL dans les contrôleurs).
- Message d'erreur de connexion toujours **identique** (pas de « e-mail inconnu »).
- Jamais de mot de passe ni de hash dans les logs, la session, les flash ou le journal.
- Toute règle vérifiée côté front doit être **revérifiée côté serveur** (rappel du README).
- Mettre à jour `README.md` et `requirements.txt` à chaque ajout de dépendance.
