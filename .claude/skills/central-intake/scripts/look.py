"""Contact sheet of a frozen run, drawn from the very files that go to Central: image slice + RTSTRUCT contours.
`python look.py RUN [n] [seed]` -> runtime/central/look/<RUN>_<k>.png (8 per sheet). The agent opens every sheet itself, then writes
its verdict with `python look.py RUN --ok "what was seen"`; publish_set.py sends nothing without that note."""
import json, random, sys, time
from pathlib import Path
import numpy as np, pydicom
from PIL import Image, ImageDraw
ROOT = next(p for p in Path(__file__).resolve().parents if (p / "dataops").is_dir()); RUNS = ROOT / "runtime/runs"; OUT = ROOT / "runtime/central/look"
COL = [(255, 60, 60), (60, 220, 60), (80, 150, 255), (255, 220, 0), (255, 0, 255), (0, 230, 230), (255, 140, 0), (180, 120, 255), (0, 140, 90), (255, 170, 190), (170, 110, 40), (150, 190, 0), (130, 0, 160), (170, 220, 255), (240, 240, 240), (140, 140, 60)]

def tiles(D, m, rs, files, k=2):
    """The slice with most ROIs, then the slice with most of the ROIs not seen yet."""
    seen = set(); out = []
    for _ in range(k):
        t = tile(D, m, rs, files, skip=seen)
        if not t: break
        out.append(t[0]); seen |= t[1]
    return out

def tile(D, m, rs, files, W=460, skip=()):
    ds = pydicom.dcmread(D / files[rs["series_uid"]][0]); fr = ds.ReferencedFrameOfReferenceSequence[0].RTReferencedStudySequence[0].RTReferencedSeriesSequence[0]
    ref = str(fr.SeriesInstanceUID); names = {int(r.ROINumber): str(r.ROIName) for r in ds.StructureSetROISequence}
    hd = sorted((pydicom.dcmread(D / f, stop_before_pixels=True, specific_tags=["ImagePositionPatient", "ImageOrientationPatient", "PixelSpacing", "SOPInstanceUID"]) , f) for f in files[ref]) if False else [(pydicom.dcmread(D / f, stop_before_pixels=True), f) for f in files[ref]]
    by = {str(h.SOPInstanceUID): (h, f) for h, f in hd}; area = {}; cs = {}
    for r in ds.ROIContourSequence:
        for c in r.get("ContourSequence", []):
            u = str(c.ContourImageSequence[0].ReferencedSOPInstanceUID) if "ContourImageSequence" in c else None
            P = np.array(c.ContourData, float).reshape(-1, 3)
            if u not in by: u = min(by, key=lambda k: abs(np.dot(np.cross(*np.array(by[k][0].ImageOrientationPatient, float).reshape(2, 3)), P[0] - np.array(by[k][0].ImagePositionPatient, float))))
            h = by[u][0]; o = np.array(h.ImageOrientationPatient, float).reshape(2, 3); d = P - np.array(h.ImagePositionPatient, float); sp = [float(x) for x in h.PixelSpacing]
            xy = np.c_[d @ o[0] / sp[1], d @ o[1] / sp[0]]; x, y = xy.T; a = abs(np.dot(x, np.roll(y, 1)) - np.dot(y, np.roll(x, 1))) / 2
            area.setdefault(u, {}); area[u][int(r.ReferencedROINumber)] = area[u].get(int(r.ReferencedROINumber), 0) + a; cs.setdefault(u, []).append((int(r.ReferencedROINumber), xy))
    best = max(area, key=lambda u: (len(set(area[u]) - set(skip)), sum(v for k, v in area[u].items() if k not in skip)), default=None)
    if best is None or not set(area[best]) - set(skip): return None
    f = pydicom.dcmread(D / by[best][1]); px = f.pixel_array * float(f.get("RescaleSlope", 1)) + float(f.get("RescaleIntercept", 0))
    lo, hi = (-160, 240) if f.Modality == "CT" else np.percentile(px, [1, 99.5]); im = Image.fromarray(np.uint8(np.clip((px - lo) / max(hi - lo, 1e-6), 0, 1) * 255)).convert("RGB")
    sy, sx = [float(x) for x in f.PixelSpacing]; k = W / max(im.width * sx, im.height * sy); im = im.resize((max(1, round(im.width * sx * k)), max(1, round(im.height * sy * k)))); g = ImageDraw.Draw(im); ids = sorted(names)
    for n, xy in cs[best]: g.line([((x + .5) * sx * k, (y + .5) * sy * k) for x, y in [*xy, xy[0]]], fill=COL[ids.index(n) % 16], width=2)
    T = Image.new("RGB", (W, W + 46)); T.paste(im, (0, 46)); g = ImageDraw.Draw(T); o = np.array(f.ImageOrientationPatient, float); ax = lambda v: ("RL"[int(v[0] > 0)] if abs(v[0]) > .7 else "AP"[int(v[1] > 0)] if abs(v[1]) > .7 else "FH"[int(v[2] > 0)])
    g.text((4, 2), f"{rs['subject_key']} {f.Modality} {len(files[ref])}sl right={ax(o[:3])} down={ax(o[3:])}", fill="white")
    x = 4
    pal = ids; ids = [n for n in pal if n in area[best]] + [n for n in pal if n not in area[best]]
    for n in ids[:12]: s = f"{names[n]}{'' if n in area[best] else '(-)'}"; g.text((x, 18 + 9 * (ids.index(n) // 4)), s[:18], fill=COL[pal.index(n) % 16]); x = 4 if ids.index(n) % 4 == 3 else x + 112
    return T, set(area[best])

def main(rid, n=16, seed=1):
    D = RUNS / rid; m = json.loads((D / "manifest.json").read_text()); files = {}
    for i in m["instances"]: files.setdefault(i["series_uid"], []).append(i["path"])
    p = {s["series_uid"]: s for s in json.loads((D / "plan.json").read_text())["series"]}; rt = [s for s in m["series"] if p[s["series_uid"]]["modality"] == "RTSTRUCT"]
    size = sorted(rt, key=lambda s: sum((D / f).stat().st_size for f in files[s["series_uid"]])); pick = [size[0], size[-1]] + random.Random(seed).sample(rt, min(n, len(rt))); pick = list({s["series_uid"]: s for s in pick}.values())[:n]
    OUT.mkdir(exist_ok=True); T = [t for s in pick for t in tiles(D, m, s, files)]
    for k in range(0, len(T), 8):
        S = Image.new("RGB", (4 * 460, 2 * 506))
        for j, t in enumerate(T[k:k + 8]): S.paste(t, (j % 4 * 460, j // 4 * 506))
        S.save(OUT / f"{rid}_{k // 8}.png"); print(OUT / f"{rid}_{k // 8}.png")
def reviewed(rid): f = OUT / f"{rid}.json"; return json.loads(f.read_text()) if f.exists() else None
if __name__ == "__main__":
    if "--ok" in sys.argv: OUT.mkdir(exist_ok=True); (OUT / f"{sys.argv[1]}.json").write_text(json.dumps({"at": time.strftime("%F %T"), "seen": sys.argv[sys.argv.index("--ok") + 1]}, ensure_ascii=False)); print("noted")
    else: main(sys.argv[1], *map(int, sys.argv[2:]))
