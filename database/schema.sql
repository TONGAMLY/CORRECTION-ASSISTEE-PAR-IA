-- =====================================================================
--  BASE DE DONNÉES (MySQL 8.0.16+) : Plateforme de correction d'examens
--  assistée par IA — VERSION FINALE (schéma initial + toutes les migrations)
--
--  Un seul fichier = base, tables, règles, déclencheurs, vues, données de départ.
--  Il peut être exécuté plusieurs fois sans erreur (IF NOT EXISTS / DROP IF EXISTS).
--
--  Lecture : chaque bloc « CREATE TABLE » est une table.
--    INT = entier   VARCHAR(n) = texte court   TEXT = texte long
--    DECIMAL(6,2) = nombre à virgule   DATETIME = date + heure (UTC)
--    PRIMARY KEY = identifiant unique   REFERENCES = clé étrangère
--    CHECK (...) = règle imposée   UNIQUE = pas de doublon
--  Les booléens sont des entiers : 0 = non, 1 = oui.
--
--  IMPORTANT : MySQL doit être en version 8.0.16 minimum (sinon les CHECK
--  sont ignorés) et 8.0.13 minimum pour les valeurs par défaut utilisées.
-- =====================================================================

CREATE DATABASE IF NOT EXISTS correction_ia
    CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE correction_ia;

SET NAMES utf8mb4;
SET FOREIGN_KEY_CHECKS = 0;

-- =====================================================================
--  1. UTILISATEURS, COURS, PARAMÈTRES, TYPES D'EXAMEN
-- =====================================================================

CREATE TABLE IF NOT EXISTS utilisateur (
    id                INT AUTO_INCREMENT PRIMARY KEY,
    nom               VARCHAR(100) NOT NULL,
    prenom            VARCHAR(100) NOT NULL,
    email             VARCHAR(255) NOT NULL UNIQUE,      -- à enregistrer en minuscules
    mot_de_passe_hash VARCHAR(255) NOT NULL,             -- jamais le mot de passe en clair
    `role`            VARCHAR(20)  NOT NULL,
    matricule         VARCHAR(50)  UNIQUE,               -- obligatoire pour un étudiant
    actif             TINYINT NOT NULL DEFAULT 1,        -- on désactive, on ne supprime pas
    date_creation     DATETIME NOT NULL DEFAULT (UTC_TIMESTAMP()),
    CONSTRAINT ck_utilisateur_role   CHECK (`role` IN ('ADMIN', 'ENSEIGNANT', 'ETUDIANT')),
    CONSTRAINT ck_utilisateur_actif  CHECK (actif IN (0, 1)),
    CONSTRAINT ck_utilisateur_matric CHECK (`role` <> 'ETUDIANT' OR matricule IS NOT NULL)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS cours (
    id               INT AUTO_INCREMENT PRIMARY KEY,
    code             VARCHAR(50)  NOT NULL UNIQUE,       -- ex. INF101
    intitule         VARCHAR(255) NOT NULL,
    annee_academique VARCHAR(20)                         -- ex. 2026-2027
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Rattache un enseignant ou un étudiant à un cours
CREATE TABLE IF NOT EXISTS affectation (
    id             INT AUTO_INCREMENT PRIMARY KEY,
    cours_id       INT NOT NULL,
    utilisateur_id INT NOT NULL,
    UNIQUE (cours_id, utilisateur_id),
    FOREIGN KEY (cours_id)       REFERENCES cours(id)       ON DELETE CASCADE,
    FOREIGN KEY (utilisateur_id) REFERENCES utilisateur(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Réglages modifiables par l'administrateur (seuil OCR, durée de conservation...)
CREATE TABLE IF NOT EXISTS parametre (
    cle               VARCHAR(100) PRIMARY KEY,
    valeur            TEXT NOT NULL,
    description       TEXT,
    date_modification DATETIME NOT NULL DEFAULT (UTC_TIMESTAMP()),
    modifie_par_id    INT,
    FOREIGN KEY (modifie_par_id) REFERENCES utilisateur(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Types d'examen définis par l'administrateur (Devoir, Partiel, TP...)
CREATE TABLE IF NOT EXISTS type_examen (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    libelle       VARCHAR(100) NOT NULL UNIQUE,
    description   TEXT,
    sessions      VARCHAR(30) NOT NULL DEFAULT 'NORMALE,RATTRAPAGE',   -- AUCUNE (CC, TP...) | NORMALE | RATTRAPAGE | NORMALE,RATTRAPAGE
    actif         TINYINT NOT NULL DEFAULT 1,
    cree_par_id   INT,
    date_creation DATETIME NOT NULL DEFAULT (UTC_TIMESTAMP()),
    CONSTRAINT ck_type_examen_actif CHECK (actif IN (0, 1)),
    CONSTRAINT ck_type_examen_sessions CHECK (sessions IN ('AUCUNE', 'NORMALE', 'RATTRAPAGE', 'NORMALE,RATTRAPAGE')),
    FOREIGN KEY (cree_par_id) REFERENCES utilisateur(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- =====================================================================
--  2. EXAMENS, QUESTIONS, BARÈME, CORRIGÉ
-- =====================================================================

CREATE TABLE IF NOT EXISTS examen (
    id               INT AUTO_INCREMENT PRIMARY KEY,
    cours_id         INT NOT NULL,
    enseignant_id    INT NOT NULL,                       -- le créateur de l'examen
    type_examen_id   INT NOT NULL,                       -- Devoir, Partiel, TP... (voir type_examen)
    titre            VARCHAR(255) NOT NULL,
    description      TEXT,
    chemin_epreuve   VARCHAR(500),                       -- PDF de l'épreuve importé (nom généré par le serveur)
    date_examen      DATETIME,
    statut           VARCHAR(20) NOT NULL DEFAULT 'BROUILLON',
    anonyme          TINYINT NOT NULL DEFAULT 0,
    type_session     VARCHAR(20) NULL DEFAULT 'NORMALE',       -- informatif ; NULL = type d'examen sans session (CC, TP...)
    note_sur         DECIMAL(6,2) NOT NULL DEFAULT 20,         -- la note finale est ramenée à ce total
    date_creation    DATETIME NOT NULL DEFAULT (UTC_TIMESTAMP()),
    date_publication DATETIME,
    CONSTRAINT ck_examen_statut  CHECK (statut IN ('BROUILLON', 'EN_CORRECTION', 'PUBLIE')),
    CONSTRAINT ck_examen_anonyme CHECK (anonyme IN (0, 1)),
    CONSTRAINT ck_examen_session CHECK (type_session IS NULL OR type_session IN ('NORMALE', 'RATTRAPAGE')),
    CONSTRAINT ck_examen_note    CHECK (note_sur > 0),
    CONSTRAINT ck_examen_publi   CHECK (statut <> 'PUBLIE' OR date_publication IS NOT NULL),
    FOREIGN KEY (cours_id)       REFERENCES cours(id),
    FOREIGN KEY (enseignant_id)  REFERENCES utilisateur(id),
    FOREIGN KEY (type_examen_id) REFERENCES type_examen(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Un exercice (ou une partie) de l'épreuve : regroupe ses questions. La numérotation des questions repart à 1 dans chaque exercice.
CREATE TABLE IF NOT EXISTS exercice (
    id        INT AUTO_INCREMENT PRIMARY KEY,
    examen_id INT NOT NULL,
    numero    INT NOT NULL,                              -- ordre dans l'épreuve
    titre     VARCHAR(255) NOT NULL DEFAULT '',
    consigne  TEXT NULL,                                 -- énoncé commun aux questions (contexte, données)
    points    DECIMAL(6,2) NULL,                         -- barème annoncé sur le sujet (contrôle de cohérence)
    CONSTRAINT ck_exercice_numero CHECK (numero > 0),
    UNIQUE (examen_id, numero),
    FOREIGN KEY (examen_id) REFERENCES examen(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS question (
    id         INT AUTO_INCREMENT PRIMARY KEY,
    examen_id  INT NOT NULL,
    exercice_id INT NULL,                                -- exercice qui contient la question
    numero     INT NOT NULL,                             -- rang dans tout l'examen (clé interne)
    reference  VARCHAR(20) NULL,                         -- numéro imprimé dans l'exercice (« 1 », « 2.a »)
    enonce     TEXT NOT NULL,
    `type`     VARCHAR(20) NOT NULL,
    origine    VARCHAR(20) NOT NULL DEFAULT 'MANUELLE',  -- saisie à la main ou créée depuis le PDF
    a_verifier TINYINT NOT NULL DEFAULT 0,               -- ex. figure non lue à l'import du PDF
    CONSTRAINT ck_question_numero  CHECK (numero > 0),
    CONSTRAINT ck_question_type    CHECK (`type` IN ('QCM', 'COURTE', 'OUVERTE', 'CODE', 'TABLEAU')),
    CONSTRAINT ck_question_origine CHECK (origine IN ('MANUELLE', 'IMPORT_PDF')),
    CONSTRAINT ck_question_averif  CHECK (a_verifier IN (0, 1)),
    UNIQUE (examen_id, numero),
    FOREIGN KEY (examen_id) REFERENCES examen(id) ON DELETE CASCADE,
    FOREIGN KEY (exercice_id) REFERENCES exercice(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Les choix d'une question QCM
CREATE TABLE IF NOT EXISTS option_qcm (
    id           INT AUTO_INCREMENT PRIMARY KEY,
    question_id  INT NOT NULL,
    lettre       VARCHAR(5) NOT NULL,                    -- A, B, C...
    libelle      TEXT NOT NULL,
    est_correcte TINYINT NOT NULL DEFAULT 0,
    CONSTRAINT ck_option_correcte CHECK (est_correcte IN (0, 1)),
    UNIQUE (question_id, lettre),
    FOREIGN KEY (question_id) REFERENCES question(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Le barème : une question a un ou plusieurs critères, chacun vaut des points.
-- Le maximum d'une question = somme de ses critères (voir la vue v_bareme_question).
CREATE TABLE IF NOT EXISTS critere_bareme (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    question_id INT NOT NULL,
    libelle     TEXT NOT NULL,
    points      DECIMAL(6,2) NOT NULL,
    ordre       INT NOT NULL DEFAULT 1,
    CONSTRAINT ck_critere_points CHECK (points > 0),
    FOREIGN KEY (question_id) REFERENCES question(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Le corrigé de référence (une ligne par question, sauf QCM)
CREATE TABLE IF NOT EXISTS corrige_reference (
    id                  INT AUTO_INCREMENT PRIMARY KEY,
    question_id         INT NOT NULL UNIQUE,
    reponse_attendue    TEXT,
    elements_cles       TEXT,
    consignes_ia        TEXT,
    variantes_acceptees TEXT,                            -- liste JSON, ex. ["variable","une variable"]
    `source`            VARCHAR(20) NOT NULL DEFAULT 'ENSEIGNANT',  -- saisi par l'enseignant ou proposé par l'IA
    CONSTRAINT ck_corrige_source CHECK (`source` IN ('ENSEIGNANT', 'IA')),
    FOREIGN KEY (question_id) REFERENCES question(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- =====================================================================
--  3. COPIES NUMÉRISÉES
-- =====================================================================

-- Un lot = un envoi de plusieurs copies en une fois
CREATE TABLE IF NOT EXISTS lot_import (
    id             INT AUTO_INCREMENT PRIMARY KEY,
    examen_id      INT NOT NULL,
    importe_par_id INT NOT NULL,
    statut         VARCHAR(20) NOT NULL DEFAULT 'EN_COURS',
    nb_copies      INT NOT NULL DEFAULT 0,               -- copies envoyées
    nb_traitees    INT NOT NULL DEFAULT 0,               -- copies déjà traitées (barre de progression)
    nb_erreurs     INT NOT NULL DEFAULT 0,
    etape          VARCHAR(100),                         -- ex. « lecture OCR »
    resume         TEXT,
    date_import    DATETIME NOT NULL DEFAULT (UTC_TIMESTAMP()),
    date_fin       DATETIME,
    CONSTRAINT ck_lot_statut CHECK (statut IN ('EN_COURS', 'TERMINE', 'PARTIEL', 'ECHEC')),
    FOREIGN KEY (examen_id)      REFERENCES examen(id),
    FOREIGN KEY (importe_par_id) REFERENCES utilisateur(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Une copie d'étudiant.
-- Examen anonyme : etudiant_id reste vide jusqu'à la désanonymisation (publication).
-- Le lien « identifiant anonyme -> étudiant » est dans correspondance_anonyme.
CREATE TABLE IF NOT EXISTS copie (
    id                  INT AUTO_INCREMENT PRIMARY KEY,
    examen_id           INT NOT NULL,
    lot_id              INT NOT NULL,
    etudiant_id         INT,
    mode_identification VARCHAR(20),
    identifiant_anonyme VARCHAR(50) UNIQUE,              -- ex. ANON-0001
    chemin_fichier      VARCHAR(500) NOT NULL UNIQUE,    -- nom généré par le serveur, jamais le nom d'origine
    nom_fichier_origine VARCHAR(500),                    -- à ne jamais afficher à l'enseignant (anonymat)
    type_fichier        VARCHAR(10) NOT NULL,
    statut              VARCHAR(20) NOT NULL DEFAULT 'IMPORTE',
    message_erreur      TEXT,                            -- pourquoi la copie n'a pas pu être traitée
    date_import         DATETIME NOT NULL DEFAULT (UTC_TIMESTAMP()),
    date_publication    DATETIME,
    CONSTRAINT ck_copie_mode   CHECK (mode_identification IS NULL OR mode_identification IN ('CSV', 'MANUEL', 'AUTO')),
    CONSTRAINT ck_copie_fichier CHECK (type_fichier IN ('PDF', 'PNG', 'JPG')),
    CONSTRAINT ck_copie_statut CHECK (statut IN ('IMPORTE', 'OCR_TERMINE', 'CORRIGE', 'VALIDE',
                                                 'PUBLIE', 'ERREUR', 'EN_RECORRECTION')),
    UNIQUE (examen_id, etudiant_id),                     -- une copie par étudiant et par examen
    FOREIGN KEY (examen_id)   REFERENCES examen(id),
    FOREIGN KEY (lot_id)      REFERENCES lot_import(id),
    FOREIGN KEY (etudiant_id) REFERENCES utilisateur(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Une page d'une copie (un PDF de 3 pages = 3 lignes)
CREATE TABLE IF NOT EXISTS page_copie (
    id                   INT AUTO_INCREMENT PRIMARY KEY,
    copie_id             INT NOT NULL,
    numero               INT NOT NULL,
    image_chemin         VARCHAR(500) NOT NULL,
    image_masquee_chemin VARCHAR(500),                   -- page avec l'en-tête masqué, montrée à l'enseignant
    texte_brut           MEDIUMTEXT,
    confiance_moyenne    DECIMAL(5,2),                   -- 0 à 100
    UNIQUE (copie_id, numero),
    FOREIGN KEY (copie_id) REFERENCES copie(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Table sensible : ne jamais la lire dans les pages de l'enseignant (anonymat)
CREATE TABLE IF NOT EXISTS correspondance_anonyme (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    copie_id      INT NOT NULL UNIQUE,
    etudiant_id   INT NOT NULL,
    date_creation DATETIME NOT NULL DEFAULT (UTC_TIMESTAMP()),
    FOREIGN KEY (copie_id)    REFERENCES copie(id) ON DELETE CASCADE,
    FOREIGN KEY (etudiant_id) REFERENCES utilisateur(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- =====================================================================
--  4. RÉPONSES, CORRECTION PAR L'IA, NOTES
-- =====================================================================

-- La réponse d'un étudiant à une question.
--   statut_ocr        = qualité de la lecture du texte
--   statut_correction = avancement de la correction
CREATE TABLE IF NOT EXISTS reponse_etudiant (
    id                 INT AUTO_INCREMENT PRIMARY KEY,
    copie_id           INT NOT NULL,
    question_id        INT NOT NULL,
    page_id            INT,
    zone_x             INT,                              -- position de la réponse sur la page (pixels)
    zone_y             INT,
    zone_largeur       INT,
    zone_hauteur       INT,
    texte_ocr_original TEXT NOT NULL DEFAULT (''),       -- lu par l'OCR, jamais modifié
    texte_corrige      TEXT,                             -- version corrigée par l'enseignant
    confiance_ocr      DECIMAL(5,2),
    statut_ocr         VARCHAR(20) NOT NULL DEFAULT 'LU',
    statut_correction  VARCHAR(20) NOT NULL DEFAULT 'NON_CORRIGEE',
    source_note        VARCHAR(20),
    motif_rejet        TEXT,
    valide_par_id      INT,
    date_validation    DATETIME,
    CONSTRAINT ck_reponse_confiance CHECK (confiance_ocr IS NULL OR (confiance_ocr >= 0 AND confiance_ocr <= 100)),
    CONSTRAINT ck_reponse_sta_ocr   CHECK (statut_ocr IN ('LU', 'A_VERIFIER', 'CORRIGE')),
    CONSTRAINT ck_reponse_sta_corr  CHECK (statut_correction IN ('NON_CORRIGEE', 'PROPOSEE', 'A_REVOIR',
                                                                  'AUTO', 'VALIDEE', 'REJETEE')),
    CONSTRAINT ck_reponse_source    CHECK (source_note IS NULL OR source_note IN ('IA', 'AUTO', 'ENSEIGNANT')),
    CONSTRAINT ck_reponse_ocr_corr  CHECK (statut_ocr <> 'CORRIGE' OR texte_corrige IS NOT NULL),
    CONSTRAINT ck_reponse_rejet     CHECK (statut_correction <> 'REJETEE' OR motif_rejet IS NOT NULL),
    CONSTRAINT ck_reponse_validee   CHECK (statut_correction <> 'VALIDEE'
                                           OR (valide_par_id IS NOT NULL AND date_validation IS NOT NULL)),
    UNIQUE (copie_id, question_id),                      -- une réponse par question et par copie
    FOREIGN KEY (copie_id)      REFERENCES copie(id) ON DELETE CASCADE,
    FOREIGN KEY (question_id)   REFERENCES question(id),
    FOREIGN KEY (page_id)       REFERENCES page_copie(id) ON DELETE SET NULL,
    FOREIGN KEY (valide_par_id) REFERENCES utilisateur(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Un appel à l'IA (1 appel + 2 réessais maximum = 3 lignes par réponse)
CREATE TABLE IF NOT EXISTS evaluation_ia (
    id              INT AUTO_INCREMENT PRIMARY KEY,
    reponse_id      INT NOT NULL,
    tentative       INT NOT NULL DEFAULT 1,
    prompt          MEDIUMTEXT NOT NULL,
    reponse_brute   MEDIUMTEXT,
    justification   TEXT,
    modele          VARCHAR(100) NOT NULL,               -- ex. llama-3.3-70b-versatile
    version_prompt  VARCHAR(50)  NOT NULL,
    json_valide     TINYINT NOT NULL DEFAULT 0,
    erreur          TEXT,                                -- panne de l'API, JSON invalide...
    date_evaluation DATETIME NOT NULL DEFAULT (UTC_TIMESTAMP()),
    CONSTRAINT ck_eval_tentative CHECK (tentative BETWEEN 1 AND 3),
    CONSTRAINT ck_eval_json      CHECK (json_valide IN (0, 1)),
    UNIQUE (reponse_id, tentative),
    FOREIGN KEY (reponse_id) REFERENCES reponse_etudiant(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Note d'une réponse pour un critère : d'abord proposée par l'IA, puis finale (validée par l'enseignant)
CREATE TABLE IF NOT EXISTS note_critere (
    id                     INT AUTO_INCREMENT PRIMARY KEY,
    reponse_id             INT NOT NULL,
    critere_id             INT NOT NULL,
    evaluation_id          INT,
    points_proposes        DECIMAL(6,2),
    points_finaux          DECIMAL(6,2),
    commentaire_ia         TEXT,
    commentaire_enseignant TEXT,
    CONSTRAINT ck_note_proposes CHECK (points_proposes IS NULL OR points_proposes >= 0),
    CONSTRAINT ck_note_finaux   CHECK (points_finaux   IS NULL OR points_finaux   >= 0),
    UNIQUE (reponse_id, critere_id),
    -- Le maximum par critère est vérifié par les déclencheurs plus bas.
    FOREIGN KEY (reponse_id)    REFERENCES reponse_etudiant(id) ON DELETE CASCADE,
    FOREIGN KEY (critere_id)    REFERENCES critere_bareme(id),
    FOREIGN KEY (evaluation_id) REFERENCES evaluation_ia(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Historique des modifications d'une note
CREATE TABLE IF NOT EXISTS version_note (
    id                INT AUTO_INCREMENT PRIMARY KEY,
    note_critere_id   INT NOT NULL,
    ancienne_valeur   DECIMAL(6,2),
    nouvelle_valeur   DECIMAL(6,2),
    modifie_par_id    INT NOT NULL,
    motif             TEXT,
    date_modification DATETIME NOT NULL DEFAULT (UTC_TIMESTAMP()),
    FOREIGN KEY (note_critere_id) REFERENCES note_critere(id) ON DELETE CASCADE,
    FOREIGN KEY (modifie_par_id)  REFERENCES utilisateur(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- =====================================================================
--  5. RECORRECTIONS, RAPPORTS, JOURNAL
-- =====================================================================

CREATE TABLE IF NOT EXISTS demande_recorrection (
    id                 INT AUTO_INCREMENT PRIMARY KEY,
    copie_id           INT NOT NULL,
    reponse_id         INT,
    etudiant_id        INT NOT NULL,
    motif              TEXT NOT NULL,
    statut             VARCHAR(20) NOT NULL DEFAULT 'EN_ATTENTE',
    reponse_enseignant TEXT,
    traite_par_id      INT,
    date_demande       DATETIME NOT NULL DEFAULT (UTC_TIMESTAMP()),
    date_traitement    DATETIME,
    CONSTRAINT ck_recorr_statut CHECK (statut IN ('EN_ATTENTE', 'ACCEPTEE', 'REFUSEE')),
    CONSTRAINT ck_recorr_traite CHECK (statut = 'EN_ATTENTE'
                                       OR (traite_par_id IS NOT NULL AND date_traitement IS NOT NULL)),
    FOREIGN KEY (copie_id)      REFERENCES copie(id),
    FOREIGN KEY (reponse_id)    REFERENCES reponse_etudiant(id),
    FOREIGN KEY (etudiant_id)   REFERENCES utilisateur(id),
    FOREIGN KEY (traite_par_id) REFERENCES utilisateur(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Rapport exporté (pour une copie, ou pour tout un examen si copie_id est vide)
CREATE TABLE IF NOT EXISTS rapport_correction (
    id                   INT AUTO_INCREMENT PRIMARY KEY,
    examen_id            INT NOT NULL,
    copie_id             INT,
    genere_par_id        INT NOT NULL,
    `format`             VARCHAR(10) NOT NULL,
    commentaire_synthese TEXT,
    chemin_fichier       VARCHAR(500),
    date_generation      DATETIME NOT NULL DEFAULT (UTC_TIMESTAMP()),
    CONSTRAINT ck_rapport_format CHECK (`format` IN ('PDF', 'EXCEL')),
    FOREIGN KEY (examen_id)     REFERENCES examen(id),
    FOREIGN KEY (copie_id)      REFERENCES copie(id),
    FOREIGN KEY (genere_par_id) REFERENCES utilisateur(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Journal des actions importantes. En ajout seul (voir les déclencheurs).
CREATE TABLE IF NOT EXISTS journal_activite (
    id           INT AUTO_INCREMENT PRIMARY KEY,
    auteur_id    INT,                                    -- vide = action du système
    `action`     VARCHAR(100) NOT NULL,                  -- ex. VALIDER_NOTE
    entite       VARCHAR(100) NOT NULL,                  -- ex. reponse_etudiant
    entite_id    INT,
    valeur_avant TEXT,
    valeur_apres TEXT,
    date_action  DATETIME NOT NULL DEFAULT (UTC_TIMESTAMP()),
    FOREIGN KEY (auteur_id) REFERENCES utilisateur(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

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

SET FOREIGN_KEY_CHECKS = 1;

-- =====================================================================
--  INDEX (accélèrent les recherches les plus fréquentes)
--  Les clés étrangères en créent déjà ; on ajoute ceux qui manquent.
-- =====================================================================
-- (MySQL n'a pas « CREATE INDEX IF NOT EXISTS » : on ne les ajoute que s'ils n'existent pas)
DROP PROCEDURE IF EXISTS ajouter_index;
DELIMITER $$
CREATE PROCEDURE ajouter_index(IN p_table VARCHAR(64), IN p_index VARCHAR(64), IN p_colonnes VARCHAR(255))
BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.statistics
                   WHERE table_schema = DATABASE() AND table_name = p_table AND index_name = p_index) THEN
        SET @sql = CONCAT('CREATE INDEX ', p_index, ' ON ', p_table, '(', p_colonnes, ')');
        PREPARE stmt FROM @sql;
        EXECUTE stmt;
        DEALLOCATE PREPARE stmt;
    END IF;
END$$
DELIMITER ;

CALL ajouter_index('journal_activite', 'idx_journal_date', 'date_action');
CALL ajouter_index('copie',            'idx_copie_statut', 'examen_id, statut');
DROP PROCEDURE ajouter_index;

-- =====================================================================
--  DÉCLENCHEURS (triggers) : règles que CHECK ne peut pas exprimer
-- =====================================================================
DROP TRIGGER IF EXISTS trg_note_max_insert;
DROP TRIGGER IF EXISTS trg_note_max_update;
DROP TRIGGER IF EXISTS trg_journal_pas_de_modification;
DROP TRIGGER IF EXISTS trg_journal_pas_de_suppression;
DROP TRIGGER IF EXISTS trg_examen_enseignant_affecte;

DELIMITER $$

-- Une note ne dépasse jamais le maximum de son critère (insertion)
CREATE TRIGGER trg_note_max_insert
BEFORE INSERT ON note_critere
FOR EACH ROW
BEGIN
    DECLARE v_max DECIMAL(6,2);
    SELECT points INTO v_max FROM critere_bareme WHERE id = NEW.critere_id;
    IF (NEW.points_proposes IS NOT NULL AND NEW.points_proposes > v_max)
       OR (NEW.points_finaux IS NOT NULL AND NEW.points_finaux > v_max) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Points superieurs au maximum du critere';
    END IF;
END$$

-- Une note ne dépasse jamais le maximum de son critère (modification)
CREATE TRIGGER trg_note_max_update
BEFORE UPDATE ON note_critere
FOR EACH ROW
BEGIN
    DECLARE v_max DECIMAL(6,2);
    SELECT points INTO v_max FROM critere_bareme WHERE id = NEW.critere_id;
    IF (NEW.points_proposes IS NOT NULL AND NEW.points_proposes > v_max)
       OR (NEW.points_finaux IS NOT NULL AND NEW.points_finaux > v_max) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Points superieurs au maximum du critere';
    END IF;
END$$

-- Le journal ne peut ni être modifié ni être vidé
CREATE TRIGGER trg_journal_pas_de_modification
BEFORE UPDATE ON journal_activite
FOR EACH ROW
BEGIN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Le journal est en ajout seul';
END$$

CREATE TRIGGER trg_journal_pas_de_suppression
BEFORE DELETE ON journal_activite
FOR EACH ROW
BEGIN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Le journal est en ajout seul';
END$$

-- Seul un ENSEIGNANT affecté au cours peut créer un examen
CREATE TRIGGER trg_examen_enseignant_affecte
BEFORE INSERT ON examen
FOR EACH ROW
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM utilisateur u
        JOIN affectation a ON a.utilisateur_id = u.id
        WHERE u.id = NEW.enseignant_id
          AND u.`role` = 'ENSEIGNANT'
          AND a.cours_id = NEW.cours_id
    ) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Enseignant non affecte a ce cours';
    END IF;
END$$

DELIMITER ;

-- =====================================================================
--  VUES : des « tables calculées » (rien n'est stocké en double)
-- =====================================================================

-- Maximum de points de chaque question
CREATE OR REPLACE VIEW v_bareme_question AS
SELECT question_id, ROUND(SUM(points), 2) AS bareme_max
FROM critere_bareme
GROUP BY question_id;

-- Total de points de chaque examen
CREATE OR REPLACE VIEW v_bareme_examen AS
SELECT q.examen_id, ROUND(SUM(c.points), 2) AS bareme_total
FROM question q
JOIN critere_bareme c ON c.question_id = q.id
GROUP BY q.examen_id;

-- Note totale de chaque copie = somme des points finaux (recalculée à chaque lecture)
CREATE OR REPLACE VIEW v_note_copie AS
SELECT r.copie_id, ROUND(SUM(COALESCE(n.points_finaux, 0)), 2) AS note_totale
FROM reponse_etudiant r
JOIN note_critere n ON n.reponse_id = r.id
GROUP BY r.copie_id;

-- Une copie est publiable quand toutes ses réponses sont validées (1 = oui, 0 = non)
CREATE OR REPLACE VIEW v_copie_publiable AS
SELECT c.id AS copie_id,
       CASE WHEN COUNT(r.id) > 0
             AND COALESCE(SUM(r.statut_correction <> 'VALIDEE'), 0) = 0
            THEN 1 ELSE 0 END AS publiable
FROM copie c
LEFT JOIN reponse_etudiant r ON r.copie_id = c.id
GROUP BY c.id;

-- =====================================================================
--  DONNÉES DE DÉPART
-- =====================================================================
-- Types d'examen par défaut (l'administrateur peut en ajouter d'autres)
INSERT IGNORE INTO type_examen (libelle) VALUES
    ('Devoir'), ('Partiel'), ('Examen final'), ('TP');
