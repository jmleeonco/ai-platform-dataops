"""Every DICOM SEG of a planned run against the slices of the image it is drawn on, before the long conversion.
`python segcheck.py RUN` prints the cases where a filled label frame meets no slice (or lies off it), with the slice gaps of the image."""
import json, sys
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
ROOT = next(p for p in Path(__file__).resolve().parents if (p / "dataops").is_dir()); sys.path.insert(0, str(ROOT))
import numpy as np, pydicom
from dataops import segmentation as sg
T = ["ImagePositionPatient", "ImageOrientationPatient", "InstanceNumber", "SOPInstanceUID"]
def one(a):
    root, key, seg, imgs = a
    try:
        ds = pydicom.dcmread(root + "/" + seg); fr, px = sg.frames(ds), sg._binary(ds); H = []
        for f in imgs: h = pydicom.dcmread(root + "/" + f, stop_before_pixels=True, specific_tags=T); H.append(dict(sop_uid=str(h.SOPInstanceUID), number=int(h.InstanceNumber or 0), ipp=[float(x) for x in h.ImagePositionPatient], iop=[float(x) for x in h.ImageOrientationPatient]))
        n, idx, pos = sg._slices(H); filled = {i for i in range(len(px)) if px[i].any()}; at = {i: float(np.dot(n, fr[i]["ipp"])) for i in filled}
        off = [float(np.abs(pos - v).min()) for v in at.values()]; M = sg.match(fr, H); hit = {i for v in M.values() for i, _ in v}; g = np.diff(pos)
        return key, seg, len(filled), len(filled - hit), round(max(off), 3) if off else None, (len(pos), round(float(g.min()), 2), round(float(np.median(g)), 2), round(float(g.max()), 2)) if len(g) else None, ""
    except Exception as e: return key, seg, 0, 0, None, None, f"{type(e).__name__}: {e}"[:200]
def main(rid):
    D = ROOT / "runtime/runs" / rid; p = json.loads((D / "plan.json").read_text()); root = str(json.loads((D / "run.json").read_text())["input_root"]); S = {s["series_key"]: s for s in p["series"]}; U = {s["series_uid"]: s for s in p["series"]}; todo = []
    for s in p["series"]:
        c = s.get("conversion") or {}
        if s["modality"] == "RTSTRUCT" and c.get("seg") and not s.get("excluded"):
            im = S.get(s.get("reference"))
            todo += [(root, s["subject_key"], f, im["sources"] if im else []) for f in s["sources"]]
    with ProcessPoolExecutor(6) as e: R = list(e.map(one, todo, chunksize=2))
    bad = [r for r in R if r[-1] or not r[2] or r[3] or (r[4] or 0) > 0.05]; print("SEG files", len(R), "cases", len({r[0] for r in R}), "to look at", len(bad)); [print(" ", r) for r in bad]
if __name__ == "__main__": main(sys.argv[1])
