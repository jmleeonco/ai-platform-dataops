"""Independent check of one dataset after publication: Central (C-FIND every series, C-GET a sample of RTSTRUCTs) against
the DB and the ORIGINAL label files. Uses none of the conversion code. Read-only."""
import sys, json, re, random
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
import numpy as np, nibabel as nib
from dataops import db as dbmod
from dataops.config import load_settings
from dataops import central_find as cf
from dataops.runs import Run
st = load_settings()
def area_centroid(xy):
    x, y = xy[:, 0], xy[:, 1]; x1, y1 = np.roll(x, -1), np.roll(y, -1); c = x * y1 - x1 * y; a = c.sum() / 2
    if abs(a) < 1e-9: return 0.0, xy.mean(0)
    return a, np.array([((x + x1) * c).sum(), ((y + y1) * c).sum()]) / (6 * a)
def inside_poly(P, q):
    x, y = P[:, 0], P[:, 1]; x1, y1 = np.roll(x, -1), np.roll(y, -1); h = (y > q[1]) != (y1 > q[1])
    return bool(np.count_nonzero(h & (q[0] < (x1 - x) * (q[1] - y) / np.where(h, y1 - y, 1) + x)) % 2)
def solid(cs, A, nested=False):
    """Volume and centre (LPS) enclosed by planar contours, any orientation; holes by their direction, or (nested) by
    lying inside another contour, which is slow for a slice with hundreds of contours."""
    p = max(cs, key=len); n = np.cross(p, np.roll(p, -1, 0)).sum(0); n /= np.linalg.norm(n); k = int(np.argmax(np.abs(A[:3, :3].T @ n) / np.linalg.norm(A[:3, :3], axis=0)))
    n = np.cross(A[:3, (k + 1) % 3], A[:3, (k + 2) % 3]); n /= np.linalg.norm(n); dz = abs(A[:3, k] @ n); u = A[:3, (k + 1) % 3] / np.linalg.norm(A[:3, (k + 1) % 3]); w = np.cross(n, u); per = {}; tot = 0; mom = np.zeros(3)
    for q in cs: per.setdefault(int(round(float(q[0] @ n) / dz * 4)), []).append(q)
    for z in per.values():
        f = [np.c_[q @ u, q @ w] for q in z]; ps = [area_centroid(x) for x in f]
        for j, (ar, ce) in enumerate(ps):
            g = ar * dz
            if nested: g = abs(ar) * dz * (-1) ** sum(inside_poly(f[i], f[j][0]) for i in range(len(f)) if i != j and abs(ps[i][0]) > abs(ar))
            tot += g; mom += g * (ce[0] * u + ce[1] * w + (z[j][0] @ n) * n)
    return abs(tot), mom / (tot or 1e-9)
def redraw(cs, mask, A):
    """Dice of the ORIGINAL mask and the contours drawn back onto its grid. For a ROI of tiny islands the polygon area is too
    small (corners are cut) although every voxel is right; this decides."""
    from skimage.draw import polygon2mask
    inv = np.linalg.inv(A[:3, :3]).T; Q = [(c - A[:3, 3]) @ inv for c in cs]; k = int(np.argmin([max(np.ptp(q[:, i]) for q in Q) for i in range(3)])); ij = [i for i in range(3) if i != k]
    m = np.moveaxis(mask, k, 2); rec = np.zeros(m.shape, bool)
    for q in Q:
        z = int(round(float(np.median(q[:, k]))))
        if 0 <= z < m.shape[2]: rec[:, :, z] ^= polygon2mask(m.shape[:2], q[:, ij])
    return 2 * int((rec & m).sum()) / max(int(rec.sum()) + int(m.sum()), 1)
def read(path):
    """(array ijk, LPS affine) by nibabel / SimpleITK"""
    if str(path).endswith((".nii", ".nii.gz")):
        im = nib.load(path); return np.asarray(im.dataobj), np.diag([-1, -1, 1, 1]) @ im.affine
    import SimpleITK as sitk
    im = sitk.ReadImage(str(path)); A = np.eye(4); A[:3, :3] = np.array(im.GetDirection()).reshape(3, 3) * np.array(im.GetSpacing()); A[:3, 3] = im.GetOrigin(); return sitk.GetArrayFromImage(im).transpose(2, 1, 0), A
def masks(root, s, plan):
    """(ROI name, mask, LPS affine) of the ORIGINAL label"""
    names = s["conversion"]["label_names"] if not s["conversion"].get("seg") else {}
    if s["conversion"].get("on_dicom"):                  # label files laid on the original DICOM series
        from dataops import labels_on_dicom as lod; from dataops.inventory import read_dicom_header
        src = next(x for x in plan["series"] if x["series_key"] == s["reference"])["sources"]; how = s["conversion"]["on_dicom"]; L = s["conversion"]["label_names"]
        v, _, A, _ = lod.place([root / r for r in s["sources"]], lod.image_heads([read_dicom_header(root / r) for r in src], src), how)
        if how.get("masks"):
            for i, a in enumerate(v, 1): yield L[str(i)], a > 0, A
        else:
            for k, nm in L.items():
                if (v[0] == int(k)).any(): yield nm, v[0] == int(k), A
    elif s["conversion"].get("masks"):
        for i, r in enumerate(s["sources"], 1): a, A = read(root / r); yield names[str(i)], a > 0, A
    elif s["conversion"].get("seg"):
        import pydicom
        d = pydicom.dcmread(root / s["sources"][0]); px = d.pixel_array; px = px[None] if px.ndim == 2 else px; sh = d.SharedFunctionalGroupsSequence[0]; F = d.PerFrameFunctionalGroupsSequence
        g = lambda f, k: (f.get(k) or sh.get(k))[0]
        for sg in d.SegmentSequence:
            ix = [i for i, f in enumerate(F) if g(f, "SegmentIdentificationSequence").ReferencedSegmentNumber == sg.SegmentNumber]
            if not ix: continue
            io = np.array(g(F[ix[0]], "PlaneOrientationSequence").ImageOrientationPatient, float); ps = [float(x) for x in g(F[ix[0]], "PixelMeasuresSequence").PixelSpacing]; n = np.cross(io[:3], io[3:])
            pos = {i: np.array(F[i].PlanePositionSequence[0].ImagePositionPatient, float) for i in ix}; t = np.array(sorted({round(float(p @ n), 2) for p in pos.values()})); dz = float(np.median(np.diff(t))) if len(t) > 1 else 1.0
            o = min(pos.values(), key=lambda p: p @ n); A = np.eye(4); A[:3, 0], A[:3, 1], A[:3, 2], A[:3, 3] = io[:3] * ps[1], io[3:] * ps[0], n * dz, o
            m = np.zeros((px.shape[2], px.shape[1], int(round((t[-1] - t[0]) / dz)) + 1), bool)
            for i in ix: m[:, :, int(round((pos[i] @ n - t[0]) / dz))] |= px[i].T > 0
            yield s["conversion"]["label_names"].get(str(int(sg.SegmentNumber)), str(sg.SegmentLabel)), m, A      # the planned name of this segment NUMBER: a provider may give every segment the same label (CT-Lymph-Nodes)
    else:
        a, A = read(root / s["sources"][0]); a = np.round(a)
        for k, nm in names.items(): yield nm, a == int(k), A
def main(run_id, n_get=12):
    run = Run(st.runs_dir, run_id); plan = run.load("plan.json"); m = run.load("manifest.json"); root = Path(run.meta["input_root"]); bad = []
    want = {}
    for i in m["instances"]: want[i["series_uid"]] = want.get(i["series_uid"], 0) + 1
    ser = {s["series_uid"]: s for s in plan["series"] if not s.get("excluded")}
    with dbmod.connection(st.db) as c:
        rows = dbmod.query(c, "SELECT s.series_uid, s.modality, s.instance_count, u.patient_id, COUNT(i.sop_uid) n FROM series s JOIN dataset_series d USING(series_uid) JOIN studies t USING(study_uid) JOIN subjects u USING(subject_uuid) LEFT JOIN instances i USING(series_uid) WHERE d.dataset_uuid=%s GROUP BY s.series_uid", (run.meta["dataset_uuid"],))
    D = {r["series_uid"]: r for r in rows}
    if set(D) != set(want): bad.append(("DB series set differs", len(D), len(want)))
    bad += [("DB count", u[-12:], D[u]["n"], want[u]) for u in want if u in D and D[u]["n"] != want[u]]
    if any(s["modality"] == "PT" for s in ser.values()): bad.append(("PET in the run",))
    nc = 0; counted = 0
    with cf.SeriesFinder(st.central) as f:
        for u, k in want.items():
            r = f.find(u)
            if len(r) != 1: bad.append(("Central series", u[-12:], len(r))); continue
            nc += 1; r = r[0]; q = r.get("NumberOfSeriesRelatedInstances")
            if q not in (None, ""):
                counted += 1
                if int(q) != k: bad.append(("Central count", u[-12:], q, k))
            if r.get("PatientID") not in (None, "") and r["PatientID"] != ser[u]["patient_id"]: bad.append(("Central PatientID", r["PatientID"], ser[u]["patient_id"]))
    print("series wanted", len(want), "in Central", nc, "with count", counted, "in DB", len(D), "subjects", len({s["patient_id"] for s in ser.values()}))
    lab = [s for s in ser.values() if s["modality"] == "RTSTRUCT"]; random.seed(1); pick = random.sample(lab, min(n_get, len(lab))); worst = [0, 0]; nroi = 0
    study = {i["series_uid"]: i["study_uid"] for i in m["instances"]}
    with cf.StructureSetGetter(st.central) as g:
        for s in pick:
            got = g.get(study[s["series_uid"]], s["series_uid"])
            if len(got) != 1: bad.append(("C-GET", s["patient_id"], len(got))); continue
            ds = got[0]; names = {int(r.ROINumber): str(r.ROIName) for r in ds.StructureSetROISequence}
            refs = {str(x.SeriesInstanceUID) for fr in ds.ReferencedFrameOfReferenceSequence for y in fr.RTReferencedStudySequence for x in y.RTReferencedSeriesSequence}
            if not refs <= set(want): bad.append(("reference", s["patient_id"]))
            if s["kind"] != "rtstruct":          # sent as it is: the contours must equal the provider's file
                import pydicom
                o = pydicom.dcmread(root / s["sources"][0]); f = lambda x: [(int(r.ReferencedROINumber), [list(map(float, c.ContourData)) for c in r.get("ContourSequence", [])]) for r in x.ROIContourSequence]
                if f(o) != f(ds) or {int(r.ROINumber): str(r.ROIName) for r in o.StructureSetROISequence} != names: bad.append(("RTSTRUCT differs from the source", s["patient_id"]))
                nroi += len(names); continue
            vol = {}
            for rc in ds.ROIContourSequence: vol[names[int(rc.ReferencedROINumber)]] = [np.array(c.ContourData, float).reshape(-1, 3) for c in rc.get("ContourSequence", [])]
            for nm, mask, A in masks(root, s, plan):
                nv = int(np.count_nonzero(mask))
                if not nv:
                    if vol.get(nm): bad.append(("empty label has a ROI", s["patient_id"], nm))
                    continue
                if not vol.get(nm): bad.append(("ROI missing", s["patient_id"], nm, nv)); continue
                V = nv * abs(np.linalg.det(A[:3, :3])); c0 = [float(np.arange(mask.shape[x]) @ np.count_nonzero(mask, axis=tuple(y for y in range(3) if y != x))) / nv for x in range(3)]; C = (A @ [*c0, 1.0])[:3]
                for nested in (False, True):
                    t, c = solid(vol[nm], A, nested); e = abs(t - V) / V; dc = float(np.linalg.norm(c - C))
                    if e <= 0.05 and dc <= 1.5: break
                nroi += 1
                if e > 0.05 or dc > 1.5:
                    d = redraw(vol[nm], mask, A)
                    if d >= 0.99: print("voxel check", s["patient_id"], nm, nv, "voxels: area", round(e, 3), "but Dice", round(d, 4)); continue
                if nv >= 200:
                    worst = [max(worst[0], e), max(worst[1], dc)]
                    if e > 0.05 or dc > 1.5: bad.append(("geometry", s["patient_id"], nm, round(e, 3), round(dc, 2), nv))
    print("RTSTRUCT read back", len(pick), "ROIs", nroi, "worst volume diff", round(worst[0], 4), "worst centre shift mm", round(float(worst[1]), 3)); print("RESULT", "OK" if not bad else f"{len(bad)} PROBLEMS {bad[:12]}"); return bad
if __name__ == "__main__": sys.exit(bool(main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 12)))
