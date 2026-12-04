-- D-FIND (U291, D430): what a NAS folder holds, read cheaply so a dataset is findable before its intake: the data
-- format seen in a bounded look (DICOM / NIfTI / both), a case count where the folder says it cheaply (a TCIA
-- metadata.csv, nnU-Net imagesTr/imagesTs), the subject-ID prefix (to find bundles that use the dataset) and the first
-- licence line of a LICENSE file. Additive: nullable columns.

ALTER TABLE catalog_folders
  ADD COLUMN data_format VARCHAR(32) NULL AFTER error,
  ADD COLUMN case_count INT NULL AFTER data_format,
  ADD COLUMN subject_prefix VARCHAR(64) NULL AFTER case_count,
  ADD COLUMN licence_note VARCHAR(512) NULL AFTER subject_prefix,
  ADD COLUMN probed_at TIMESTAMP NULL AFTER licence_note;
