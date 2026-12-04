"""Descriptive DICOM tags from the plan reach the frozen files (D-PILOT, U291) and labels pair with one channel
of a multi-channel subject (label_reference_regex)."""
import json

import nibabel as nib
import numpy as np
import pydicom
import pytest
from test_agent_flow import RS_CLASS, analyzed, make_settings

from dataops import dicom_tags
from dataops.plan import validate_plan
from dataops.prepare import prepare
from dataops.synthetic import CHALLENGE_PROPOSAL, make_challenge


@pytest.fixture
def challenge(tmp_path):
    return make_challenge(tmp_path / "public" / "SynChallenge")


def _tag(run, plan):
    plan["dicom_tags"] = {"BodyPartExamined": "ABDOMEN", "PatientIdentityRemoved": "YES",
                          "ClinicalTrialProtocolID": "SynChallenge"}
    for s in plan["series"]:
        if s["subject_key"] == "case_0001" and s["kind"] == "nifti":
            s["dicom_tags"] = {"ContrastBolusAgent": "iohexol", "PatientSex": "M", "PatientAge": "045Y", "KVP": 120}
        if s["subject_key"] == "case_0001" and s["kind"] == "rtstruct":
            s["dicom_tags"] = {"ROIGenerationAlgorithm": "MANUAL", "RTROIInterpretedType": "CTV",
                               "StructureSetDescription": "published labels of the dataset"}
    plan, errors = validate_plan(plan, run.load("inventory.json"))
    run.store_plan(plan, errors, "tags")
    return errors


def test_plan_tags_reach_frozen_image_and_rtstruct(tmp_path, monkeypatch, challenge):
    run = analyzed(make_settings(tmp_path, monkeypatch), challenge)
    assert _tag(run, run.load("plan.json")) == []
    m = prepare(run, "pilot")
    files = {i["series_uid"]: run.dir / i["path"] for i in m["instances"]}
    by_subject = {}
    for s in m["series"]:
        by_subject.setdefault(s["subject_key"], []).append(s)
    for s in by_subject["case_0001"]:
        ds = pydicom.dcmread(files[s["series_uid"]])
        assert ds.BodyPartExamined == "ABDOMEN" and ds.PatientIdentityRemoved == "YES"
        if ds.SOPClassUID == RS_CLASS:
            assert ds.StructureSetDescription.startswith("published")
            assert {r.ROIGenerationAlgorithm for r in ds.StructureSetROISequence} == {"MANUAL"}
            assert {o.RTROIInterpretedType for o in ds.RTROIObservationsSequence} == {"CTV"}
            assert "ContrastBolusAgent" not in ds                  # image-only tag stays on the image
        else:
            assert (ds.ContrastBolusAgent, ds.PatientSex, ds.PatientAge, float(ds.KVP)) == ("iohexol", "M", "045Y", 120)
            assert s["conversion_report"]["dicom_tags"]["PatientSex"] == "M"
    other = pydicom.dcmread(files[by_subject["case_0002"][0]["series_uid"]])
    assert other.BodyPartExamined == "ABDOMEN" and other.PatientSex == ""      # plan-wide only
    # the hashes in the manifest are of the tagged bytes
    from dataops.prepare import verify_artifacts
    assert verify_artifacts(run, m) == []


@pytest.mark.parametrize("tags, message", [
    ({"PatientID": "x"}, "허용 목록"), ({"StudyDate": "20200101"}, "허용 목록"),
    ({"PatientSex": "male"}, "CS"), ({"PatientAge": "45"}, "나이"), ({"KVP": "high"}, "숫자"),
    ({"ROIGenerationAlgorithm": "BYHAND"}, "MANUAL"), ({"BodyPartExamined": ""}, "빈 값"),
])
def test_identifiers_and_bad_values_are_refused(tags, message):
    assert any(message in p for p in dicom_tags.problems(tags, "plan", "plan"))


def test_tags_on_passthrough_dicom_are_refused(tmp_path, monkeypatch, challenge):
    run = analyzed(make_settings(tmp_path, monkeypatch), challenge)
    plan = run.load("plan.json")
    s = next(s for s in plan["series"] if s["kind"] == "nifti")
    s["kind"], s["dicom_tags"] = "dicom", {"PatientSex": "M"}
    _, errors = validate_plan(plan, run.load("inventory.json"))
    assert any("변환하는 시리즈" in e for e in errors)


def test_label_pairs_with_the_chosen_channel(tmp_path, monkeypatch):
    root = tmp_path / "public" / "TwoChannel"
    shape, affine = (24, 20, 8), np.diag([-0.8, -0.8, 2.5, 1.0])
    for d in ("imagesTr", "labelsTr"):
        (root / d).mkdir(parents=True)
    for ch in ("0000", "0001"):
        nib.save(nib.Nifti1Image(np.full(shape, -1000, dtype=np.int16), affine), str(root / "imagesTr" / f"vol_0001_{ch}.nii.gz"))
    lab = np.zeros(shape, dtype=np.uint8)
    lab[5:15, 5:12, 2:6] = 1
    nib.save(nib.Nifti1Image(lab, affine), str(root / "labelsTr" / "vol_0001.nii.gz"))
    base = {**CHALLENGE_PROPOSAL, "dataset": {**CHALLENGE_PROPOSAL["dataset"], "name": "TwoChannel"},
            "sources": [{"path": "imagesTr", "role": "image", "split": "train", "note": ""},
                        {"path": "labelsTr", "role": "label", "split": "train", "note": ""}],
            "excluded": [], "subject_pattern": {"regex": r"^(vol_\d{4})", "note": ""},
            "modality_rules": [{"regex": "vol_", "modality": "CT", "basis": "test"}],
            "label_pairing": "subject", "label_names": [{"value": 1, "name": "CTV"}], "pilot_subjects": []}
    run = analyzed(make_settings(tmp_path, monkeypatch, proposal=base), root)
    plan = run.load("plan.json")
    assert not any(s["kind"] == "rtstruct" for s in plan["series"])           # two channels: ambiguous
    assert any("후보 2개" in s["reason"] for s in plan["skipped"])
    run = analyzed(make_settings(tmp_path, monkeypatch, proposal={**base, "label_reference_regex": r"_0001\.nii"}), root)
    plan = run.load("plan.json")
    rs = [s for s in plan["series"] if s["kind"] == "rtstruct"]
    assert len(rs) == 1 and rs[0]["reference"] == "nifti:imagesTr/vol_0001_0001.nii.gz"
    assert plan["analysis"]["label_reference_regex"] == r"_0001\.nii"
    json.dumps(plan)


def test_our_predictions_are_never_converted(tmp_path, monkeypatch, challenge):
    """U293: only the provider's labels become RTSTRUCTs; our predictions / pseudo-labels are left out and refused."""
    import shutil
    pred = challenge / "predictions_20251204"
    shutil.copytree(challenge / "labelsTr", pred)
    base = {**CHALLENGE_PROPOSAL, "sources": CHALLENGE_PROPOSAL["sources"]
            + [{"path": "predictions_20251204", "role": "label", "split": "train", "note": "model output"}],
            "label_pairing": "subject"}
    run = analyzed(make_settings(tmp_path, monkeypatch, proposal={**base, "label_pairing": "same_name"}), challenge)
    plan = run.load("plan.json")
    assert not any(src.startswith("predictions_") for s in plan["series"] for src in s["sources"])
    assert any(e["path"] == "predictions_20251204" and "U293" in e["reason"] for e in plan["analysis"]["excluded"])
    rs = next(s for s in plan["series"] if s["kind"] == "rtstruct")              # a hand edit is refused too
    rs["sources"] = [f"predictions_20251204/{rs['sources'][0].split('/')[-1]}"]
    _, errors = validate_plan(plan, run.load("inventory.json"))
    assert any("U293" in e for e in errors)
