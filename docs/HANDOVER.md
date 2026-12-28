# Handover — state of the project (2026-11-19)

Read this first. It is the current picture; the other docs hold the details and some of their older status
sections (dated 2026-10-28/29) describe states that have since changed. Where they disagree, this file and
the dated owner decisions below win. Talk to the owner in **Korean**.

## 1. What this is

A system on **10.101.1.183** (repo `/drive/project/ai-platform-dataops`, GitHub
`jmleeonco/ai-platform-dataops`, branch **main**) that takes a medical imaging dataset folder and, in a
browser:

1. **Analyse**: fast scan + a headless Claude Code "analysis agent" (read-only tools, JSON-schema output)
   proposes how to read the folder; deterministic code (`spec.py`, `plan.py`) checks every field and builds a
   versioned plan. A standard HTML report (fixed tables 1–10, same shape for every dataset) shows it.
2. **Pilot**: 2 sample subjects are converted/frozen (NIfTI → DICOM, label maps → RTSTRUCT, DICOM copied
   byte-for-byte) and sent to the **local SCP** `OS_LJM@10.101.1.107:4001` (OncoStudio on the owner's test PC)
   for visual review.
3. **Approve**: the owner presses approve in the web; the approval is bound to the plan's sha256.
4. **Publish**: the full dataset is frozen and sent to **Central** `ONCOPACS@10.101.1.4:4002` (shared
   production PACS) by a separate adapter, then registered in the **new management DB**.

Since 2026-11-03 the management DB is also the company-wide catalogue of datasets already in use: it holds
copies of the existing LAB DB and of the model-training bundles in `/mnt/deploy/data`, browsable on the web.

## 2. Hard rules (owner decisions — do not relax without asking)

| Rule | Detail |
|---|---|
| Central is production | Send only runs the owner approved in the web and asked to send. Never press approve or run `publish` on the owner's behalf. Central enabled 2026-11-02 (env file only); only AMOS has gone there. |
| Bulk upload of labelled public data | Owner 2026-12-23: every labelled public dataset, CT and MR only (no PET), commercial use Y or N, goes to Central and the DB one at a time. For these the local pilot and the automatic checks stand in for the web approval (recorded in the approval note). Unknown licence: only after it is checked; restricted sets stay out. Procedure, scripts and known duplicates: skill `central-intake`. |
| Local sender guard | `/send-local-scp` and `local_send.py` refuse any host except this machine and `DATAOPS_LOCAL_SCP_REVIEW_HOSTS` (107), and refuse AE `ONCOPACS`. Keep it; Central goes through `publish.py` only. |
| Existing DB 10.101.1.4 (`scpdb`, `oncolabdb`) | **SELECT only**, never write, no export into it (owner 10-29). The account is root — only `legacy_db.py` (schema) and `legacy_import.py` (5 tables: LAB datasets/items + enc maps, READ ONLY session) read it. Ask before reading any other table's rows. |
| Central queries | Read-only C-FIND and C-GET of RTSTRUCT (in memory) were approved 2026-11-03 (`central_find.py`). |
| `/mnt/deploy/data` | Read only. `/mnt` writes only for the nightly backup. |
| Secrets | Only in `~/.config/ai-platform-dataops/env` (mode 600). Never in git, docs, chat, reports, backups. Do not look for credentials in other folders. |
| Identifiers | Never quote patient names/IDs/dates from internal data (CIRT, YCC 4D Liver …) in chat, commits or reports. **Web pages** show real source values on the source side (owner 10-30/31); only the outgoing side is pseudonymised. |
| Pseudonymisation | **Off by default** (user 2026-12-04, U292: "We need deidentification only when I turn it on"): ids, dates, descriptions and source tags are carried as they are. An explicit per-run switch (run page 비식별 켜기/끄기, `POST /runs/<id>/deid`), offered for internal roots (`DATAOPS_INTERNAL_ROOTS`) only; public data: never. When on: profile `pseudonym-v2` (names/institution/IDs/order numbers out, UIDs replaced, dates and birth date kept). Original↔pseudonym map lives in a separate schema/account (`dataops_deid_map`). |
| Naming | **Policy v1.1 (2026-12-08, U324, CONTRACT §136.1, D448)** on top of **v1.0 (2026-12-07, U317, §136, D443)**: PatientID = PatientName = `PUBLIC_<DatasetName>_<original case ID>` for public data, `<DatasetName>_<original case ID>` for in-house data (≤ 64 with the prefix; reading drops a leading `PUBLIC_`, then the first `_` splits). Public / in-house is derived from the name (`naming.origin_of`: an institution code at the front = in-house), kept in `dataset_names.origin` (migration 0013) and `plan.dataset.origin`, never typed; `PUBLIC` is reserved; a public-looking name for data under an internal root or with de-id on is refused. The dataset name itself, its aliases and (0012,0020) carry no prefix. One registered dataset name per dataset (letters, digits, hyphen; 3–32; unique case-insensitively against names, aliases and earlier prefixes) with aliases for the search; source, institution, country, licence, commercial use, disclosure, real/synthetic, role, region and modality are DB fields, never in the ID. The header gets only PatientID/PatientName and (0012,0020) name, (0012,0021) title, (0012,0010) source, (0012,0040) original case ID (originals kept in the run's `header_originals.json`). Notion "04-1. Data prefix 규칙" is the source; `docs/POLICY.md` is the copy the 정책 page renders; the code is `dataops/naming.py`, `plan.validate_plan`, `.claude/skills/dataset-intake`. Prefixes given before 2026-12-07 (v0.x `<source>_<region>…_<PUB\|NC\|IO>`) and anything in Central (AMOS) are never renamed; their plans keep the old check (`plan.prefix_problems`). |
| Reports | Same numbered tables for every dataset — no free-form per-dataset write-ups. |
| Images are transient (2026-11-09, CONTRACT §78.6) | "the db agent should not store image permanently. The images should be in central scp … It may store one project's image (if necessary) at a time." At most one run holds image files; prepare/pilot/publish refuse while another does. Purge (`purge <run>` or the run page) keeps the record. A complete publish + registration, a failed analysis and a superseded pilot-stage run are purged automatically. Backups hold no images. |
| No transfer without the user (U156) | No Central publish, local-SCP send, pilot or approve unless the user says so explicitly. |
| Other | No sudo on 183. Do not touch `/drive/project/backups` or other projects. No crontab changes beyond the backup block. Work on main, commit and push; ask before PRs or deleting branches. |

## 3. Running it

```bash
cd /drive/project/ai-platform-dataops
PY=~/.venvs/ai-platform-dataops/bin/python
set -a; . ~/.config/ai-platform-dataops/env; set +a          # for ad-hoc scripts
PYTHONPATH=. $PY -m pytest -q -p no:warnings                  # 170 tests, ~130 s (DB tests use dataops_test_* schemas)
deploy/web.sh start|stop|restart|restart-web|status|logs      # web (:8096) + one job worker, systemd user units (back by themselves)
deploy/db.sh up                                                # Docker MariaDB 11.4, container ai-platform-dataops-db, 127.0.0.1:13306
$PY -m dataops db-status | db-migrate
```

Web: **http://10.101.1.183:8096/** (bound to the LAN by the owner's choice; **no authentication**; CSRF +
Origin checks on POSTs). `restart-web` after template/code changes; a running job keeps going.

CLI (`python -m dataops …`): `plan`, `ingest`, `validate`, `prepare`, `verify`, `register`, `show`,
`send-local`, `echo`, `runs`, `db-migrate`, `db-status`, `deid-map-save`, `import-legacy`, `import-deploy`
(`--dry-run`, `--rescan`), `worker`, `analyze`, `pilot`, `approve`, `publish`, `serve`, `name-check`, `name-register`, `names`, `prefix-check` (legacy prefixes only),
`purge` (delete a run's image files on this host; `runs` shows each run's footprint), `catalog-import XLSX`,
`catalog-scan [--sizes]`, `catalog-report` (the dataset catalogue, §78.7).

Nightly backup: user crontab 00:30 → `ops/backup/nightly_backup.sh` → `/mnt/ai-pipeline/backups/ai-platform-dataops/`
(DB dumps incl. map DB, run metadata, repo bundle) and `…-files/` (rsync snapshot of `runtime/runs`).
`ops/backup/restore_check.sh` proves a restore. Details: docs/OPERATIONS.md.

Gotchas: `sed -i` on `/drive` (NTFS) prints "preserving permissions … Operation not permitted" but applies the
edit. pymysql: literal `%` in SQL must be `%%` (`db.query` always formats). `/mnt2` NFS (254) sometimes
returns ENOENT for minutes — every input read goes through `dataops/nfs.py`, which falls back to the
read-only mirror `/mnt2-v3-test` (138). Playwright is available to system `python3` (not the venv) for
screenshots.

## 4. Code map

| Area | Modules |
|---|---|
| Read the input | `inventory.py` (file kinds, DICOM headers), `scan.py` (fast overview for agent/report), `nfs.py` (flaky NFS) |
| Decide | `agent.py` (headless Claude proposal), `spec.py` (check proposal → plan), `plan.py` (plan schema 1 + validator; policy v1.1 names via `naming.py`, the legacy prefix rule for older plans), `rules.py` + `.claude/skills/dataset-intake` (naming/layout rules shared with the agent) |
| Make the bytes | `prepare.py` (freeze + sha256 manifest), `legacy.py` (inherited NIfTI→DICOM converter / sender), `rtstruct.py` (label map → RTSTRUCT, round-trip Dice), `segmentation.py` (DICOM SEG → RTSTRUCT on the original series), `deid.py` (pseudonym-v2) |
| Send | `local_send.py` (local SCP, per-instance journal, guard), `publish.py` (approval + Central adapter), `progress.py` |
| Record | `records.py` (the one run → DB-rows projection, used by preview and registration), `db.py` (migrations, idempotent registration, conflict rollback), `metadata.py` (per-series metadata schema), `report.py` (standard report) |
| Jobs / runs | `jobs.py` (analyze / pilot / publish jobs for the worker), `runs.py` (`runtime/runs/<run_id>/`) |
| Dataset catalogue (§78.7) | `catalogue.py` (audited list import, licence → commercial use, read-only NAS scan + name matching, availability rule, throttled size walk, hand edits, filters/exports), `web/catalogue_view.py` (`/catalog`), `ops/catalogue_nightly.sh` (cron 02:30) |
| One dataset list (§78.8) | `dataset_list.py` (registered datasets + catalogue entries → one row per dataset: links by intake run / prefix / person, name proposals, stand, filters, export, 60 s cache); view `web/catalogue_view.py` (`/datasets`, `/datasets.csv|xlsx`, `/catalog*` redirects, entry pages) |
| Existing DB & catalogue imports | `legacy_db.py` (schema read, 기존 DB section of `/tables`), `legacy_import.py` (`import-legacy`), `deploy_import.py` (`import-deploy`), `central_find.py` (C-FIND / C-GET RTSTRUCT) |
| Web | `web/app.py` (runs, reports, sample views, Central page, backups), `web/actions.py` (POST actions), `web/dbview.py` (`/tables` DB 테이블 page: picker, raw tables, live, 기존 DB; `/db*`, `/legacy` redirects), `web/catalog.py` (`/datasets`, `/series/<uid>`, `/search`), `web/browse.py` (the joined views of `/tables` + search panel; `/browse` redirects, `/browse.csv`) |
| ROI review (A-DO-ROIQ, U325) | `roi_review.py` (per dataset × ROI review: status / reason / standard name / reviewer, history; automatic numbers — cases on page load, empty contours / volume / slices from the `roistats` dataset job or `roi-stats`; list + search filter rules), view in `web/dataset_view.py` (`/tables/ds/<key>#roi`, `…/roi`, `…/roi/history`, `…/roistats`), `templates/_roi_table.html`, migration 0014 |
| Duplicates (2026-12-23) | `dataset_names.central_patient_id` and table `dataset_copies` (migration 0015); status `duplicate`; `.claude/skills/central-intake/scripts/names.py --write` records them |
| List pages (2026-12-28) | `summaries.py`: the few fields the dashboard and `/datasets` need from a run's plan / manifest / journal and of its DB rows, kept in `runtime/summaries/` (safe to delete; the first dashboard after that takes minutes). `kept.py`: the row counts, the DB's part of the Central table and the dataset list and the dashboard's run list are kept, shown at once with the time they were taken ('집계') and renewed in the background: on a request when older than 30 s (list 60 s, run list 5 s), when a job ends or a run is registered, and at least every 10 min |
| Ops | `deploy/web.sh` + `deploy/user/*.service` (systemd user units), `deploy/exit_note.sh`, `deploy/db.sh`, `ops/backup/*`, `ops/transfer_progress.py` |
| SQL | `sql/migrations/0001–0015` (management DB), `sql/deid_map_migrations/` (map DB) |

Runtime state (gitignored): `runtime/runs/<run>/` (run.json status + events, plan, manifests, journals,
artifacts), `runtime/jobs/`, `runtime/deploy_scan/` (cached header scans of the deploy bundles, ~65 MB),
`runtime/legacy_schema.json`.

## 5. What the management DB holds now (`public_dataops`, migration 0011)

datasets 128 · subjects 23,788 · studies 13,041 · series 43,560 · dataset_series 90,368 · instances 98,975 ·
transfer_results 99,066 · ingest_runs 1 · external_mappings 68. Three origins (`series.source_kind` tells
series apart):

| Origin | How it got there | Notes |
|---|---|---|
| This system's runs (1) | AMOS 2022, run `20261101T204942-01d59b23`, prefix `AMOS_ABD_MRCT_PUB`, 600 subjects, 98,975 instances sent to Central 2026-11-02 (status `CENTRAL_SENT`) | the only Central publication so far |
| Existing LAB DB (68 datasets) | `import-legacy` (owner 11-03): `oncolabdb.lab_datasets` / `lab_dataset_items` values, series level; enc maps → map DB | `external_mappings` row `oncolabdb.lab_datasets` per dataset; `source_kind=oncolabdb` |
| Deploy bundles (59 datasets, named `deploy/<model>/<version>`) | `import-deploy` (owner 11-03): each bundle's `train_valid_dict.json` / `dataset.json` lists; DICOM in the bundle read header-only (`deploy`), else linked to existing series, else read-only C-FIND on Central (`central-find`); Central-only RTSTRUCT got ROI names by C-GET | `dataset_series.split` = train / valid / valid,valid_gt from the lists; 1,057 list UIDs found nowhere; some bundles are list-only (patients, no series); MR_Totalseg skipped (meta.csv only) |

Both imports are idempotent and cheap to re-run (deploy scans cached). Details: docs/DATABASE.md.

Map DB `dataops_deid_map` (own account): original↔pseudonym rows from pseudonymised pilot runs and the
copied enc maps. Never shown outside the admin pages; backed up nightly.

**The dataset catalogue (2026-11-17, CONTRACT §78.7, U208).** Every known dataset, downloaded or not: the audited
list (`~/dataops-inbox/latest_audited_20260821_corrected.xlsx`, sheet `latest`, 348 rows × 35 columns; never commit the
file) imported whole into `catalog_entries.fields`, plus one entry per internal folder (`Onco_dataset`,
`pseudonymized_data`). Availability = the list's 다운로드 여부 corrected by a read-only listing of the NAS roots
(`catalogue.ROOTS`); exact names / list paths are confirmed automatically, similar names are proposals a person confirms
on `/catalog/<id>`. Internal → commercial use yes; public → from the licence text, unclear → unknown (never yes). Hand
edits live in `*_override` columns and are never overwritten by a re-import. Sizes / file counts come from the nightly
throttled walk (02:30, ≤ 500 entries/s, 3 h budget, cached). First import: 373 entries (348 list + 25 internal);
availability 208 downloaded · 17 downloading · 110 not downloaded · 13 blocked · 3 failed · 22 unknown; commercial use
224 yes · 74 no · 75 unknown. Nothing is downloaded by the catalogue (U156).

**One dataset list (2026-11-19, CONTRACT §78.8, U210).** 데이터셋 (`/datasets`) shows the registered datasets and the
catalogue entries together, one row per dataset with its stand (등록 · Central 전송 / 등록됨 / 받음 (미등록) / 받는 중 /
받지 않음 / 차단 / 실패 / 모름), source, licence, commercial use, prefix and modality (`dataset_list.py`). A catalogue entry
and a registered dataset are one row only via an intake run's folder, the same PatientID prefix, or a person's link
(`catalog_dataset_links`, migration 0009); a name match is a proposal. `/catalog` redirects to `/datasets`. First build:
499 rows = 373 catalogue entries (AMOS 2022 (CT) and (MR) are one row with the registered AMOS run, sent to central) +
127 registered datasets outside the catalogue; 128 registered rows, 371 not registered.
**Open proposals decided (2026-11-20, D-LINKS, D370).** Every proposal was decided on evidence by "orchestrator (D370)",
the evidence in the decision's note (`catalog_matches.note` is migration 0010): entry ↔ registered 3 confirmed
(TCGA-READ ×2 ↔ TCGA_READ_2026, test_HNN), 5 rejected (internal Prostate folder ↔ bundles / old-DB set of other sizes);
entry ↔ folder 42 confirmed, 11 rejected, 4 open (RIDER-LungCT-Seg, EAY131 ×3: counts disagree). `/datasets` 496 rows
(128 registered, 368 not). Undo on the entry page.
**One row per dataset + dataset buttons (2026-11-23, CONTRACT §102, U218).** Same-name list rows (one per modality,
or repeated in the list's second section) are one row (`dataset_list.same_name_groups`; different confirmed folders
or links keep them apart): `/datasets` 373 rows (128 registered, 245 not). Each row, the entry page and the dataset
page carry 샘플 / 파일럿 / 로컬 SCP (`row_actions.py`, `web/dataset_actions.py`): sends go through a confirmation page
(destination + subject count) and an existing job (`pilot`, new `local` = the CLI's local-only flow from a PLANNED
run), admin-only through the hub, never Central; a button that cannot run says why and links the next step. Samples:
≤ 3 subjects, 3 axial PNGs each with label contours (`preview.py`), cached in `~/.cache/ai-platform-dataops/previews`
(200 MiB cap, outside the backup, `python -m dataops previews --purge`).

**Finding a dataset (2026-12-04, D-FIND, U291).** 데이터셋 has one search box on top that filters as you type (name, aliases incl. NAS folder names / TCIA collection / subject-ID prefix / acronym, prefix, modality, region, ROI; 'lnctv' finds 'LN CTV'). Each row has one status with the next step (central · running · failed · pilot · analysed · registered · nas_only · not_on_nas, `dataset_status.py`). Public NAS folders that no entry holds are rows of their own (`/mnt2/data/Public_dataset/TCIA` is a root, so its collections are folders); the scan probes each folder read-only (format, cases, subject prefix, LICENSE line; migration 0011). Rows open their detail (`/catalog/<id>`, `/datasets/folder/<id>`): paths, licence + citation, counts per modality, deploy bundles that use the dataset, intake history. Catalogue entry 107 (SegRap 2025 LN CTV = LNCTVSeg) was linked to its two folders with evidence (coordinator OK). 435 rows on 2026-12-04.

**Dashboard search and the worker reload (2026-12-07, A-DO-SEARCH, U313).** The dashboard (`/`) has one search box on top (`/` focuses it) that lists datasets as you type from the one dataset list (`/find.json?q=`, `dataset_list.find`; without the script the form submits `?q=`): name, aliases, TCIA collection id, source (TCIA, Grand Challenge, Kaggle, … from the list link, or a folder under `TCIA/`), modality, body part, disease / keyword (구축목적, 포함 영상 요약, RT 객체 범위) and provider (데이터 수집 나라 / institution); case, hyphen, underscore and space do not matter, parts of words do (`dataset_status.matches`). Each hit shows source, modality, subject / series counts, stage (catalogued · analysed · pilot done · in Central, or running / failed) and links to its page; an empty result says so and points to 새 분석 and `catalog-import`. `/search` lists the same hits. The same collection in two NAS roots is one row. **The job worker now restarts itself from the tree** when a `dataops/*.py` changed (checked before each job and every 30 s idle, `jobs.code_stamp`, same pid): a worker started 2026-11-23 had failed the user's NSCLC-Radiomics analysis with `ImportError: cannot import name 'OUR_LABEL_REASON' from 'dataops.rules'` (old rules.py, new spec.py) because deploys used `restart-web` only.

**Naming policy v1.0 (2026-12-07, A-DO-POLICY, U317, §136).** PatientID = `<DatasetName>_<original case ID>`. `dataops/naming.py` holds the rules (name 3–32 of letters, digits, hyphen, letter first, no trailing hyphen, no task numbers; case ID chars A-Z a-z 0-9 - _ . else '-', mapping kept; ≤ 64), the registry (`dataset_names`, `case_id_map`, migration 0012; `name-register`, `names`, `name-check`) and the four header tags. A plan is v1.0 when `dataset.dataset_name` is set (with `title`, `source`); the agent proposes those three instead of a prefix. The freeze step writes PatientID/PatientName and (0012,0020/0021/0010/0040) and nothing else (pass-through, converted image and RTSTRUCT alike); original values of those four go to the run's `header_originals.json`. The registered name and its aliases feed the dashboard / 데이터셋 search; rows and details show the name and the PatientID form. `/policy` renders `docs/POLICY.md` (the Notion text, verbatim) with the registered names.

## 6. Runs on disk (`runtime/runs`)

| Run | Data | Status |
|---|---|---|
| 20261101T204942-01d59b23 | AMOS (public) | CENTRAL_SENT, registered |
| 20261028T191410-e4d4c39c | AMOS, first try with the old prefix `AMOS` | PILOT_SENT (two cases sit in OncoStudio under the old ID) |
| 20261030T203648-c8800318 (PILOT_SENT); 20261030T102514-a36f8f81, 20261030T141153-ab218947, 20261030T201545-daac20aa (PILOT_READY) | CIRT (internal prostate CT + RTSTRUCT, pseudonymised) | local review only — duplicates of the same data; **not for Central** |
| 20261031T061554-cac8965b, 20261031T055249-d76925c6 | HNN_GTV (`INT_HNN_CT_GTV_IO`, pseudonymised), MM_PLV_GTV | PILOT_SENT — local review only, not approved |
| 20261030T115544-679ee22e, 20261101T004152-228df0e1 | Task04_Hippocampus, Task02_Heart (public) | PILOT_SENT — not approved |
| 20261031T055249-1532fe83, 20261031T061554-6ee801e2 | Prostate-3T, CT-ORG | PLANNED |
| 20261030T195103-6f2ec0d5, 20261031T055249-83b5e739, 20261031T055249-99421f76 | CIRT, CT-ORG, HNN_GTV early attempts | ANALYSIS_FAILED (superseded) |

`python -m dataops runs` lists them; each has a page at `/runs/<run_id>`. Since 2026-11-09 (DO2) only
20261101T004152-228df0e1 holds image files; every other run's images were purged (records kept).

## 7. Web pages

**Four tabs:** 대시보드 `/`, 데이터셋 `/datasets`, 데이터 열람 `/tables`, 정책 `/policy` (A-DO-TABS 2026-12-07, A-DO-FIND
2026-12-08). **데이터 열람** (`web/dataset_view.py`) is dataset-centred: a dataset-name search with suggestions and the
plain list of datasets we hold data of; `/tables/ds/<key>` (key of the one dataset list: e<entry> / d<uuid> /
f<folder>) shows 메타데이터 (every field, '—' gaps), 헤더 (a chosen series' header from the run's frozen file or
`purged_headers.json`, else the DB's stored values; vary/constant summary), 추가된 정보 (what each intake run wrote:
PatientID mapping — never for a pseudonymised run —, Clinical Trial tags, de-id on/off, conversions, label→ROI,
overwritten tags, edit history; catalogue hand edits) and 케이스 (series and headers open in place). Not merged with
데이터셋, which stays the catalogue / intake list with its buttons. **`/tables/raw`** (was `/tables`, linked once as
원본 테이블 (고급)) is one read-only page for the management DB: a compact line (schema, migrations, rows, live badge), a
picker (`?t=`: the joined views `view-series` / `view-patients` first, then every base table of `public_dataops`
with its row count, then the map DB's four tables, counts only, 숨김 — their rows, page, CSV and row view answer 403),
the picked table as a grid (every column, sort, text filter, exact filters, paging, CSV of the filter) and 기존 DB
as a collapsed section read when opened (`static/legacy.js`). Former URLs redirect (307, query and hub prefix kept):
`/tables?t=…`, `/db`, `/db/<table>`, `/browse`, `/legacy` → `/tables/raw…`; `/central` → `/#central` (a dashboard section, cached
until a journal or the transfer_results count changes). `/search` and `/new` answer as before, without a tab.

`/` dashboard (search box, 새 데이터셋 분석 button, run list, Central section) · **`/datasets`** the one dataset list (§78.8: registered + catalogue, stand, filters in the URL, counts,
비상업 제외, CSV/xlsx; `/catalog` redirects here) · `/catalog/<id>` entry pages (every field, folder confirm, registered
dataset link, hand edits) · `/new` start an analysis · `/runs/<run>` report, plan edits, pilot, approve, publish, sample
views (source vs outgoing values), slice viewer with RTSTRUCT contours · `/reports` compare datasets ·
`/#central` everything sent to Central · `/datasets/<uuid>`
(split / modality / ROI filters) · `/series/<uid>` (datasets holding it, ROI, referenced image, siblings,
transfers) · `/search` (datasets, ROI names, patients, series; results link into `/tables/raw`) · **`/tables/raw?t=view-series|view-patients`** (formerly `/browse` "표": one flat table per
series or per patient; search panel with dataset and ROI suggestions, ROI matching the RTSTRUCT and the image
it points at, ticks for modality/split/origin, date range, a field per column, chips, column picker, CSV) ·
`/tables/raw?t=<table>` raw tables (live) · `/tables/raw?legacy=1` existing DB's schema and compatibility · `/backups` · `/health` (no token).
The dashboard and `/datasets` have a 접두어 (PatientID prefix) column; for a policy v1.0 run it shows the dataset name.
`/policy` (nav 정책) shows the naming policy v1.1 from `docs/POLICY.md` with the registered names and their public / in-house field.
**ROI review (A-DO-ROIQ, 2026-12-08):** the ROI section of a 데이터 열람 dataset page is a table — ROI · cases with it / all ·
empty contours · volume · slices · status chip (미검토 / 사용 가능 / 주의 / 사용 불가) · reason · standard name · reviewer /
date — with 고치기 and 이력 per row and a bulk "선택한 ROI를 … 로 표시". A person sets the status (`roi_reviews`, every
change in `roi_review_history`; no row = not reviewed; keyed by dataset_uuid, which a piloted run already has). The
automatic numbers never set it: cases come from the DB / plan on page load; the rest from the 계산하기 job (`roistats`,
reads our runs' RTSTRUCTs or label maps and the deploy bundles' files; existing-DB and Central-found series have no file
here). `/datasets` and `/search` have the ROI 검토 filter (`roiq=usable|hide_not_usable`) and show the chip; the list
search also finds datasets by the ROI names of their RTSTRUCTs. The first real review is the user's; tests never write
the production DB.

**The hub door (2026-11-09, CONTRACT §79):** the hub's 데이터 운영 page frames this same web through its proxy at
`/dataops-ui/`. Pages honour `X-Forwarded-Prefix` (`web/prefix.py`); CSP `frame-ancestors 'self'`; a request with a
hub bearer signed with the secret in `DATAOPS_HUB_SECRET_FILE` (`web/hubauth.py`) is gated by role — admin writes,
research (hub lead) reads, general 403 — and writes are attributed to `hub:<user>`. Without a token nothing changes.

## 8. Open threads (not done / waiting on the owner)

- **AMOS tier**: registered and sent as `AMOS_ABD_MRCT_PUB`, but the Notion example lists `AMOS_ABD_MRCT_NC`;
  the licence/tier question was raised, not settled.
- **CIRT**: several pilot runs of the same data exist (duplicates); clean-up not decided. CIRT and YCC 4D Liver
  contain identifiers in folder names and tags — never ingest as-is; YCC needs a de-id profile + path
  scrubbing and an owner decision first.
- **Security**: the web has no login while bound to the LAN; the legacy DB account is a shared root —
  a SELECT-only account and a password rotation were recommended to the owner; not done.
- **Not implemented**: verification of received objects on Central (scpdb read-back); metadata editing with
  revisions beyond the plan's reviewable fields. An export into oncolabdb is **not wanted** (owner 10-29).
- **Naming**: the duplicate check covers the registry and the prefixes in the management DB; older prefixes that
  are only in the Notion Data List are not mirrored (look them up there). Track P keeps NIfTI on 138 instead of
  converting.
- **Performance**: dashboard ~1.3 s (the first after a restart ~5 s: the Central section's joins, then cached); `/browse` patient view ~1–2 s (aggregates over all memberships).
- **Report**: plreport topic `ai-platform-dataops` — 실험 2 (system summary,
  https://plreport.oncosoft.io/topics/ai-platform-dataops/02/index.html) is as of 11-01 and lacks Central
  send, progress UI, NFS fallback, Central page, legacy/deploy imports and the catalogue/browse pages. Update
  only when asked (`aireport pull ai-platform-dataops/02`).

## 9. Where to read more

README.md (Korean overview) · AGENTS.md (constraints) · docs/WORKFLOW.md (flow contract) ·
docs/IMPLEMENTATION.md (milestones M1–M5) · docs/DATABASE.md (schema, legacy and deploy imports) ·
docs/OPERATIONS.md (components, web pages, Central, local SCP, NFS, backup, restore) ·
docs/VALIDATION.md (recorded proofs) · docs/CONTEXT.md (early facts) · `.claude/skills/public-dataops`
(how to drive the pipeline) · `.claude/skills/dataset-intake` (naming + folder layouts).
