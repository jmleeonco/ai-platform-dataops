"""Every labelled series of ONE case of a frozen run, when a sheet of look.py leaves a doubt: `python lookcase.py RUN CASE OUT.png [ROI]`.
One row per RTSTRUCT, 4 slices of the ROI (default: the smallest ROI drawn on 2+ slices), left whole, right zoomed on it. The agent looks."""
import json, sys
from pathlib import Path
ROOT = next(p for p in Path(__file__).resolve().parents if (p / "dataops").is_dir()); sys.path.insert(0, str(ROOT))
import numpy as np, pydicom
from PIL import Image, ImageDraw
C = [(255, 60, 60), (60, 220, 60), (80, 150, 255), (255, 220, 0), (255, 0, 255), (0, 255, 255), (255, 140, 0), (160, 255, 160)]; W = 300
def main(rid, case, out, roi=None):
    D = ROOT / "runtime/runs" / rid / "artifacts"; H, RS = {}, []; files = []
    for d in D.iterdir():      # one folder = one series: its first file tells the case
        f = next(d.rglob("*.dcm"), None) if d.is_dir() else None
        if f and str(pydicom.dcmread(f, stop_before_pixels=True, specific_tags=["PatientID"]).PatientID).endswith("_" + case): files += d.rglob("*.dcm")
    for f in files:
        h = pydicom.dcmread(f, stop_before_pixels=True, specific_tags=["PatientID", "Modality", "SOPInstanceUID", "ImagePositionPatient", "ImageOrientationPatient", "SeriesDescription"])
        if not str(h.PatientID).endswith("_" + case): continue
        if h.Modality == "RTSTRUCT": RS.append(pydicom.dcmread(f))
        else: H[str(h.SOPInstanceUID)] = (f, h)
    if not RS: sys.exit("no such case")
    I = Image.new("RGB", (8 * W, len(RS) * (W + 16))); T = ImageDraw.Draw(I); key = lambda u: float(np.cross(*np.array(H[u][1].ImageOrientationPatient, float).reshape(2, 3)) @ np.array(H[u][1].ImagePositionPatient, float))
    for y, r in enumerate(RS):
        nm = {int(x.ROINumber): str(x.ROIName) for x in r.StructureSetROISequence}; by = {}
        for x in r.ROIContourSequence:
            for c in x.get("ContourSequence", []): by.setdefault(str(c.ContourImageSequence[0].ReferencedSOPInstanceUID), []).append((nm[int(x.ReferencedROINumber)], np.array(c.ContourData, float).reshape(-1, 3)))
        N = sorted(set(nm.values())); size = {n: [np.ptp(p, axis=0).max() for v in by.values() for m, p in v if m == n] for n in N}
        t = roi if roi in N else min((n for n in N if len(size[n]) > 1), key=lambda n: max(size[n])); us = sorted((u for u in by if u in H and any(m == t for m, _ in by[u])), key=key); print(y, N, "->", t, len(us), "slices", H[us[0]][1].get("SeriesDescription"))
        for k, q in enumerate((.1, .4, .6, .9)):
            u = us[int(q * (len(us) - 1))]; d = pydicom.dcmread(H[u][0]); a = d.pixel_array * float(d.get("RescaleSlope", 1)) + float(d.get("RescaleIntercept", 0)); lo, hi = (-160, 240) if d.Modality == "CT" else (0, np.percentile(a, 99.5))
            o = np.array(d.ImagePositionPatient, float); e = np.array(d.ImageOrientationPatient, float).reshape(2, 3); s = [float(v) for v in d.PixelSpacing]; L = [(m, np.c_[(p - o) @ e[0] / s[1], (p - o) @ e[1] / s[0]]) for m, p in by[u]]
            P = np.vstack([p for m, p in L if m == t]); c = (P.min(0) + P.max(0)) / 2; z = max(float(np.ptp(P, axis=0).max()) * 1.5, 40 / s[0]); im = Image.fromarray(np.uint8(np.clip((a - lo) / max(hi - lo, 1e-6), 0, 1) * 255))
            for w, (x0, y0, b) in enumerate(((0, 0, max(a.shape)), (c[0] - z, c[1] - z, 2 * z))):
                g = im.transform((W, W), Image.AFFINE, (b / W, 0, x0, 0, b / W, y0), Image.BILINEAR).convert("RGB"); G = ImageDraw.Draw(g)
                for m, p in L: G.line([((v[0] + .5 - x0) * W / b, (v[1] + .5 - y0) * W / b) for v in [*p, p[0]]], fill=C[N.index(m) % 8], width=1)
                I.paste(g, ((2 * k + w) * W, y * (W + 16) + 16))
        x = 2
        for i, n in enumerate(N): T.text((x, y * (W + 16) + 2), n, fill=C[i % 8]); x += 8 * len(n) + 12
        T.text((x, y * (W + 16) + 2), f"{d.Modality} {d.get('SeriesDescription', '')}", fill="white")
    I.save(out)
if __name__ == "__main__": main(*sys.argv[1:])
