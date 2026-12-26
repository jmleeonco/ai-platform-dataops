"""DICOM SEG -> DICOM RTSTRUCT on the original DICOM image series (owner 2026-12-23: SEG may not show in OncoStudio).

Contours are traced on the SEG's own frames (no resampling) and written in patient millimetres; each is attached to the
image slice nearest to its frame, at most half a frame spacing away along the slice normal. A SEG with frames between
the image slices therefore loses those frames: they are counted in the report, never merged. A FRACTIONAL SEG is
converted only when it holds one non-zero value: coded masks (the ISPY2 / ACRIN-6698 "VOLSER Analysis Mask", where 0
is the tumour and other values are bit flags) have no single meaning for "not zero" and stay as SEG.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pydicom

from . import nfs
from .rtstruct import RtstructError, _contours, _rasterize, write_rtstruct

SEG_VERSION = "dataops seg-rtstruct 1"
SEG_SOP_CLASS = "1.2.840.10008.5.1.4.1.1.66.4"
PARALLEL_TOL = 1e-3
EXACT_MM = 0.01


def _seq(frame, shared, name):
    for src in (frame, shared):
        if src is not None and src.get(name):
            return src.get(name)[0]
    return None


def _normal(iop) -> np.ndarray:
    v = np.asarray([float(x) for x in iop])
    return np.cross(v[:3], v[3:])


def frames(ds) -> list[dict]:
    """Per frame: segment number, position, orientation, pixel spacing. Raises RtstructError when one is missing."""
    shared = ds.SharedFunctionalGroupsSequence[0] if ds.get("SharedFunctionalGroupsSequence") else None
    out = []
    for i, f in enumerate(ds.get("PerFrameFunctionalGroupsSequence") or []):
        seg, pos = _seq(f, shared, "SegmentIdentificationSequence"), _seq(f, shared, "PlanePositionSequence")
        ori, mea = _seq(f, shared, "PlaneOrientationSequence"), _seq(f, shared, "PixelMeasuresSequence")
        if None in (seg, pos, ori, mea):
            raise RtstructError(f"SEG 프레임 {i + 1}: 위치·방향·간격·세그먼트 번호 중 빠진 것이 있습니다")
        out.append({"segment": int(seg.ReferencedSegmentNumber),
                    "ipp": [float(x) for x in pos.ImagePositionPatient],
                    "iop": [float(x) for x in ori.ImageOrientationPatient],
                    "ps": [float(x) for x in mea.PixelSpacing]})
    if not out:
        raise RtstructError("SEG에 프레임이 없습니다")
    return out


def segment_names(ds) -> dict[int, str]:
    """{segment number: ROI name}: SegmentLabel; repeated labels take SegmentDescription when it tells them apart,
    else a running number."""
    items = [(int(s.SegmentNumber), str(s.get("SegmentLabel") or "").strip() or f"segment_{int(s.SegmentNumber)}",
              str(s.get("SegmentDescription") or "").strip()) for s in ds.SegmentSequence]
    out, used = {}, set()
    for num, label, desc in items:
        same = [d for _, la, d in items if la == label]
        name = desc[:64] if len(same) > 1 and all(same) and len({d[:64] for d in same}) == len(same) else label[:64]
        base, k = name, 2
        while name in used:
            name, k = f"{base[:60]}_{k}", k + 1
        used.add(name)
        out[num] = name
    return out


def seg_info(path: Path) -> dict:
    """What the plan needs from one SEG file: names, referenced series, frame geometry, and why it cannot be converted."""
    ds = nfs.call(pydicom.dcmread, path, stop_before_pixels=True)
    info = {"names": segment_names(ds), "for": str(ds.get("FrameOfReferenceUID") or ""), "problem": None,
            "refs": [str(r.SeriesInstanceUID) for r in ds.get("ReferencedSeriesSequence") or []], "frames": []}
    try:
        info["frames"] = frames(ds)
        if str(ds.get("SegmentationType")) != "BINARY":
            _binary(nfs.call(pydicom.dcmread, path))
    except RtstructError as e:
        info["problem"] = str(e)
    return info


def _binary(ds) -> np.ndarray:
    px = ds.pixel_array
    px = px[None] if px.ndim == 2 else px
    if str(ds.get("SegmentationType")) != "BINARY":
        values = [int(v) for v in np.unique(px) if v]
        if len(values) > 1:
            raise RtstructError(f"0/1 마스크가 아닌 SEG (값 {len(values)}종: {values[:6]}…) — 코드 값의 뜻을 몰라 윤곽선으로 "
                                "만들 수 없음")
    return px != 0


def _slices(headers: list[dict]) -> tuple[np.ndarray, list[int], np.ndarray]:
    """(normal, header index per slice in order, positions): one image per position, the lowest instance number."""
    n = _normal(headers[0]["iop"])
    if any(np.linalg.norm(_normal(h["iop"]) - n) > PARALLEL_TOL for h in headers):
        raise RtstructError("영상 시리즈의 단면 방향이 여러 가지입니다")
    best = {}
    for i, h in enumerate(headers):
        p = round(float(np.dot(n, h["ipp"])), 2)
        if p not in best or (h["number"] or 0) < (headers[best[p]]["number"] or 0):
            best[p] = i
    order = sorted(best)
    return n, [best[p] for p in order], np.asarray([float(np.dot(n, headers[best[p]]["ipp"])) for p in order])


def match(seg_frames: list[dict], headers: list[dict]) -> dict:
    """{image header index: [(frame index, offset mm)]}, at most one frame per segment and slice."""
    n, idx, pos = _slices(headers)
    if any(abs(abs(float(np.dot(n, _normal(f["iop"])))) - 1) > PARALLEL_TOL for f in seg_frames):
        raise RtstructError("SEG와 영상의 단면 방향이 다릅니다")
    at = np.asarray([float(np.dot(n, f["ipp"])) for f in seg_frames])
    uniq = np.unique(np.round(at, 2))
    # the frame spacing; frames of one plane only: they must lie on a slice
    gaps = np.diff(uniq)
    tol = max(EXACT_MM, float(gaps.min()) / 2 + 1e-3) if len(gaps) else EXACT_MM
    if len(pos) > 1:
        tol = max(EXACT_MM, min(tol, float(np.diff(pos).min()) / 2 + 1e-3))
    out: dict[int, list] = {}
    for num in sorted({f["segment"] for f in seg_frames}):
        mine = [i for i, f in enumerate(seg_frames) if f["segment"] == num]
        for k, p in zip(idx, pos):
            i = min(mine, key=lambda j: abs(at[j] - p))
            if abs(at[i] - p) <= tol:
                out.setdefault(k, []).append((i, float(p - at[i])))
    return out


def pick_image(info: dict, study_uid: str, images: list[dict], header_of) -> tuple[dict | None, str]:
    """(plan series, "") the SEG is drawn on: the series it references, else the CT/MR series of its study and frame of
    reference whose slices meet most of its frames (ties: the lowest series number, then the UID)."""
    images = [s for s in images if s["study_uid"] == study_uid]
    for ref in info["refs"]:
        for s in images:
            if s["series_uid"] == ref:
                return s, ""
    if info["refs"]:
        return None, "SEG가 가리키는 영상 시리즈가 폴더 구성에 없음"
    best, score = None, 0
    for s in sorted(images, key=lambda s: (int(s.get("series_number") or 0), s["series_uid"])):
        if s["metadata"].get("FrameOfReferenceUID") != info["for"]:
            continue
        try:
            hit = len({i for v in match(info["frames"], header_of(s)).values() for i, _ in v})
        except RtstructError:
            continue
        if hit > score:
            best, score = s, hit
    return best, "" if best else "같은 검사에 SEG와 위치가 맞는 CT/MR 시리즈가 없음"


def build_from_seg(seg_paths: list[Path], headers: list[dict], image: dict, series_uid: str, sop_uid: str,
                   series_number: int, description: str, out_path: Path, rename: dict | None = None) -> dict:
    """headers: per image instance {sop_uid (outgoing), number, ipp, iop}. image: the context of rtstruct.write_rtstruct.
    rename: {name in the SEG: ROI name}, for a provider label that is wrong or not unique."""
    rois, report, dropped, far, number = [], [], 0, 0.0, 0
    used_names: set[str] = set()
    for path in seg_paths:
        ds = nfs.call(pydicom.dcmread, path)
        fr, px = frames(ds), _binary(ds)
        names = {k: (rename or {}).get(v, v) for k, v in segment_names(ds).items()}
        if len(fr) != len(px):
            raise RtstructError(f"SEG 프레임 수 불일치 (머리말 {len(fr)}, 화소 {len(px)})")
        n, _, _ = _slices(headers)
        placed = match(fr, headers)
        by_segment: dict[int, list] = {}
        for k, hits in placed.items():
            for i, off in hits:
                by_segment.setdefault(fr[i]["segment"], []).append((k, i, off))
        filled = {i for i in range(len(px)) if px[i].any()}
        dropped += len(filled - {i for hits in placed.values() for i, _ in hits})
        for num, name in names.items():
            contours, inter, a, b = [], 0, 0, 0
            for k, i, off in sorted(by_segment.get(num, [])):
                if i not in filled:
                    continue
                m, f = px[i], fr[i]
                cs = _contours(m)
                r = _rasterize(cs, m.shape)
                inter, a, b = inter + int((m & r).sum()), a + int(m.sum()), b + int(r.sum())
                row, col = np.asarray(f["iop"][:3]), np.asarray(f["iop"][3:])
                for c in cs:                  # (row, column) of the frame -> patient mm, moved onto the slice plane
                    contours.append((k, np.asarray(f["ipp"]) + np.outer(c[:, 0] * f["ps"][0], col)
                                     + np.outer(c[:, 1] * f["ps"][1], row) + n * off))
                far = max(far, abs(off))
            if not contours:
                continue
            number += 1
            base, j = name, 2
            while name in used_names:
                name, j = f"{base[:60]}_{j}", j + 1
            used_names.add(name)
            rois.append((number, name, number, contours))
            report.append({"number": number, "value": num, "name": name, "voxels": a, "contours": len(contours),
                           "dice_roundtrip": round(2.0 * inter / (a + b), 4) if a + b else 0.0, "named": True})
    if not rois:
        raise RtstructError("SEG가 비어 있거나 영상 단면과 겹치지 않습니다")
    return {**write_rtstruct(rois, report, [], image, series_uid, sop_uid, series_number, description, out_path),
            "converter": SEG_VERSION, "frames_between_slices": dropped, "max_offset_mm": round(far, 3)}
