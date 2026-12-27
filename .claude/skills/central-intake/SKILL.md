---
name: central-intake
description: Take ONE public dataset from its NAS folder to the Central SCP, start to finish - read-only preflight (format, UIDs already in our DB, duplicate folders, licence, disk), analysis, consistency check, local pilot, owner approval, Central publication, record. Use when the owner asks to upload / intake a public dataset to Central, asks which dataset to do next, or asks to continue the one-by-one intake.
---

# One public dataset to Central

One dataset per pass. Finish it, or record why it stops, before the next one: only one run may hold images (§78.6).
This skill is the order of work and the consistency checks. Commands and the browser flow are in `public-dataops`;
names, vocabulary and layouts are in `dataset-intake`. Talk to the owner in Korean.

## Who says go

| Order | What it allows |
|---|---|
| The owner's bulk order of 2026-12-23 | labelled public datasets, CT and MR only (no PET), commercial use Y or N. The local pilot and the automatic checks replace pressing approve in the web; `publish_set.py` records that in the approval note |
| Unknown licence | stop: find the licence text first, then set Y or N |
| Restricted / access-controlled (HECKTOR2025, MM-WHS, L2R22) | stays out |
| Anything else (in-house data, PET, unlabelled data, a run that failed a check) | the owner's words for that dataset, and their own approval in the web |

The local SCP (OncoStudio) has to be on for the pilot of each dataset only. Central and the DB do not use it.

## The bulk way: one dataset, scripts in `scripts/`

`set -a; . ~/.config/ai-platform-dataops/env; set +a; PY=~/.venvs/ai-platform-dataops/bin/python`

1. **Recipe** in `fullplan.py`: a row in `N` (NIfTI / MHA / NRRD: sources by file pattern, case regex on the file or folder
   name, modality, label names, the channel a label is drawn on) or `D` (original DICOM: only the folder and the licence).
   Take label names from the provider's file, and compare them with the values found in the label maps.
2. **Plan**: `$PY scripts/fullplan.py NAME` (reads headers, sends nothing). It keeps CT / MR series that carry a label, their
   co-registered channels and the label. Everything else is excluded with a reason. Compare `subjects` with the provider's count.
   Many "no matching image" labels mean an incomplete download: hold the dataset.
3. **Dry run**: `$PY scripts/publish_set.py NAME`. Adds the questions to Central (below).
4. **Go**: `scripts/queue.sh NAME ...` = name registration, pilot to the local SCP, checks, approval note, full freeze, the
   same checks on every case, Central, DB, purge, then `verify_set.py`. A dataset that fails before Central is cleared by
   `discard.py` (allowed by the user 2026-12-24, only for these runs and only when nothing went to Central) and the next one
   goes on; two in a row, or any problem at or after the Central send, stop the queue. Do not run `fullplan.py` while a
   dataset is being sent: it cut the send rate to a third.
5. **Look, before Central** (user 2026-12-24: "너가 직접 다 살펴봐야해 쏘기 전에"). The queue stops after the full freeze. Run
   `$PY scripts/look.py RUN 3` (2-3 cases are enough, user 2026-12-24: smallest, largest, one at random; more only when something looks odd), open every sheet yourself (orientation, contours on the right structure, names, odd cases) and
   compare with the provider's description. Then `look.py RUN --ok "<what you saw>"` and `publish_set.py NAME --resume RUN`, then
   `verify_set.py RUN 25`. Run long jobs as `job.sh step.sh …` / `job.sh segcheck.py RUN` (own scope: systemd-oomd took the terminal with the job twice). `step.sh NAME RUN NEXT` does the send, the verification, the report and the freeze of the next set in one background job.
   Never write the note without having opened the sheets, and never script it. All 3 cases MUST be seen by the
   agent's own eyes for every dataset; passing automatic checks never replaces it (user 2026-12-24).
   Check that each ROI NAME says what the provider's label value means (paper, its feature table), not only that the contour fits: BraTS-TCGA
   label 1 is the non-enhancing core, not necrosis alone.
   A case that looks odd (tumour in a strange place, ROI not visible, CBCT too dark): `lookcase.py RUN CASE OUT.png [ROI]` draws all its series, zoomed on the ROI.
   DICOM SEG sets: `segcheck.py RUN` (after the plan, ~1 min) lists labels that miss their slices; draw those with `segdraw.py RUN OUT.png CASE...`,
   look, and put a case whose provider label is wrong in `BAD` of fullplan.py with the reason.
   On the sheet, compare the header's `right=/down=` with the anatomy you see: MSD-Heart says axial but shows sagittal slices (the
   provider's NIfTI has a default orientation); such a set gets a note in the registry. A set already in Central: `look_central.py RUN 8`.
   **Labels in separate files** (`A` in fullplan.py, `dataops/labels_on_dicom.py`): the round trip, `verify_set.py` and the Dice all use the same
   placement, so they are blind to a wrong flip; only the pixels show it. For mode `index` measure the HU spread inside the label over ALL cases
   through `labels_on_dicom.place` itself, for each flip, before the freeze, never with a separate script's own slice order (Pancreas-CT 2026-12-28:
   images stored upside down, so the slice normal points to the feet; "flip z" was wrong, the numbers were 1.0, and the look caught it).
   **Read** `runtime/central/NAME.log` and `NAME.verify` yourself before you call it done.

`verify_set.py RUN [n]` shares no code with the converter: C-FIND of every series (count, PatientID), the DB rows, and
n RTSTRUCTs read back from Central. Converted labels are compared with the original label file in volume (5 %) and centre
(1.5 mm), so a flip or a shift shows. An RTSTRUCT that was sent unchanged must equal the provider's contours.

6. **Names**: `$PY scripts/names.py` lists the other names, region, modality and catalogue entry of every dataset (`META`), the
   sets that Central holds under an earlier ID (`OLD`) and the copies that are not uploaded (`COPIES`). Add a new dataset
   there first. `publish_set.py` writes its row; `names.py --write` writes the rest. Then search the web for one alias.
7. **Report**: `$PY scripts/progress.py ~/aireport-work/ai-platform-dataops/04 --watch` rewrites the plreport page from the DB and
   the `.verify` files, and pushes it whenever a dataset finishes.

### Already in Central?

People uploaded public data by hand before this system, under the bare case ID. Our DB does not know all of it. So ask
Central itself: original DICOM by StudyInstanceUID (a case found there is excluded), converted data by the bare case ID
(any hit stops the dataset). Numeric case IDs match unrelated patients and prove nothing. Wildcard queries take
15 s or more each: use exact IDs.

Known: MSD-Lung, HaN-Seg and PROSTATEx-Seg-HiRes are in Central under bare IDs. KiTS19 is a part of KiTS23, and the LiTS
batch here is a part of MSD-Liver: send one of each pair. MU-Glioma-Post and UCSD-PTGBM lack channels on the NAS.

## The careful way: a new kind of dataset, through the web

1. **Preflight** (read-only, under a minute), from the repo root:
   `set -a; . ~/.config/ai-platform-dataops/env; set +a; PYTHONPATH=. ~/.venvs/ai-platform-dataops/bin/python .claude/skills/central-intake/scripts/preflight.py "<folder>"`
   - `STOP` lines: do not analyse. Tell the owner the reason and propose another dataset or the fix.
   - `CHECK` lines: settle each one before step 4. A partial scan is a sample: say so, never "all files".
   - Series already in our DB: find out under which name and PatientIDs, and ask. Never send the same images a
     second time under a new PatientID.
     The check reads our DB, not Central: "none in our DB" does not prove Central has none.
2. **Facts from the provider's page**: licence text and URL, version, citation, case count, who drew the labels.
   Commercial use stays `U` when the text does not settle it (approval refuses `U`; the owner decides).
   Restricted / access-controlled data: ask whether the agreement allows a copy on Central.
3. **Analyse** (`python -m dataops analyze DIR --wait`; this is a paid agent run) and read the standard report. Then
   go through the consistency list below and fix the plan through a new analysis or a re-plan, never by editing files.
4. **Pilot** (order: table above): CT and MR both represented, labelled cases, one odd case (other spacing,
   other scanner, missing label). Check with C-FIND, and ask the owner to look at image + contours in OncoStudio.
5. **Approval**: by the owner in the web, or by the bulk order above.
6. **Publish**, then check: accepted = manifest count, DB registered, images purged.
   A partial send is retried from the journal (only what was not accepted); never start a new run for it.
7. **Record**: STATUS line through `report.sh` (counts, no patient identifiers), and add what was new about the layout
   to `dataset-intake/layouts.md` so the next dataset like it needs no thinking.

## Consistency list - the same answer for every dataset

- [ ] Dataset name passes `name-check`; PatientID = `PUBLIC_<DatasetName>_<original case ID>` and is unique.
- [ ] The four Clinical Trial tags are set by the freeze step (dataset name, title, source, original case ID).
- [ ] Subjects and series in the plan = the provider's numbers, or every difference is explained in the report.
- [ ] Every file is decided: sent, or left out with a reason (unclassified = 0).
- [ ] Labels are the provider's own; our predictions and pseudo-labels never go (U293).
- [ ] Label form: label maps become RTSTRUCT. DICOM SEG becomes RTSTRUCT too (owner 2026-12-23). A finding names every
      SEG that stays SEG (coded masks, a study that already has an RTSTRUCT); report the count before the pilot.
- [ ] ROI names keep the provider's wording; the standard name goes to the ROI review table, not the file.
- [ ] Non-image objects (RTDOSE, RTPLAN, REG, PR, SR) are kept or left out on purpose, and the report says which.

## When the pipeline cannot read the layout

Prefer a small, tested change in `dataops/` (spec / inventory / rtstruct) over a one-off conversion: the source path and
hash stay traceable and the next dataset gets it for free. Reproduce it with a synthetic test first, run the whole
suite, commit, `restart-web`. Never write converted files to the NAS, and never convert outside the run and point the
pipeline at the result without asking the owner. Archives: ask before unpacking (size, place).
A label on another grid, a 4D volume or a PET NIfTI is not forced through: leave it out with the reason, or ask.

## Size

The frozen copy sits on `/drive` until Central has it. If the preflight says it does not fit, stop: sending a dataset in
parts is not implemented. Do not free space by deleting other runs' or other projects' files.
