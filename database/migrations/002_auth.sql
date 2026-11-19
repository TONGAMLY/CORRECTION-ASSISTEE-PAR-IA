-- Authentification : verrouillage anti force brute (après schema.sql). Rejouable sans erreur, sans DELIMITER.
USE correction_ia;

SET @s = (SELECT IF(COUNT(*) = 0,
    'ALTER TABLE utilisateur ADD COLUMN echecs_connexion INT NOT NULL DEFAULT 0', 'DO 0')
    FROM information_schema.columns
    WHERE table_schema = DATABASE() AND table_name = 'utilisateur' AND column_name = 'echecs_connexion');
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

SET @s = (SELECT IF(COUNT(*) = 0,
    'ALTER TABLE utilisateur ADD COLUMN verrouille_jusqua DATETIME NULL', 'DO 0')
    FROM information_schema.columns
    WHERE table_schema = DATABASE() AND table_name = 'utilisateur' AND column_name = 'verrouille_jusqua');
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;
