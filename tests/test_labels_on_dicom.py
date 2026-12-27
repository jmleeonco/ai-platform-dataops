"""Label files kept apart from the provider's DICOM images -> RTSTRUCT on the original series (labels_on_dicom.py)."""
import numpy as np
import pydicom
import pytest
from PIL import Image

from dataops import labels_on_dicom as lod
from dataops.plan import validate_plan
from dataops.prepare import prepare
from dataops.rtstruct import RtstructError
from dataops.runs import Run
from dataops.spec import build_spec_plan
from dataops.synthetic import write_ct_series

sitk = pytest.importorskip("SimpleITK")
UUID = "11111111-2222-4333-8444-555555555555"
SIZE, N, PS, DZ = 32, 6, 0.8, 2.5


def truth():
    """(column, row, slice upwards): nothing about it is symmetric."""
    m = np.zeros((SIZE, SIZE, N), int)
    m[4:12, 20:26, 1:3] = 1
    m[18:22, 5:15, 4] = 2
    return m


def heads(tmp_path, reverse_numbers=False):
    fs = sorted(write_ct_series(tmp_path / "ct", "P1", n=N, size=SIZE))
    ds = [pydicom.dcmread(f) for f in fs]
    if reverse_numbers:
        for d in ds:
            d.InstanceNumber = N + 1 - d.InstanceNumber
    return fs, lod.image_heads(ds, [str(f) for f in fs])


def volume(path, m, shift=(0, 0, 0), flip=""):
    im = sitk.GetImageFromArray(m.transpose(2, 1, 0).astype(np.uint8))
    im.SetSpacing((PS, PS, DZ))
    im.SetOrigin([s * p for s, p in zip(shift, (PS, PS, DZ))])
    if flip:
        im = sitk.Flip(im, [c in flip for c in "xyz"])       # same place, other storage order
    sitk.WriteImage(im, str(path))
    return path


def test_grid_volume_in_any_storage_order_and_half_voxel_corner(tmp_path):
    _, h = heads(tmp_path)
    for i, kw in enumerate(({}, {"flip": "z"}, {"flip": "xy"}, {"shift": (-0.5, -0.5, -0.5)})):
        v, order, a, shift = lod.place([volume(tmp_path / f"{i}.nrrd", truth(), **kw)], h, {"mode": "grid"})
        assert np.array_equal(v[0], truth()) and order == list(range(N))
        assert np.allclose(shift, kw.get("shift", (0, 0, 0)), atol=0.01)
        assert np.allclose(np.diag(a)[:3], (PS, PS, DZ))


def test_grid_refuses_another_place_or_size(tmp_path):
    _, h = heads(tmp_path)
    with pytest.raises(RtstructError, match="위치"):
        lod.place([volume(tmp_path / "a.nrrd", truth(), shift=(0, 0, 1))], h, {"mode": "grid"})
    with pytest.raises(RtstructError, match="크기"):
        lod.place([volume(tmp_path / "b.nrrd", truth()[:, :, :5])], h, {"mode": "grid"})


def test_index_mode_ignores_the_header_and_flips(tmp_path):
    _, h = heads(tmp_path)
    p = volume(tmp_path / "a.nrrd", truth()[:, ::-1, ::-1], shift=(9, 9, 9))
    assert np.array_equal(lod.place([p], h, {"mode": "index", "flip": "yz"})[0][0], truth())


def test_index_flip_z_is_along_the_slice_normal_not_towards_the_head(tmp_path):
    """Images stored upside down (Pancreas-CT, rows running to the front): their normal points to the feet, so a label
    whose first slice is the highest one needs no flip."""
    _, h = heads(tmp_path)
    for x in h:
        x["iop"] = [1, 0, 0, 0, -1, 0]
    p = volume(tmp_path / "a.nrrd", truth())
    v, order, _, _ = lod.place([p], h, {"mode": "index"})
    assert order == list(range(N))[::-1] and np.array_equal(v[0], truth())
    assert h[order[0]]["ipp"][2] == max(x["ipp"][2] for x in h)


@pytest.mark.parametrize("match", ["stem", "number"])
def test_slice_pictures(tmp_path, match):
    fs, h = heads(tmp_path, reverse_numbers=match == "number")
    for k in range(N):                                   # picture per slice; numbers run downwards in the second case
        name = fs[k].stem if match == "stem" else f"gt_{h[k]['number']:03d}"
        Image.fromarray((truth()[:, :, k].T * 63).astype(np.uint8)).save(tmp_path / f"{name}.png")
    ps = list(tmp_path.glob("*.png"))
    v = lod.place(ps, h, {"mode": "slices", "match": match})[0][0]
    assert np.array_equal(v, truth() * 63)
    with pytest.raises(RtstructError):
        lod.place(ps[1:], h, {"mode": "slices", "match": match})


def test_two_images_per_position_only_the_ones_with_a_picture(tmp_path):
    fs, h = heads(tmp_path)
    twice = [x for a in h for x in ({**a, "stem": a["stem"] + "_out"}, a)]          # out of phase comes first
    for k in range(N):
        Image.fromarray(truth()[:, :, k].T.astype(np.uint8)).save(tmp_path / f"{fs[k].stem}.png")
    ps = list(tmp_path.glob("*.png"))
    v, order, _, _ = lod.place(ps, twice, {"mode": "slices", "match": "stem", "subset": True})
    assert np.array_equal(v[0], truth()) and [twice[i]["stem"] for i in order] == [f.stem for f in fs]
    with pytest.raises(RtstructError):
        lod.place(ps, twice, {"mode": "slices", "match": "stem"})


def test_end_to_end_on_the_original_series(tmp_path):
    root = tmp_path / "in"
    fs = sorted(write_ct_series(root / "img" / "P1", "P1", n=N, size=SIZE))
    (root / "lab").mkdir()
    volume(root / "lab" / "P1.nrrd", truth())
    p = {"sources": [{"path": "img", "role": "image", "split": "none", "pattern": "", "note": ""}],
         "subject_pattern": {"regex": "(.+)"}, "modality_rules": [], "label_pairing": "subject",
         "label_kind": "label_map", "label_names": [], "pilot_subjects": [], "findings": [], "excluded": [],
         "summary_ko": "t", "dataset": {"name": "T-Set", "dataset_name": "T-Set", "title": "t", "source": "s",
                                        "commercial_use": "Y"}}
    run = Run.create(tmp_path / "runs", UUID, str(root))
    plan, inv = build_spec_plan(root, p, run.id, UUID, {"model": "none"}, log=lambda m: None)
    lod.add_series(plan, inv, root, plan["series"][0], ["lab/P1.nrrd"], {"mode": "grid"}, {1: "PZ", 2: "CG"})
    plan, err = validate_plan(plan, inv)
    assert not err
    run.save("inventory.json", inv)
    run.store_plan(plan, err, "t")
    m = prepare(run, "pilot")
    rt = next(pydicom.dcmread(run.dir / i["path"]) for i in m["instances"] if i["path"].endswith("RS0001.dcm"))
    ct = {str(pydicom.dcmread(f).SOPInstanceUID): pydicom.dcmread(f) for f in fs}
    assert [r.ROIName for r in rt.StructureSetROISequence] == ["PZ", "CG"]
    assert rt.FrameOfReferenceUID if "FrameOfReferenceUID" in rt else True
    assert str(rt.StudyInstanceUID) == str(next(iter(ct.values())).StudyInstanceUID)
    c = rt.ROIContourSequence[1].ContourSequence
    assert len(c) == 1
    xyz = np.array(c[0].ContourData, float).reshape(-1, 3)
    assert np.allclose(xyz[:, 2], 4 * DZ)
    assert np.allclose(xyz.min(0)[:2], (17.5 * PS, 4.5 * PS)) and np.allclose(xyz.max(0)[:2], (21.5 * PS, 14.5 * PS))
    assert float(ct[c[0].ContourImageSequence[0].ReferencedSOPInstanceUID].ImagePositionPatient[2]) == 4 * DZ
    rep = next(s["conversion_report"] for s in m["series"] if s["kind"] == "rtstruct")
    assert min(r["dice_roundtrip"] for r in rep["rois"]) == 1.0 and rep["converter"] == lod.VERSION
