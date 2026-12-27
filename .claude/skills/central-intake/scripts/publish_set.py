"""One labelled public dataset to Central, end to end (owner instruction 2026-12-23, scope: STATUS USER line of that day).
plan -> register name -> pilot to the local SCP -> automatic checks -> approval on the owner's instruction -> full freeze
-> checks on every case -> Central -> DB -> purge.  Any failed check stops before the next step."""
import sys, json, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
from fullplan import build, proposal
import look, names
from dataops import naming, db as dbmod, retention
from dataops.config import load_settings
from dataops.jobs import _publish
from dataops.local_send import send_local
from dataops.prepare import prepare
from dataops.publish import approve, central_ready, coverage
from dataops.runs import Run
HERE = Path(__file__).resolve().parents[4] / "runtime" / "central"; HERE.mkdir(parents=True, exist_ok=True); NOTE = "사용자 지시 2026-12-23 (대화): 라벨 있는 공공 데이터셋 Central 업로드, 자동 검사 통과분은 지시로 승인을 갈음"
MIN_DICE = 0.95
def say(*a): print(time.strftime("%H:%M:%S"), *a, flush=True)
def stop(why): say("STOP", why); sys.exit(1)
def really_ct(s, root):
    """Second look at a CT the value rule doubts (metal gives values far above the rule's limit): read the ORIGINAL file.
    CT = air at -1024..-900 for a good part of the volume, and soft tissue (-150..250 HU) in the middle."""
    import nibabel as nib, numpy as np
    from dataops import nfs
    a = np.asarray(nib.load(nfs.readable(Path(root) / next(iter(s["sources"])))).dataobj, dtype=np.float32); c = tuple(slice(n * 3 // 8, n * 5 // 8 + 1) for n in a.shape[:2])
    air, soft, low, top = float(np.mean(a <= -900)), float(np.mean((a[c] > -150) & (a[c] < 250))), float(a.min()), float(a.max())
    say("second look", s["subject_key"], "air", round(air, 3), "soft tissue in the middle", round(soft, 3), "min", low, "max", top)
    deep = a[a < -3100]; filler = deep.size and float(np.mean(deep == low)) > 0.99      # one filler value outside the scan circle, or a few voxels beside metal (KiTS23 00015/00419, 00097/00166: looked at 2026-12-26)
    if deep.size: say("  below -3100:", deep.size, "voxels,", "one filler value" if filler else "metal streaks" if deep.size < 1e-4 * a.size else "NOT explained")
    return air >= 0.05 and soft >= 0.4 and (not deep.size or bool(filler) or deep.size < 1e-4 * a.size)
MR_RESCALED = {"SPIDER": (-1000, 3096)}      # folder name: the range the provider scaled its MR to; images looked at by the agent (T1/T2 spine, 2026-12-24)
def rescaled_mr(s, root):
    """An MR whose values look like CT numbers only because the provider rescaled them: the ORIGINAL file must span exactly that range."""
    import SimpleITK as sitk
    r = MR_RESCALED.get(Path(root).name)
    if not r: return False
    a = sitk.GetArrayFromImage(sitk.ReadImage(str(Path(root) / next(iter(s["sources"]))))); return (int(a.min()), int(a.max())) == r
def check(m, what, root=None):
    bad = []; n = 0
    for s in m["series"]:
        c = s.get("conversion_report") or {}
        if c.get("modality_check") not in (None, "ok") and not (root and s["kind"] == "nifti" and c["modality_check"].startswith("주의: CT ") and really_ct(s, root)) and not (root and c["modality_check"].startswith("주의: MR ") and rescaled_mr(s, root)): bad.append((s["subject_key"], "modality", c["modality_check"]))
        for x in c.get("rois", []):
            n += 1
            if x["dice_roundtrip"] is not None and x["dice_roundtrip"] < MIN_DICE: bad.append((s["subject_key"], x["name"], x["dice_roundtrip"], x.get("voxels")))
    say(what, "series", len(m["series"]), "instances", len(m["instances"]), "ROIs", n, "below", MIN_DICE, ":", len(bad), bad[:8]); return bad
def in_central(st, plan):
    """{case: PatientID in Central} for original DICOM whose StudyInstanceUID Central already holds."""
    from pydicom.dataset import Dataset; from pynetdicom import AE; from pynetdicom.sop_class import StudyRootQueryRetrieveInformationModelFind as F
    c = st.central; ae = AE(ae_title=c.calling_ae); ae.add_requested_context(F); ae.acse_timeout = ae.dimse_timeout = ae.network_timeout = 30; out = {}
    todo = {s["study_uid"]: s["subject_key"] for s in plan["series"] if s["kind"] == "dicom" and not s.get("excluded")}
    if not todo: return out
    a = ae.associate(c.host, int(c.port), ae_title=c.called_ae)
    if not a.is_established: stop("Central C-FIND: no association")
    for u, k in todo.items():
        q = Dataset(); q.QueryRetrieveLevel = "STUDY"; q.StudyInstanceUID = u; q.PatientID = ""; n = 0
        for x, d in a.send_c_find(q, F):
            if x is None or not hasattr(x, "Status"): stop("Central C-FIND: no answer")
            if x.Status in (0xFF00, 0xFF01) and d is not None: out[k] = str(d.get("PatientID", ""))
            elif x.Status not in (0, 0xFF00, 0xFF01): stop(f"Central C-FIND 0x{x.Status:04X}")
    a.release(); say("studies asked", len(todo), "cases already in Central", len(out), dict(list(out.items())[:6])); return out
BARE_OTHER = {"TotalSegmentator-MR": "sNNNN in Central is TotalSegmentator-CT (every study looked at holds CT + RTSTRUCT, 2026-12-27)"}
def bare_ids(st, plan, n=15):
    """Old uploads used the provider's case ID as PatientID: ask Central for a sample of them (numeric IDs mean nothing)."""
    import random
    from pydicom.dataset import Dataset; from pynetdicom import AE; from pynetdicom.sop_class import StudyRootQueryRetrieveInformationModelFind as F
    K = sorted({s["subject_key"] for s in plan["series"] if not s.get("excluded") and not s["subject_key"].isdigit()}); K = random.Random(7).sample(K, min(n, len(K))); hit = []
    if not K: say("bare case IDs are numbers: not asked"); return hit
    c = st.central; ae = AE(ae_title=c.calling_ae); ae.add_requested_context(F); ae.acse_timeout = ae.dimse_timeout = ae.network_timeout = 60; a = ae.associate(c.host, int(c.port), ae_title=c.called_ae)
    if not a.is_established: stop("Central C-FIND: no association")
    for k in K:
        q = Dataset(); q.QueryRetrieveLevel = "STUDY"; q.PatientID = k; q.StudyInstanceUID = ""
        for x, d in a.send_c_find(q, F):
            if x is None or not hasattr(x, "Status"): stop("Central C-FIND: no answer")
            if x.Status in (0xFF00, 0xFF01): hit.append(k)
            elif x.Status != 0: stop(f"Central C-FIND 0x{x.Status:04X}")
    a.release(); say("bare case IDs asked", len(K), "found", len(set(hit)), sorted(set(hit))[:4]); return hit
def resume(name, rid):
    """Go on with a run that stopped at the full check (approved, frozen, nothing sent), or whose send was partial
    (only what Central has not accepted goes again), or that was sent but not registered: check again, then publish."""
    st = load_settings(); run = Run(st.runs_dir, rid); plan = run.load("plan.json")
    if plan["dataset"]["name"] != name and plan["dataset"].get("dataset_name") != name or run.meta["status"] not in ("PREPARED", "CENTRAL_PARTIAL", "CENTRAL_SENT") or run.meta["status"] == "CENTRAL_SENT" and run.load("registration.json"): stop("not a stopped run of this dataset")
    say("run", rid, "resumed")
    if check(run.load("manifest.json"), "full", run.meta["input_root"]): stop("full check: approved but NOT sent, images kept")
    if not look.reviewed(run.id): say("WAITING for the agent to look: python look.py", run.id); sys.exit(3)
    r = _publish(st, run, {}, say); say("DONE", r.get("counts"), r["status"], "registered", r.get("registered"), "purged", bool(r.get("purged")))
def main(name, pilots, go):
    if go and (HERE / 'HOLD_ALL').exists(): stop('queue held: ' + (HERE / 'HOLD_ALL').read_text().strip())
    st = load_settings(); ok, why = central_ready(st.central)
    if not ok: stop(why)
    if go and retention.slot_holders(st.runs_dir) or go and retention.slot_holders(HERE.parent / "samples" / "runs"): stop("image slot in use")
    d = proposal(name)[1]["dataset"]
    if d["commercial_use"] not in ("Y", "N"): stop("licence unknown")
    run, plan, info = build(name, st.runs_dir if go else HERE / "dry", pilots, lambda pl: in_central(st, pl)); root, uid, err = run.meta["input_root"], run.meta["dataset_uuid"], info["errors"]
    say("run", run.id, json.dumps(info, ensure_ascii=False))
    if not info["subjects"] or info["no_label"]: stop("a case without a label")
    if bare_ids(st, plan):
        if name not in BARE_OTHER: stop('Central already has these cases under their bare IDs')
        say("bare IDs belong to another dataset:", BARE_OTHER[name])
    cov = coverage(run, plan=plan); say("coverage", {k: (v if isinstance(v, int) else len(v)) for k, v in cov.items() if k in ("unclassified", "missing_series")})
    if err or cov["unclassified"]: stop("plan not clean")
    if not go: return
    with dbmod.connection(st.db) as c:
        more, note = names.fields(name)
        old = naming.get(c, name) or {}; more["aliases"] = sorted({*more["aliases"], *(old.get("aliases") or [])}); more.update({k: old[k] for k in ("institution", "country", "disclosure", "role") if old.get(k)})     # keep what a person entered
        naming.register(c, name, title=d["title"], source=d["source"], dataset_uuid=uid, input_root=str(root), by="ai-platform-dataops", note=" ".join(filter(None, [note, f"PatientID PUBLIC_{name}_<증례>.", NOTE])), licence=d.get("license") or old.get("licence") or None, commercial_use=d["commercial_use"], real_synthetic="real", **more)
    m = prepare(run, "pilot"); 
    if check(m, "pilot", root): stop("pilot check")
    r = send_local(run, st.local_scp, scope="pilot"); say("local", r["counts"], r["status"])
    if r["status"] != "PILOT_SENT": stop("pilot not received")
    approve(run, "ljm", plan["dataset"]["name"], NOTE); say("approved on the owner's instruction")
    m = prepare(run, "full")
    if check(m, "full", root): stop("full check: approved but NOT sent, images kept")
    if not look.reviewed(run.id): say("WAITING for the agent to look: python look.py", run.id); sys.exit(3)
    r = _publish(st, run, {}, say); say("DONE", r.get("counts"), r["status"], "registered", r.get("registered"), "purged", bool(r.get("purged")))
if __name__ == "__main__" and "--resume" in sys.argv: resume(sys.argv[1], sys.argv[sys.argv.index("--resume") + 1])
elif __name__ == "__main__": main(sys.argv[1], [x for x in sys.argv[2:] if not x.startswith("--")], "--go" in sys.argv)
