-- Identification automatique d'une copie par le nom lu sur l'en-tête : nouvelle valeur 'AUTO' pour mode_identification.
-- À appliquer une seule fois :  python database/appliquer_sql.py database/migrations/004_identification_auto.sql
ALTER TABLE copie DROP CHECK ck_copie_mode;
ALTER TABLE copie ADD CONSTRAINT ck_copie_mode CHECK (mode_identification IS NULL OR mode_identification IN ('CSV', 'MANUEL', 'AUTO'));
