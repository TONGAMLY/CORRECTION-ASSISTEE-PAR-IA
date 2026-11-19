-- Sessions autorisées par type d'examen : AUCUNE (CC, TP...), NORMALE, RATTRAPAGE ou NORMALE,RATTRAPAGE (au choix).
-- Un examen d'un type « sans session » a type_session = NULL.
-- À appliquer UNE SEULE fois :  python database/appliquer_sql.py database/migrations/006_sessions_par_type.sql
-- Les types existants gardent le comportement actuel (normale ou rattrapage au choix) tant que l'administrateur ne les modifie pas.
ALTER TABLE type_examen ADD COLUMN sessions VARCHAR(30) NOT NULL DEFAULT 'NORMALE,RATTRAPAGE' AFTER description;
ALTER TABLE type_examen ADD CONSTRAINT ck_type_examen_sessions CHECK (sessions IN ('AUCUNE', 'NORMALE', 'RATTRAPAGE', 'NORMALE,RATTRAPAGE'));
ALTER TABLE examen DROP CHECK ck_examen_session;
ALTER TABLE examen MODIFY type_session VARCHAR(20) NULL DEFAULT 'NORMALE';
ALTER TABLE examen ADD CONSTRAINT ck_examen_session CHECK (type_session IS NULL OR type_session IN ('NORMALE', 'RATTRAPAGE'));
