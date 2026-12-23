---
name: central-intake
description: Take ONE public dataset from its NAS folder to the Central SCP, start to finish - read-only preflight (format, UIDs already in our DB, duplicate folders, licence, disk), analysis, consistency check, local pilot, owner approval, Central publication, record. Use when the owner asks to upload / intake a public dataset to Central, asks which dataset to do next, or asks to continue the one-by-one intake.
---

# One public dataset to Central

One dataset per pass. Finish it, or record why it stops, before the next one: only one run may hold images (§78.6).
This skill is the order of work and the consistency checks. Commands and the browser flow are in `public-dataops`;
names, vocabulary and layouts are in `dataset-intake`. Talk to the owner in Korean.

## Three stops - the owner's words, for this dataset, in this conversation

| Before | What the owner says |
|---|---|
| the pilot goes to the local SCP | "send the pilot" (U156) |
| approval | the owner approves in the web; never press or run `approve` for them |
| Central publication | "send it to Central" for this approved run |

"Do them one by one" or "continue" starts steps 1-3 only. It is not a yes to any of these stops.

## Steps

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
4. **Pilot** after the owner's word: CT and MR both represented, labelled cases, one odd case (other spacing,
   other scanner, missing label). Check with C-FIND, and ask the owner to look at image + contours in OncoStudio.
5. **Approval** by the owner in the web.
6. **Publish** after the owner's word. Then check: accepted = manifest count, DB registered, images purged.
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
