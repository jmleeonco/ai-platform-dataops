-- User 2026-12-23: no duplicates in Central, and the DB says so in fields one can filter by.
-- central_patient_id: the dataset is in Central since before this system, under this PatientID form (e.g. lung_NNN);
-- it is not sent again under PUBLIC_<DatasetName>. dataset_copies: a catalogue entry whose images are the same as
-- those of another dataset (held_by, a dataset name), so it is not uploaded. Additive: one column, one table.

ALTER TABLE dataset_names
  ADD COLUMN central_patient_id VARCHAR(128) NULL AFTER modality;

CREATE TABLE dataset_copies (
  catalog_entry_id INT UNSIGNED NOT NULL,                    -- the copy that is not uploaded
  held_by VARCHAR(32) CHARACTER SET ascii NOT NULL,          -- the dataset name that holds the same images
  evidence VARCHAR(1024) NOT NULL,                           -- what was compared, by whom
  decided_by VARCHAR(128) NOT NULL,
  decided_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (catalog_entry_id),
  KEY ix_dataset_copies_held (held_by)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
