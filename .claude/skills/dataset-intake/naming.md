# Naming: dataset name, PatientID, PatientName (policy v1.1)

This is the naming policy **v1.1, in force since 2026-12-08** (CONTRACT §136 and §136.1, D443, D448). v1.1 adds the
`PUBLIC_` prefix for public data; everything else is v1.0 of 2026-12-07. The master copy is the Notion
page "04-1. Data prefix 규칙" (https://app.notion.com/p/36839514d38180d3a8d3e2b242549e68). The platform's copy is
`docs/POLICY.md`, and the DataOps web shows it on the 정책 page. If this file and Notion differ, Notion is right.

## PatientID

```
public data:    PUBLIC_<DatasetName>_<original case ID>
in-house data:  <DatasetName>_<original case ID>
```

- Examples: `PUBLIC_NSCLC-Radiomics_LUNG1-233`, `PUBLIC_MSD-Heart_la_003` (public); `SMC-Esophagus_0001`,
  `YCC-HNN_0001` (in-house).
- Why the prefix: a PACS or OncoStudio patient list is searched by PatientID only, and the database field "source"
  is not visible there. Searching `PUBLIC_*` lists all public data; everything else is in-house.
- **Public** = obtained from a public source (TCIA, challenges, Zenodo, figshare, Decathlon …), whatever its licence;
  a synthetic set built from public data is public too. **In-house** = hospital or company data, whose name is
  `<institution code>-<content>`.
- The system decides public / in-house from the dataset name (an institution code at the front means in-house) and
  adds `PUBLIC_` itself. **Never write `PUBLIC` into `dataset.dataset_name`.** `PUBLIC` (any case) is reserved: it is
  neither a dataset name nor an institution code.
- PatientName is the same string as PatientID.
- The whole ID, `PUBLIC_` included, is at most 64 characters (DICOM LO).
- Reading an ID: a leading `PUBLIC_` is dropped first; then the **first** underscore separates the dataset name from
  the case ID. That is why a dataset name has no underscore.
- Source, region, modality and licence are **not** part of the ID. They are database fields.

## Dataset name

| Rule | Value |
|---|---|
| One dataset = one name | It is fixed at intake. Other names (aliases) are kept in the registry for the search only. |
| Public data | The provider's own official name, with spaces as hyphens: `NSCLC-Radiomics`, `RIDER-Lung-CT`, `Pancreas-CT`. |
| Collections | The collection's short name plus the content. The Medical Segmentation Decathlon uses the organ, not the task number: `MSD-Liver`, `MSD-Lung`, `MSD-Pancreas`. |
| In-house and hospital data | `<institution code>-<content>`, for example `SMC-Esophagus`, `YCC-HNN`, `NCC-Cervix-MR`. The codes are in `codes.json` → `institutions`. |
| Synthetic data | The generator's name stays in the name (`TumorSynth-Esophagus`), so it never mixes with real patients. |
| Characters | Letters, digits and hyphen only. No underscore, space, Korean or brackets. |
| Length | 3–32 characters, starts with a letter, does not end with a hyphen. |
| Unique | Case-insensitively unique against every registered name and alias and every earlier prefix, legacy ones included. |

Bad names:
- `NSCLC_Radiomics` has an underscore.
- `Decathlon-Task03` uses a task number, which does not say what is in it.
- `TCIA_THX_CT_LUNG1_NC` is the retired prefix form; it does not say which dataset it is.

## Case ID

- Use the provider's own case ID, unchanged, so the paper, the provider's table and the label files still match it.
- Allowed characters are letters, digits, `-`, `_` and `.`. Any other character becomes a hyphen, and the mapping
  is kept (plan `case_ids`, DB `case_id_map`).
- One patient has one ID. Several sequences (T1, T2) or time points of a patient are series or studies under that ID.
- If the provider gives no ID, number the cases `0001`, `0002` … and keep the mapping.
- For NIfTI, the original case ID is the subject key that `subject_pattern` takes from the file name. For DICOM, it
  is the PatientID tag.

## What goes into the DICOM header

Only these tags change. Every other tag of an original export stays as it is, and de-identification runs only when
the user switches it on (U292).

| Tag | Value |
|---|---|
| (0010,0020) PatientID, (0010,0010) PatientName | `PUBLIC_<DatasetName>_<original case ID>` (public) or `<DatasetName>_<original case ID>` (in-house) |
| (0012,0020) Clinical Trial Protocol ID | the dataset name (no `PUBLIC_`) |
| (0012,0021) Clinical Trial Protocol Name | the dataset's full title |
| (0012,0010) Clinical Trial Sponsor Name | the source: the provider or repository, e.g. `TCIA` |
| (0012,0040) Clinical Trial Subject ID | the original case ID |

If the original file already has a value in one of these four tags, the run record keeps it
(`header_originals.json`) before it is overwritten.

## In the proposal (analysis agent)

The proposal does not take a prefix any more. Fill these three fields:

- `dataset.dataset_name`: the dataset name, following the rules above.
- `dataset.title`: the dataset's full title, as the provider writes it.
- `dataset.source`: the provider or repository, e.g. `TCIA`, `Grand Challenge`, `Zenodo`, or the hospital.

The plan check (`dataops/naming.py`, `plan.validate_plan`) refuses a name that breaks a rule. A person (the
Curator) confirms the name and registers it (`python -m dataops name-register`). Check a name by hand with
`python -m dataops name-check <name>`.

## Never renamed

- Prefixes given before 2026-12-07, and anything already in Central, keep their IDs (v1.1 renames nothing in Central). For example, AMOS 2022 stays
  `AMOS_ABD_MRCT_PUB_…`.
- A name may still change while a dataset has only been piloted to a local SCP. After a Central send it never
  changes.
- The retired v0.x rule (`<SOURCE>_<REGION>[_<MOD>][_<SUB>]_<TIER>`) is kept in `codes.json` → `legacy_prefix_rule`
  only to read those older prefixes. Never use it for a new dataset.
