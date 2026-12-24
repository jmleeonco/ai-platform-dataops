"""Draw the SEG frames of doubtful cases on their image: `python segdraw.py RUN OUT.png CASE...`. Per case 3 levels, two ways:
by position (nearest slice) and by order (frame k of a segment on slice k, from the lowest). The agent looks and decides."""
import json, sys
from pathlib import Path
ROOT = next(p for p in Path(__file__).resolve().parents if (p / "dataops").is_dir()); sys.path.insert(0, str(ROOT))
import numpy as np, pydicom
from PIL import Image, ImageDraw
from skimage.measure import find_contours
from dataops import segmentation as sg
C = [(255, 60, 60), (60, 220, 60), (80, 150, 255), (255, 220, 0), (255, 0, 255)]; W = 300
def main(rid, out, *cases):
    D = ROOT / "runtime/runs" / rid; p = json.loads((D / "plan.json").read_text()); root = Path(json.loads((D / "run.json").read_text())["input_root"]); S = {s["series_key"]: s for s in p["series"]}; I = Image.new("RGB", (6 * W, len(cases) * (W + 14)))
    for r, c in enumerate(cases):
        s = next(x for x in p["series"] if x["subject_key"] == c and x["modality"] == "RTSTRUCT" and not x.get("excluded")); ds = pydicom.dcmread(root / s["sources"][0]); fr, px = sg.frames(ds), sg._binary(ds); H = []
        for f in S[s["reference"]]["sources"]: h = pydicom.dcmread(root / f, stop_before_pixels=True); H.append((h, f))
        n = np.cross(*np.array(H[0][0].ImageOrientationPatient, float).reshape(2, 3)); H.sort(key=lambda h: float(n @ np.array(h[0].ImagePositionPatient, float))); pos = np.array([float(n @ np.array(h[0].ImagePositionPatient, float)) for h in H]); zs = np.array([float(n @ np.array(f["ipp"])) for f in fr]); U = np.unique(np.round(zs, 2))
        fz = np.unique(np.round([zs[i] for i in range(len(px)) if px[i].any()], 2)); print(c, "label z", U[0], U[-1], len(U), "filled", fz[0], fz[-1], "image z", pos[0], pos[-1], len(pos), "SEG", ds.Rows, ds.Columns, fr[0]["ipp"], fr[0]["iop"], fr[0]["ps"], "image", H[0][0].Rows, H[0][0].ImagePositionPatient, H[0][0].ImageOrientationPatient, H[0][0].PixelSpacing)
        for j, q in enumerate((.25, .5, .75)):
            z = fz[int(q * (len(fz) - 1))]; near = int(np.abs(pos - z).argmin()); order = min(int(np.abs(U - z).argmin()), len(H) - 1)
            for w, k in enumerate((near, order)):
                h = pydicom.dcmread(root / H[k][1]); a = h.pixel_array * float(h.get("RescaleSlope", 1)) + float(h.get("RescaleIntercept", 0)); lo, hi = (-160, 240) if h.Modality == "CT" else np.percentile(a, [1, 99.5])
                im = Image.fromarray(np.uint8(np.clip((a - lo) / max(hi - lo, 1e-6), 0, 1) * 255)).resize((W, W)).convert("RGB"); g = ImageDraw.Draw(im); o = np.array(h.ImagePositionPatient, float); e = np.array(h.ImageOrientationPatient, float).reshape(2, 3); sp = [float(x) for x in h.PixelSpacing]
                for i in range(len(px)):
                    if abs(zs[i] - z) < .02 and px[i].any():
                        f = fr[i]; io = np.array(f["iop"], float)
                        for t in find_contours(np.pad(px[i], 1).astype(float), .5):
                            P = np.array(f["ipp"], float) + np.outer((t[:, 0] - 1) * f["ps"][0], io[3:]) + np.outer((t[:, 1] - 1) * f["ps"][1], io[:3]) - o
                            g.line([(x, y) for x, y in zip((P @ e[0] / sp[1] + .5) * W / h.Columns, (P @ e[1] / sp[0] + .5) * W / h.Rows)], fill=C[f["segment"] % 5], width=1)
                I.paste(im, ((j + 3 * w) * W, r * (W + 14) + 14)); ImageDraw.Draw(I).text(((j + 3 * w) * W + 2, r * (W + 14)), f"{c} {'position' if not w else 'order'} label {z:.1f} image {pos[k]:.1f}", fill="white")
    I.save(out)
if __name__ == "__main__": main(*sys.argv[1:])
