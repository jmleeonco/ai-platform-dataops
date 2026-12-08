-- A-DO-PUBLIC (U324, CONTRACT §136.1, D448 — 2026-12-08): naming policy v1.1. The PatientID of public data is
-- PUBLIC_<DatasetName>_<original case ID>; in-house data keeps <DatasetName>_<original case ID>. The prefix is derived
-- from the dataset's public / in-house field, which is derived from the registered name (an in-house name is
-- <institution code>-<content>, every other name is a public dataset's), never typed by hand (dataops/naming.py
-- origin_of; register() writes it). Additive: one column, filled for the names already registered.

ALTER TABLE dataset_names
  ADD COLUMN origin VARCHAR(16) CHARACTER SET ascii NULL CHECK (origin IN ('public', 'internal')) AFTER source;

-- the institution codes of codes.json on 2026-12-08 (name collation is case-insensitive)
UPDATE dataset_names
   SET origin = IF(name REGEXP '^(INT|YCC|SVG|SVY|SVS|SVR|SMC|STMARY|YUMC|NCC|SNUH|OMN|HELIX|UNK)-', 'internal', 'public')
 WHERE origin IS NULL;
