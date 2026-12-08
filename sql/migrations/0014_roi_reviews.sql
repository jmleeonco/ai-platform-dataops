-- A-DO-ROIQ (U325): a person's review of each ROI of a dataset, the history of every change, and the automatic
-- numbers (computed, never judged) that help the review.
--
-- roi_reviews: one row per dataset x ROI name (as stored in the RTSTRUCTs) once someone reviewed it; no row =
-- not reviewed. dataset_uuid is the management DB dataset (or, before registration, the intake run's dataset_uuid,
-- which registration keeps), so a review made at the pilot stays with the dataset. A later per-case exception
-- table keys on (dataset_uuid, roi_name, subject) and points here; this table does not change for it.
CREATE TABLE roi_reviews (
  dataset_uuid CHAR(36) CHARACTER SET ascii NOT NULL,
  roi_name VARCHAR(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  status VARCHAR(16) CHARACTER SET ascii NOT NULL DEFAULT 'not_reviewed'
    CHECK (status IN ('not_reviewed','usable','caution','not_usable')),
  reason TEXT NULL,
  standard_name VARCHAR(255) NULL,
  reviewed_by VARCHAR(128) NOT NULL,
  reviewed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (dataset_uuid, roi_name),
  KEY ix_roi_reviews_status (status),
  KEY ix_roi_reviews_name (roi_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Every change of a review: who, when, old -> new (status, reason, standard name).
CREATE TABLE roi_review_history (
  history_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  dataset_uuid CHAR(36) CHARACTER SET ascii NOT NULL,
  roi_name VARCHAR(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  old_status VARCHAR(16) CHARACTER SET ascii NULL,
  new_status VARCHAR(16) CHARACTER SET ascii NOT NULL,
  old_reason TEXT NULL,
  new_reason TEXT NULL,
  old_standard_name VARCHAR(255) NULL,
  new_standard_name VARCHAR(255) NULL,
  changed_by VARCHAR(128) NOT NULL,
  changed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  KEY ix_roi_history_roi (dataset_uuid, roi_name, history_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- The automatic numbers of one dataset: one row per computation (background job), the latest one shown.
CREATE TABLE roi_stat_runs (
  dataset_uuid CHAR(36) CHARACTER SET ascii NOT NULL PRIMARY KEY,
  state VARCHAR(16) CHARACTER SET ascii NOT NULL CHECK (state IN ('running','done','failed')),
  files_read INT UNSIGNED NOT NULL DEFAULT 0,
  files_missing INT UNSIGNED NOT NULL DEFAULT 0,
  note TEXT NULL,
  job_id VARCHAR(96) CHARACTER SET ascii NULL,
  started_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  finished_at TIMESTAMP NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Per dataset x ROI: structure sets read, empty contours, volume (ml) and slice-count spread. Never sets a status.
CREATE TABLE roi_stats (
  dataset_uuid CHAR(36) CHARACTER SET ascii NOT NULL,
  roi_name VARCHAR(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  n_read INT UNSIGNED NOT NULL DEFAULT 0,
  n_empty INT UNSIGNED NOT NULL DEFAULT 0,
  volume_ml_median DOUBLE NULL,
  volume_ml_min DOUBLE NULL,
  volume_ml_max DOUBLE NULL,
  slices_median DOUBLE NULL,
  slices_min INT NULL,
  slices_max INT NULL,
  computed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (dataset_uuid, roi_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
