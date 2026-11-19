-- Exercices : une épreuve est découpée en exercices, chacun avec ses questions (numérotation propre à l'exercice).
-- Rejouable sans erreur, sans DELIMITER.
--   python database/appliquer_sql.py database/migrations/005_exercices.sql
-- Les examens déjà saisis reçoivent un « Exercice 1 » qui contient toutes leurs questions : rien n'est perdu.
USE correction_ia;

CREATE TABLE IF NOT EXISTS exercice (
    id        INT AUTO_INCREMENT PRIMARY KEY,
    examen_id INT NOT NULL,
    numero    INT NOT NULL,
    titre     VARCHAR(255) NOT NULL DEFAULT '',
    consigne  TEXT NULL,
    points    DECIMAL(6,2) NULL,
    CONSTRAINT ck_exercice_numero CHECK (numero > 0),
    UNIQUE (examen_id, numero),
    FOREIGN KEY (examen_id) REFERENCES examen(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

SET @s = (SELECT IF(COUNT(*) = 0, 'ALTER TABLE question ADD COLUMN exercice_id INT NULL', 'DO 0')
    FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = 'question' AND column_name = 'exercice_id');
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

SET @s = (SELECT IF(COUNT(*) = 0, 'ALTER TABLE question ADD COLUMN reference VARCHAR(20) NULL', 'DO 0')
    FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = 'question' AND column_name = 'reference');
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

SET @s = (SELECT IF(COUNT(*) = 0, 'ALTER TABLE question ADD CONSTRAINT fk_question_exercice FOREIGN KEY (exercice_id) REFERENCES exercice(id)', 'DO 0')
    FROM information_schema.table_constraints WHERE table_schema = DATABASE() AND table_name = 'question' AND constraint_name = 'fk_question_exercice');
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

INSERT INTO exercice (examen_id, numero, titre)
SELECT DISTINCT q.examen_id, 1, 'Exercice 1' FROM question q
WHERE q.exercice_id IS NULL
  AND NOT EXISTS (SELECT 1 FROM exercice e WHERE e.examen_id = q.examen_id AND e.numero = 1);

UPDATE question q JOIN exercice e ON e.examen_id = q.examen_id AND e.numero = 1
SET q.exercice_id = e.id, q.reference = CAST(q.numero AS CHAR)
WHERE q.exercice_id IS NULL;
