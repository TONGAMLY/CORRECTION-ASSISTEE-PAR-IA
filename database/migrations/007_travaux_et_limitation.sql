-- Travaux de fond persistants (P5.1) et limitation de débit par adresse IP (P5.3).
-- À appliquer UNE SEULE fois :  python database/appliquer_sql.py database/migrations/007_travaux_et_limitation.sql

-- Tentatives de connexion par adresse IP (limitation de débit) : lignes purgées après 24 h
CREATE TABLE IF NOT EXISTS tentative_ip (
    id             INT AUTO_INCREMENT PRIMARY KEY,
    adresse_ip     VARCHAR(45) NOT NULL,
    genre          VARCHAR(20) NOT NULL,                 -- connexion (échecs) | reset (demandes de mot de passe)
    date_tentative DATETIME NOT NULL DEFAULT (UTC_TIMESTAMP()),
    INDEX ix_tentative_ip_adresse (adresse_ip, genre, date_tentative)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Travaux de fond (correction IA, corrigés, publication) : suivi persistant, repris après un redémarrage
CREATE TABLE IF NOT EXISTS travail_ia (
    id           INT AUTO_INCREMENT PRIMARY KEY,
    genre        VARCHAR(20) NOT NULL,                   -- correction | corriges | publication
    examen_id    INT NOT NULL,
    auteur_id    INT NULL,
    cle_active   VARCHAR(40) NULL UNIQUE,                -- « genre:examen » tant que le travail tourne, NULL ensuite : un seul travail actif
    etat         VARCHAR(12) NOT NULL DEFAULT 'running', -- running | done | stopped
    total        INT NOT NULL DEFAULT 0,
    done         INT NOT NULL DEFAULT 0,
    erreurs      INT NOT NULL DEFAULT 0,
    ok           TINYINT NULL,
    message      TEXT NOT NULL,
    elements     MEDIUMTEXT NULL,                        -- JSON : identifiants à traiter, dans l'ordre (NULL = travail d'un seul bloc)
    proprietaire VARCHAR(40) NOT NULL DEFAULT '',
    date_debut   DATETIME NOT NULL DEFAULT (UTC_TIMESTAMP()),
    date_maj     DATETIME NOT NULL DEFAULT (UTC_TIMESTAMP()),
    CONSTRAINT ck_travail_etat CHECK (etat IN ('running', 'done', 'stopped')),
    FOREIGN KEY (examen_id) REFERENCES examen(id) ON DELETE CASCADE,
    FOREIGN KEY (auteur_id) REFERENCES utilisateur(id),
    INDEX ix_travail_examen (examen_id, genre)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
