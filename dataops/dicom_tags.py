"""Descriptive DICOM tags a plan may add to converted series (D-PILOT, U291: "fill as much metadata as can be
found").

`plan["dicom_tags"]` (every converted series) and `series["dicom_tags"]` (one series, wins over the plan's) map a
DICOM keyword to a value. Only the keywords below are accepted: descriptive, non-identifying attributes. PatientID,
names, dates and UIDs stay with the pipeline (validate_plan derives them), so a plan cannot put an identifier into
the outgoing files through this field. The values come from the dataset's own documents (paper, readme, list,
NIfTI header); say where each came from in `dicom_tags_source` (kept in the plan, not written to DICOM).
Applied in prepare.py after conversion, before hashing, so the frozen bytes carry them.
"""
from __future__ import annotations

import re
from pathlib import Path

import pydicom
from pydicom.datadict import dictionary_VR, tag_for_keyword

# keyword -> where it may go: "any" (image and RTSTRUCT), "image", "rtstruct" (top level of the RTSTRUCT),
# "roi" (every item of StructureSetROISequence / RTROIObservationsSequence of the RTSTRUCT)
ALLOWED = {
    "PatientSex": "any", "PatientAge": "any", "PatientIdentityRemoved": "any", "DeidentificationMethod": "any",
    "BodyPartExamined": "any", "InstitutionName": "any",
    "ClinicalTrialSponsorName": "any", "ClinicalTrialProtocolID": "any", "ClinicalTrialProtocolName": "any",
    "ClinicalTrialSiteID": "any", "ClinicalTrialSiteName": "any", "ClinicalTrialSubjectID": "any",
    "ClinicalTrialTimePointID": "any", "ClinicalTrialTimePointDescription": "any",
    "ClinicalTrialCoordinatingCenterName": "any", "ClinicalTrialSeriesID": "any",
    "ClinicalTrialSeriesDescription": "any",
    "Manufacturer": "image", "ManufacturerModelName": "image", "KVP": "image", "ContrastBolusAgent": "image",
    "ContrastBolusRoute": "image", "ContrastBolusIngredient": "image", "PatientPosition": "image",
    "ProtocolName": "image", "ImageComments": "image",
    "StructureSetLabel": "rtstruct", "StructureSetDescription": "rtstruct",
    "ROIGenerationAlgorithm": "roi", "ROIGenerationDescription": "roi", "RTROIInterpretedType": "roi",
}
MAX_LEN = {"CS": 16, "SH": 16, "LO": 64, "DS": 16, "IS": 12, "AS": 4, "ST": 1024, "LT": 10240}
CS_RE = re.compile(r"[A-Z0-9 _]*")
AS_RE = re.compile(r"\d{3}[DWMY]")
ENUMS = {"PatientSex": {"M", "F", "O"}, "PatientIdentityRemoved": {"YES", "NO"},
         "ROIGenerationAlgorithm": {"AUTOMATIC", "SEMIAUTOMATIC", "MANUAL"},
         "RTROIInterpretedType": {"EXTERNAL", "PTV", "CTV", "GTV", "TREATED_VOLUME", "IRRAD_VOLUME", "OAR",
                                  "BOLUS", "AVOIDANCE", "ORGAN", "MARKER", "REGISTRATION", "ISOCENTER",
                                  "CONTRAST_AGENT", "CAVITY", "BRACHY_CHANNEL", "BRACHY_ACCESSORY",
                                  "BRACHY_SRC_APP", "BRACHY_CHNL_SHLD", "SUPPORT", "FIXATION", "DOSE_REGION",
                                  "CONTROL"}}
SEQ_OF = {"ROIGenerationAlgorithm": "StructureSetROISequence", "ROIGenerationDescription": "StructureSetROISequence",
          "RTROIInterpretedType": "RTROIObservationsSequence"}


def problems(tags, kind: str, where: str) -> list[str]:
    """Why `tags` cannot be written to a series of `kind` ("nifti" image or "rtstruct"); empty when fine."""
    if tags in (None, {}):
        return []
    if not isinstance(tags, dict):
        return [f"{where}: dicom_tags 는 {{키워드: 값}} 객체여야 합니다"]
    out = []
    for kw, value in tags.items():
        scope = ALLOWED.get(kw)
        if scope is None:
            out.append(f"{where}: dicom_tags {kw!r} 는 허용 목록에 없습니다 (식별자·날짜·UID는 파이프라인이 정함)")
            continue
        if kind == "nifti" and scope in ("rtstruct", "roi") or kind == "rtstruct" and scope == "image":
            continue                                    # plan-level tags reach both kinds; the other kind skips it
        vr = dictionary_VR(tag_for_keyword(kw))
        text = str(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else value
        if not isinstance(text, str) or not text.strip():
            out.append(f"{where}: dicom_tags {kw}: 빈 값 또는 문자열이 아님")
            continue
        if len(text) > MAX_LEN.get(vr, 64):
            out.append(f"{where}: dicom_tags {kw}: {vr} 길이 {MAX_LEN.get(vr, 64)}자 초과")
        if vr == "CS" and not CS_RE.fullmatch(text):
            out.append(f"{where}: dicom_tags {kw}: CS 값은 대문자·숫자·공백·_ 만")
        if vr == "AS" and not AS_RE.fullmatch(text):
            out.append(f"{where}: dicom_tags {kw}: 나이는 nnnY / nnnM / nnnW / nnnD")
        if vr == "DS":
            try:
                float(text)
            except ValueError:
                out.append(f"{where}: dicom_tags {kw}: 숫자가 아님")
        if kw in ENUMS and text not in ENUMS[kw]:
            out.append(f"{where}: dicom_tags {kw}: {sorted(ENUMS[kw])} 중 하나")
    return out


def effective(plan: dict, series: dict) -> dict:
    """The tags one series gets: the plan's, then the series' own on top, limited to what fits its kind."""
    merged = {**(plan.get("dicom_tags") or {}), **(series.get("dicom_tags") or {})}
    kind = series["kind"]
    return {kw: str(v) for kw, v in merged.items()
            if kw in ALLOWED and not (kind == "nifti" and ALLOWED[kw] in ("rtstruct", "roi"))
            and not (kind == "rtstruct" and ALLOWED[kw] == "image")}


def apply(path: Path, tags: dict) -> None:
    """Write `tags` into one DICOM file in place (pixel data untouched)."""
    if not tags:
        return
    ds = pydicom.dcmread(path)
    for kw, value in tags.items():
        if ALLOWED[kw] == "roi":
            for item in ds.get(SEQ_OF[kw], []):
                setattr(item, kw, value)
        else:
            setattr(ds, kw, value)
    ds.save_as(path, enforce_file_format=True)
