-- Changement obligatoire du mot de passe à la première connexion (rejouable sans erreur, sans DELIMITER).
USE correction_ia;

SET @s = (SELECT IF(COUNT(*) = 0,
    'ALTER TABLE utilisateur ADD COLUMN doit_changer_mdp TINYINT NOT NULL DEFAULT 0', 'DO 0')
    FROM information_schema.columns
    WHERE table_schema = DATABASE() AND table_name = 'utilisateur' AND column_name = 'doit_changer_mdp');
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;
