-- CorrectIA : 4 étudiants de test = les auteurs des 4 copies PDF factices générées, et leur inscription aux matières.
--   Épreuve « Réseaux de neurones » : Nkoulou Brice (ETU2024-017), Tchoumi Sandrine (ETU2024-042)
--   Épreuve « Optimisation 3IL3 CC2 » : Mbarga Ange (ETU2024-051), Essomba Kevin (ETU2024-063)
-- Le nom et le prénom écrits en haut de chaque copie sont EXACTEMENT ceux de ces comptes : à la correction, l'appli les lit et affecte la copie.
-- Mot de passe temporaire de ces comptes : Etudiant@2026 (changement demandé à la première connexion). DONNÉES DE TEST : ne pas utiliser en production.
-- Idempotent (clé = e-mail). Prérequis : schema.sql + migrations appliquées.
--   python database/appliquer_sql.py database/etudiants_copies_test.sql

USE correction_ia;

-- Matières concernées : retrouvées par leur intitulé. Si le vôtre est différent, mettez le code exact ici (ex. 'MAT301') :
SET @code_reseaux := NULL;
SET @code_optim := NULL;

INSERT INTO utilisateur (nom, prenom, email, mot_de_passe_hash, role, matricule, actif, echecs_connexion, verrouille_jusqua, doit_changer_mdp) VALUES ('Nkoulou','Brice','brice.nkoulou@etu.demo.test','scrypt:32768:8:1$UGQvfRL2S6XYQilm$898bf70a9455f787f72c6c5385424dd19b926caeaa4842ee50f5bdfb8132ccd29f7712379aff9d9d210f88cfff852ef087ee6aad4bf67957ceb4fac542547443','ETUDIANT','ETU2024-017',1,0,NULL,1)
  ON DUPLICATE KEY UPDATE nom=VALUES(nom), prenom=VALUES(prenom), role=VALUES(role), matricule=VALUES(matricule), actif=VALUES(actif);
INSERT INTO utilisateur (nom, prenom, email, mot_de_passe_hash, role, matricule, actif, echecs_connexion, verrouille_jusqua, doit_changer_mdp) VALUES ('Tchoumi','Sandrine','sandrine.tchoumi@etu.demo.test','scrypt:32768:8:1$UGQvfRL2S6XYQilm$898bf70a9455f787f72c6c5385424dd19b926caeaa4842ee50f5bdfb8132ccd29f7712379aff9d9d210f88cfff852ef087ee6aad4bf67957ceb4fac542547443','ETUDIANT','ETU2024-042',1,0,NULL,1)
  ON DUPLICATE KEY UPDATE nom=VALUES(nom), prenom=VALUES(prenom), role=VALUES(role), matricule=VALUES(matricule), actif=VALUES(actif);
INSERT INTO utilisateur (nom, prenom, email, mot_de_passe_hash, role, matricule, actif, echecs_connexion, verrouille_jusqua, doit_changer_mdp) VALUES ('Mbarga','Ange','ange.mbarga@etu.demo.test','scrypt:32768:8:1$UGQvfRL2S6XYQilm$898bf70a9455f787f72c6c5385424dd19b926caeaa4842ee50f5bdfb8132ccd29f7712379aff9d9d210f88cfff852ef087ee6aad4bf67957ceb4fac542547443','ETUDIANT','ETU2024-051',1,0,NULL,1)
  ON DUPLICATE KEY UPDATE nom=VALUES(nom), prenom=VALUES(prenom), role=VALUES(role), matricule=VALUES(matricule), actif=VALUES(actif);
INSERT INTO utilisateur (nom, prenom, email, mot_de_passe_hash, role, matricule, actif, echecs_connexion, verrouille_jusqua, doit_changer_mdp) VALUES ('Essomba','Kevin','kevin.essomba@etu.demo.test','scrypt:32768:8:1$UGQvfRL2S6XYQilm$898bf70a9455f787f72c6c5385424dd19b926caeaa4842ee50f5bdfb8132ccd29f7712379aff9d9d210f88cfff852ef087ee6aad4bf67957ceb4fac542547443','ETUDIANT','ETU2024-063',1,0,NULL,1)
  ON DUPLICATE KEY UPDATE nom=VALUES(nom), prenom=VALUES(prenom), role=VALUES(role), matricule=VALUES(matricule), actif=VALUES(actif);

-- Inscription aux matières (sans quoi la copie ne peut pas être affectée à l'étudiant)
INSERT IGNORE INTO affectation (cours_id, utilisateur_id)
SELECT c.id, u.id FROM cours c JOIN utilisateur u ON u.role = 'ETUDIANT' AND u.matricule IN ('ETU2024-017', 'ETU2024-042')
WHERE (@code_reseaux IS NOT NULL AND c.code = @code_reseaux) OR (@code_reseaux IS NULL AND c.intitule LIKE '%%seaux de neurones%%');

INSERT IGNORE INTO affectation (cours_id, utilisateur_id)
SELECT c.id, u.id FROM cours c JOIN utilisateur u ON u.role = 'ETUDIANT' AND u.matricule IN ('ETU2024-051', 'ETU2024-063')
WHERE (@code_optim IS NOT NULL AND c.code = @code_optim) OR (@code_optim IS NULL AND c.intitule LIKE '%%ptimisation%%');

-- Vérification (à lancer à la main) : chaque étudiant doit apparaître avec sa matière ; sinon renseignez @code_reseaux / @code_optim ci-dessus.
-- SELECT u.nom, u.prenom, u.matricule, c.code, c.intitule FROM utilisateur u
--   LEFT JOIN affectation a ON a.utilisateur_id = u.id LEFT JOIN cours c ON c.id = a.cours_id
--   WHERE u.matricule IN ('ETU2024-017', 'ETU2024-042', 'ETU2024-051', 'ETU2024-063');
