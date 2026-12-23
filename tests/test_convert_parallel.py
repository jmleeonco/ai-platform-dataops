"""Conversion in worker processes and on the ROI's bounding box gives the same files as one by one on the whole slice."""
import nibabel as nib
import numpy as np
import pytest

from dataops import prepare, rtstruct, spec
from dataops.rules import RULES_VERSION
from dataops.runs import Run, RunError


def test_cropped_contours_are_the_same_points():
    rng = np.random.default_rng(0)
    m = np.zeros((96, 80), bool)
    m[31:70, 22:61] = rng.random((39, 39)) > 0.35            # ragged, with holes
    whole = rtstruct._contours(m)
    crop = rtstruct._contours(m[31:70, 22:61], (31, 22))
    assert len(whole) == len(crop) > 5
    assert all(np.array_equal(a, b) for a, b in zip(whole, crop))


def test_rasterize_is_even_odd():
    outer = np.array([[1, 1], [1, 12], [12, 12], [12, 1]], float)
    hole = np.array([[4, 4], [4, 8], [8, 8], [8, 4]], float)
    r = rtstruct._rasterize([outer, hole], (16, 16))
    assert r[2, 2] and not r[6, 6] and not r[14, 14]


def dataset(tmp_path, n=3):
    root = tmp_path / "set"
    (root / "img").mkdir(parents=True), (root / "lab").mkdir()
    rng = np.random.default_rng(1)
    for i in range(n):
        a = rng.integers(-1000, 900, (24, 20, 6)).astype(np.int16)
        lab = np.zeros(a.shape, np.uint8)
        lab[5:15, 4:13, 1:5] = 1 + (rng.random((10, 9, 4)) > 0.5)
        aff = np.diag([-1.5, -1.5, 3, 1.0])
        nib.save(nib.Nifti1Image(a, aff), root / "img" / f"case{i}.nii.gz")
        nib.save(nib.Nifti1Image(lab, aff), root / "lab" / f"case{i}.nii.gz")
    p = {"rules_version": RULES_VERSION, "dataset": {"name": "ParTest", "dataset_name": "ParTest", "source": "Test", "commercial_use": "Y"},
         "sources": [{"path": "img", "role": "image", "split": "none"}, {"path": "lab", "role": "label", "split": "none"}],
         "subject_pattern": {"regex": r"^(case\d+)"}, "modality_rules": [{"regex": ".", "modality": "CT"}],
         "label_pairing": "subject", "label_kind": "label_map", "label_names": [{"value": 1, "name": "a"}]}
    run = Run.create(tmp_path / "runs", "00000000-0000-5000-8000-000000000001", str(root))
    plan, inv = spec.build_spec_plan(root, p, run.id, "00000000-0000-5000-8000-000000000001", log=lambda m: None)
    run.save("inventory.json", inv)
    run.store_plan(plan, [], "test")
    return root, run


def test_parallel_equals_one_by_one(tmp_path, monkeypatch):
    root, run = dataset(tmp_path)
    plan = run.load("plan.json")
    by_key, single, pins = {s["series_key"]: s for s in plan["series"]}, {}, {}
    for s in plan["series"]:
        rows, _ = prepare._convert(root, s, run.dir / "one" / s["series_uid"][-20:], run.dir, plan, by_key, pins)
        single[s["series_uid"]] = [r["sha256"] for r in rows]
    m = prepare.prepare(run, "full")
    got = {}
    for i in m["instances"]:
        got.setdefault(i["series_uid"], []).append(i["sha256"])
    assert got == single and len(got) == 6
    assert run.load("sources.json") == pins                  # every source is pinned as before


def test_parallel_refuses_a_changed_source(tmp_path):
    root, run = dataset(tmp_path)
    run.save("sources.json", {"img/case1.nii.gz": "0" * 64})
    with pytest.raises(RunError, match="바뀌었습니다"):
        prepare.prepare(run, "full")
    assert run.meta["status"] == "PLANNED"
