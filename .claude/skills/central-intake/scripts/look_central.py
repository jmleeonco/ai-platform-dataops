"""Contact sheet of a dataset that is ALREADY in Central: C-GET of n sampled RTSTRUCTs and the image series they lie on, drawn by look.tile.
`python look_central.py RUN [n] [seed]` -> look/central_<RUN>_<k>.png. Read-only on Central; the fetched files live in a temporary folder."""
import json, random, sys, tempfile
from pathlib import Path
ROOT = next(p for p in Path(__file__).resolve().parents if (p / "dataops").is_dir()); sys.path.insert(0, str(ROOT))
from PIL import Image
from pydicom.dataset import Dataset
from pynetdicom import AE, build_role, evt
from pynetdicom.sop_class import CTImageStorage, MRImageStorage, RTStructureSetStorage, StudyRootQueryRetrieveInformationModelGet as GET
from dataops.config import load_settings
import look
def main(rid, n=8, seed=1):
    st = load_settings(); c = st.central; D = look.RUNS / rid; m = json.loads((D / "manifest.json").read_text()); p = {s["series_uid"]: s for s in json.loads((D / "plan.json").read_text())["series"]}
    study = {i["series_uid"]: i["study_uid"] for i in m["instances"]}; cnt = {}
    for i in m["instances"]: cnt[i["series_uid"]] = cnt.get(i["series_uid"], 0) + 1
    rt = [s for s in m["series"] if p[s["series_uid"]]["modality"] == "RTSTRUCT"]; pick = random.Random(seed).sample(rt, min(n, len(rt))); T = []
    ae = AE(ae_title=c.calling_ae); ae.add_requested_context(GET); [ae.add_requested_context(x) for x in (CTImageStorage, MRImageStorage, RTStructureSetStorage)]; ae.acse_timeout = ae.dimse_timeout = ae.network_timeout = 60
    with tempfile.TemporaryDirectory(dir=sys.argv[4] if len(sys.argv) > 4 else None) as tmp:
        tmp = Path(tmp); files = {}
        def store(e):
            d = e.dataset; d.file_meta = e.file_meta; f = f"{d.SOPInstanceUID}.dcm"; d.save_as(tmp / f, enforce_file_format=True); files.setdefault(str(d.SeriesInstanceUID), []).append(f); return 0
        a = ae.associate(c.host, int(c.port), ae_title=c.called_ae, ext_neg=[build_role(x, scp_role=True) for x in (CTImageStorage, MRImageStorage, RTStructureSetStorage)], evt_handlers=[(evt.EVT_C_STORE, store)]); assert a.is_established
        def get(u):
            q = Dataset(); q.QueryRetrieveLevel = "SERIES"; q.StudyInstanceUID = study[u]; q.SeriesInstanceUID = u
            s = [x.Status if x else None for x, _ in a.send_c_get(q, GET)][-1]; assert s == 0 and len(files.get(u, [])) == cnt[u], (u[-12:], s, len(files.get(u, [])), cnt[u])
        import pydicom
        for s in pick:
            u = s["series_uid"]; get(u); d = pydicom.dcmread(tmp / files[u][0]); r = str(d.ReferencedFrameOfReferenceSequence[0].RTReferencedStudySequence[0].RTReferencedSeriesSequence[0].SeriesInstanceUID); get(r); t = look.tile(tmp, m, s, files); t and T.append(t)
        a.release()
    look.OUT.mkdir(exist_ok=True)
    for k in range(0, len(T), 8):
        S = Image.new("RGB", (4 * 460, 2 * 506)); [S.paste(t, (j % 4 * 460, j // 4 * 506)) for j, t in enumerate(T[k:k + 8])]; S.save(look.OUT / f"central_{rid}_{k // 8}.png")
    print(rid, len(T), "of", len(pick), "drawn")
if __name__ == "__main__": main(sys.argv[1], *map(int, sys.argv[2:4]))
