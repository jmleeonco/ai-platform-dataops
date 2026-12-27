"""Label files that a provider keeps apart from its DICOM images -> one RTSTRUCT on the original DICOM series.

Three ways to lay a label on a series, chosen per dataset in `conversion["on_dicom"]["mode"]` after looking at it:
  slices  one 2D picture per image slice (CHAOS PNG): "match" = "stem" (same file name as the DICOM file) or
          "number" (pictures in name order = images in InstanceNumber order); "subset" = only the images that have a
          picture of their name count (CHAOS keeps the in- and out-of-phase images in one series);
  grid    a volume whose header says where it lies (NRRD, MHA, NIfTI): its axes must be the image's axes and its
          first voxel must be the image's first voxel, up to one constant shift of half a voxel per axis (some
          tools write the corner of the voxel instead of its centre); then voxel n is voxel n;
  index   a volume whose header is known to be wrong (Pancreas-CT): voxel order only, with "flip" = axes to turn
          over ("x", "y", "z", on image columns, rows, and slices along the slice normal).
Anything that does not fit exactly in size, or lies elsewhere, is refused. Nothing is resampled.
"""
from __future__ import annotations

from pathlib import Path

import nibabel as nib
import numpy as np

from . import nfs
from .rtstruct import RtstructError, build_rtstruct
from .segmentation import _slices

VERSION = "dataops labels-on-dicom 1"
AXIS_TOL = 0.01                # how far a label axis may turn from the image's
HALF = 0.55                    # allowed constant shift, in voxels per axis
MODES = ("slices", "grid", "index")


def image_heads(hdrs: list, sources: list[str]) -> list[dict]:
    """What the placement needs of every image of the series."""
    return [{"number": int(ds.get("InstanceNumber") or 0), "ipp": [float(x) for x in ds.ImagePositionPatient],
             "iop": [float(x) for x in ds.ImageOrientationPatient], "ps": [float(x) for x in ds.PixelSpacing],
             "rows": int(ds.Rows), "cols": int(ds.Columns), "stem": Path(src).stem}
            for ds, src in zip(hdrs, sources)]


def _volume(path: Path):
    """(array by file index, LPS affine)."""
    if path.name.endswith((".nii", ".nii.gz")):
        im = nfs.call(lambda p: nib.load(str(p)), path)
        return np.asarray(im.dataobj), np.diag([-1.0, -1.0, 1.0, 1.0]) @ im.affine
    import SimpleITK as sitk
    im = nfs.call(lambda p: sitk.ReadImage(str(p)), path)
    a = np.eye(4)
    a[:3, :3] = np.array(im.GetDirection()).reshape(3, 3) * np.array(im.GetSpacing())
    a[:3, 3] = im.GetOrigin()
    return sitk.GetArrayFromImage(im).transpose(2, 1, 0), a


def _whole(a: np.ndarray, path: Path) -> np.ndarray:
    if a.ndim != 3 and a.ndim != 2:
        raise RtstructError(f"라벨 차원이 {a.ndim}입니다: {path.name}")
    if not np.all(np.isfinite(a)) or np.any(a < 0) or np.any(a != np.round(a)):
        raise RtstructError(f"라벨 값이 0 이상의 정수가 아닙니다: {path.name}")
    return a.astype(np.int32)


def _slice_files(paths: list[Path], heads: list[dict], order: list[int], how: dict) -> np.ndarray:
    from PIL import Image
    if len(paths) != len(heads) or len(order) != len(heads):
        raise RtstructError(f"라벨 그림 {len(paths)}장, 영상 {len(heads)}장, 서로 다른 위치 {len(order)}곳")
    if how.get("match") == "stem":
        by = {p.stem: p for p in paths}
        if len(by) != len(paths) or set(by) != {h["stem"] for h in heads}:
            raise RtstructError("라벨 그림과 영상의 파일 이름이 서로 맞지 않습니다")
        of = [by[h["stem"]] for h in heads]
    elif how.get("match") == "number":
        num = sorted(range(len(heads)), key=lambda i: heads[i]["number"])
        if len({h["number"] for h in heads}) != len(heads):
            raise RtstructError("InstanceNumber가 겹칩니다")
        of = [None] * len(heads)
        for i, p in zip(num, sorted(paths, key=lambda p: p.name)):
            of[i] = p
    else:
        raise RtstructError(f"알 수 없는 match {how.get('match')!r}")
    out = []
    for i in order:
        a = _whole(np.asarray(nfs.call(lambda p: np.array(Image.open(p)), of[i])), of[i])
        if a.shape != (heads[i]["rows"], heads[i]["cols"]):
            raise RtstructError(f"라벨 그림 크기 {a.shape} 가 영상과 다릅니다: {of[i].name}")
        out.append(a.T)
    return np.stack(out, -1)


def place(paths: list[Path], heads: list[dict], how: dict):
    """(volumes, order, affine of the image grid, shift in voxels). A volume is indexed (column, row, slice along the
    normal); order gives the header of every slice."""
    if how.get("subset"):
        keep = {p.stem for p in paths}
        pick = [i for i, x in enumerate(heads) if x["stem"] in keep]
        vols, order, a, shift = place(paths, [heads[i] for i in pick], {k: v for k, v in how.items() if k != "subset"})
        return vols, [pick[i] for i in order], a, shift
    n, order, pos = _slices(heads)
    h = heads[order[0]]
    if len({(x["rows"], x["cols"], *np.round(x["ps"], 4)) for x in heads}) != 1:
        raise RtstructError("영상 시리즈의 크기나 화소 간격이 여러 가지입니다")
    dz = np.diff(pos)
    if len(pos) < 2 or np.ptp(dz) > 0.1 * float(dz.min()):
        raise RtstructError("영상 단면 간격이 고르지 않습니다")
    a = np.eye(4)
    a[:3, 0], a[:3, 1] = np.array(h["iop"][:3]) * h["ps"][1], np.array(h["iop"][3:]) * h["ps"][0]
    a[:3, 2] = (np.array(heads[order[-1]]["ipp"]) - np.array(h["ipp"])) / (len(order) - 1)
    a[:3, 3] = h["ipp"]
    shape, mode, shift = (h["cols"], h["rows"], len(order)), how.get("mode"), [0.0, 0.0, 0.0]
    if mode == "slices":
        return [_slice_files(paths, heads, order, how)], order, a, shift
    if mode not in MODES:
        raise RtstructError(f"알 수 없는 mode {mode!r}")
    vols = []
    for p in paths:
        data, b = _volume(p)
        data = _whole(data, p)
        if data.shape != shape:
            raise RtstructError(f"라벨 크기 {data.shape} 가 영상 {shape} 과 다릅니다: {p.name}")
        if mode == "index":
            data = np.flip(data, ["xyz".index(c) for c in how.get("flip", "")])
        else:
            for ax in range(3):
                u, v = a[:3, ax], b[:3, ax]
                cos = float(u @ v / (np.linalg.norm(u) * np.linalg.norm(v)))
                if abs(abs(cos) - 1) > AXIS_TOL or abs(np.linalg.norm(v) / np.linalg.norm(u) - 1) > AXIS_TOL:
                    raise RtstructError(f"라벨과 영상의 축이나 간격이 다릅니다: {p.name}")
                if cos < 0:                    # the same axis written from its other end
                    b = b.copy()
                    b[:3, 3] += b[:3, ax] * (shape[ax] - 1)
                    b[:3, ax] *= -1
                    data = np.flip(data, ax)
            corners = np.array([[i, j, k, 1.0] for i in (0, shape[0] - 1) for j in (0, shape[1] - 1)
                                for k in (0, shape[2] - 1)]).T
            off = (np.linalg.inv(a) @ (b @ corners) - corners)[:3]
            if np.ptp(off, axis=1).max() > 0.25 or np.abs(off).max() > HALF:
                raise RtstructError(f"라벨과 영상의 위치가 다릅니다 (화소 단위 {np.round(off.mean(1), 2).tolist()}): {p.name}")
            shift = [round(float(x), 3) for x in off.mean(1)]
        vols.append(data)
    return vols, order, a, shift


def build(paths: list[Path], how: dict, heads: list[dict], sop_uids: list[str], label_names: dict[int, str],
          image: dict, series_uid: str, sop_uid: str, number: int, description: str, out: Path) -> dict:
    """heads and sop_uids: per image of the series, in the same order. One file = a label map (one ROI per value);
    how["masks"] = one ROI per file."""
    vols, order, affine, shift = place(paths, heads, how)
    ctx = {**image, "affine": affine, "shape": vols[0].shape, "sop_uids": [sop_uids[i] for i in order],
           "origins": [heads[i]["ipp"] for i in order]}
    label = [v != 0 for v in vols] if how.get("masks") else vols[0]
    return {**build_rtstruct(label, "", ctx, label_names, series_uid, sop_uid, number, description, out),
            "converter": VERSION, "on_dicom": how, "label_shift_voxels": shift}


def add_series(plan: dict, inv: dict, root: Path, image: dict, sources: list[str], how: dict,
               label_names: dict[int, str], description: str | None = None) -> dict:
    """Append the RTSTRUCT series of `sources` (paths under the root) on `image`, a DICOM series of the plan that is
    not validated yet. The files join the inventory as labels when no image or label source walked them."""
    if how.get("mode") not in MODES:
        raise ValueError(f"mode {how.get('mode')!r}")
    known = {f["rel"] for f in inv["files"]}
    for r in sources:
        if r not in known:
            inv["files"].append({"rel": r, "size": nfs.stat(root / r).st_size, "kind": "label", "source": "labels"})
    s = {"series_key": f"rtstruct:label:{sources[0]}", "kind": "rtstruct", "excluded": False,
         "reference": image["series_key"], "subject_key": image["subject_key"], "patient_id": None, "study_uid": None,
         "series_uid": None, "modality": "RTSTRUCT", "modality_basis": "label files → RTSTRUCT", "needs_review": False,
         "description": description, "series_number": None, "instance_count": 1, "sop_class_uids": [],
         "sources": list(sources), "duplicates": [], "conflicts": [], "metadata": {"label_of": image["sources"][0]},
         "conversion": {"converter": VERSION, "seg": True, "on_dicom": how, "identity": f"label:{sources[0]}",
                        "label_names": {str(k): v for k, v in label_names.items()}, "source_sha256": None,
                        "deterministic": True}}
    plan["series"].append(s)
    return s
