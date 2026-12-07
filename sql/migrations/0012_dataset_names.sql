-- A-DO-POLICY (U317, CONTRACT §136, D443 — 2026-12-07): the naming policy v1.0. PatientID = <DatasetName>_<original
-- case ID>; one registered name per dataset with aliases for the search; the dataset-level facts (source, institution,
-- country, licence, commercial use, disclosure, real / synthetic, role, region, modality) are database fields, never
-- part of the ID. A changed case ID (characters outside letters, digits, - _ . -> '-', or a 0001… number when the
-- provider has none) keeps its original here. Additive: two new tables.

CREATE TABLE dataset_names (
  name VARCHAR(32) CHARACTER SET ascii NOT NULL,             -- the registered dataset name (letters, digits, '-')
  name_key VARCHAR(32) CHARACTER SET ascii NOT NULL,         -- lower(name): unique case-insensitively
  title VARCHAR(256) NOT NULL,                               -- the dataset's full title (header (0012,0021))
  aliases LONGTEXT NOT NULL DEFAULT '[]' CHECK (JSON_VALID(aliases)),   -- other names, for the search only
  source VARCHAR(256) NOT NULL,                              -- provider or repository, e.g. TCIA (header (0012,0010))
  institution VARCHAR(256) NULL,
  country VARCHAR(128) NULL,
  licence VARCHAR(256) NULL,
  commercial_use CHAR(1) CHARACTER SET ascii NULL,           -- Y / N / U
  disclosure VARCHAR(32) NULL,                               -- e.g. 'Internal Only'
  real_synthetic VARCHAR(16) NULL,                           -- real / synthetic
  role VARCHAR(64) NULL,                                     -- train / valid / test …
  region VARCHAR(128) NULL,
  modality VARCHAR(128) NULL,
  catalog_entry_id INT UNSIGNED NULL,                        -- the catalogue entry it names (§78.7), when one exists
  dataset_uuid CHAR(36) CHARACTER SET ascii NULL,            -- the intake dataset (runs) it names
  input_root VARCHAR(1024) NULL,
  note TEXT NULL,
  registered_by VARCHAR(128) NULL,
  registered_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (name_key),
  UNIQUE KEY uq_dataset_names_name (name),
  KEY ix_dataset_names_entry (catalog_entry_id),
  KEY ix_dataset_names_uuid (dataset_uuid)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE case_id_map (
  name_key VARCHAR(32) CHARACTER SET ascii NOT NULL,
  original VARCHAR(256) NOT NULL,                            -- the provider's case ID as it was (or the source key)
  case_id VARCHAR(64) NOT NULL,                              -- what the PatientID carries
  reason VARCHAR(32) CHARACTER SET ascii NOT NULL,           -- chars (characters replaced) | numbered (no provider ID)
  run_id VARCHAR(64) CHARACTER SET ascii NULL,
  recorded_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (name_key, original),
  UNIQUE KEY uq_case_id_map_case (name_key, case_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
