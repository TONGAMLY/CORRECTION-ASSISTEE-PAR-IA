# Écarts entre le cahier des charges et la réalisation (P5.4)

## Moteur de base de données
- **Cahier des charges** : SQLite.
- **Réalisé** : MySQL 8 (`database/schema.sql`) : clés étrangères, contraintes `CHECK`, déclencheurs (note ≤ maximum, journal non modifiable, examen réservé à un enseignant affecté), index.
- **Décision** : MySQL est le seul moteur de production. Un déploiement de plusieurs utilisateurs simultanés (enseignants qui corrigent pendant que des étudiants consultent) et des travaux de fond partagés entre plusieurs processus ne conviennent pas à SQLite.
- **À modifier dans le cahier des charges** (chaque occurrence de « SQLite » comme base de l'application) : « La base de données est MySQL 8 (InnoDB, utf8mb4). SQLite n'est utilisé que pour les tests automatisés rapides. »
- **Tests** : la suite s'exécute sur SQLite par défaut (rapide, sans serveur) et sur MySQL avec `TEST_MYSQL_URL` (voir INSTALLATION.md). La suite sur MySQL n'a pas encore été lancée : à faire une fois avant la mise en production, car SQLite ne vérifie ni les déclencheurs ni certaines contraintes.

## Comptes de démonstration
- `database/seed_dev.sql` et `database/etudiants_copies_test.sql` sont ignorés par git et ne doivent pas être partagés (hashes de mots de passe, e-mails).
- **Historique git** : le commit `116bbda` (« Upload du projet », présent sur `origin/main`) contient `correctia/database/etudiants_copies_test.sql` avec 4 hashes de mots de passe et 5 adresses e-mail. Le fichier n'est plus dans l'arbre de travail, mais il reste dans l'historique. À faire : (1) rendre le dépôt GitHub privé ou vérifier qu'il l'est ; (2) changer les mots de passe de ces comptes ; (3) si l'on veut effacer le fichier de l'historique, réécrire l'historique (`git filter-repo --path correctia/database/etudiants_copies_test.sql --invert-paths`, puis push forcé) : opération destructive, à faire par le propriétaire du dépôt.
- Aucun mot de passe par défaut n'est livré : le premier administrateur se crée avec `flask --app app creer-admin`.
