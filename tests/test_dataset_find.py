"""D-FIND (U291, D430): find a dataset on 데이터셋 by name / alias / prefix / TCIA collection / modality / ROI as you
type, see one status per dataset with the next step, see NAS folders that were never taken in, open the detail."""
from fastapi.testclient import TestClient

from dataops import catalogue as cat
from dataops import dataset_list as dl
from dataops import dataset_status as dst
from dataops import db as dbmod
from dataops.web.app import create_app
from test_catalogue import _snapshot, nas, write_list  # noqa: F401 - fixture
from test_dataset_actions import _entry


def _tcia(base):
    """A TCIA download tree: a collection with metadata.csv, a LICENSE and DICOM files; an nnU-Net NIfTI set."""
    coll = base / "TCIA" / "QIN-BREAST_2015-09-04"
    (coll / "QIN-BREAST" / "QIN-BREAST-01-0001" / "s1").mkdir(parents=True)
    (coll / "QIN-BREAST" / "QIN-BREAST-01-0001" / "s1" / "1-001.dcm").write_bytes(b"d")
    (coll / "QIN-BREAST" / "LICENSE").write_text("License\n\nThe QIN-BREAST collection is distributed under the "
                                                  "Creative Commons Attribution 3.0 Unported License "
                                                  "(http://creativecommons.org/licenses/by/3.0/).\n")
    (coll / "metadata.csv").write_text("Series UID,Collection,Subject ID,Modality\n1.2,QIN-BREAST,QIN-BREAST-01-0001,MR\n"
                                       "1.3,QIN-BREAST,QIN-BREAST-01-0002,CT\n1.4,QIN-BREAST,QIN-BREAST-02-0003,PT\n")
    nn = base / "LNCTVSeg-DataSet" / "Internal_Cohort"
    for d in ("imagesTr", "labelsTr"):
        (nn / d).mkdir(parents=True)
    for c in ("0001", "0002"):
        for ch in ("0000", "0001"):
            (nn / "imagesTr" / f"volume_{c}_{ch}.nii.gz").write_bytes(b"n")
        (nn / "labelsTr" / f"volume_{c}.nii.gz").write_bytes(b"l")
    return coll, base / "LNCTVSeg-DataSet"


# --------------------------------------------------------------------------- the folder probe (no DB)
def test_probe_reads_format_cases_prefix_and_licence(tmp_path):
    coll, nn = _tcia(tmp_path)
    before = _snapshot(tmp_path)
    p = cat.probe_folder(str(coll))
    assert p == {"data_format": "DICOM", "case_count": 3, "subject_prefix": "QIN-BREAST",
                 "licence_note": "Creative Commons Attribution 3.0 Unported License"}
    q = cat.probe_folder(str(nn))
    assert q["data_format"] == "NIfTI" and q["case_count"] == 2 and q["licence_note"] is None
    assert _snapshot(tmp_path) == before                                  # read only


def test_a_root_inside_a_root_lists_its_collections(tmp_path):
    _tcia(tmp_path)
    roots = ((str(tmp_path), "source", "public"), (str(tmp_path / "TCIA"), "source", "public"))
    names = {f["name"] for f in cat.list_folders(roots) if f.get("path")}
    assert names == {"QIN-BREAST_2015-09-04", "LNCTVSeg-DataSet"}           # TCIA itself is not a dataset


# --------------------------------------------------------------------------- rows, status, search (no DB)
def _folder(fid, path, **kw):
    return {"folder_id": fid, "path": path, "name": path.rsplit("/", 1)[-1], "root": path.rsplit("/", 1)[0],
            "role": "source", "present": 1, "top_entries": 3, "size_bytes": None, "file_count": None, **kw}


def _ds(uuid, name, **kw):
    return {"dataset_uuid": uuid, "name": name, "license": None, "commercial_use": "U", "patient_id_prefix": None,
            "origin": "own", "modalities": ["CT"], "runs": [], "n_subjects": 0, "n_series": 0, "n_instances": 0,
            "n_central": 0, "last_central": None, **kw}


def test_one_status_per_dataset_with_the_next_step():
    entries = [
        {**_entry(1, "CC-Tumor-Heterogeneity (MR)", "MR", folders=["/nas/CC-Tumor-Heterogeneity"],
                  link="https://www.cancerimagingarchive.net/collection/cc-tumor-heterogeneity/", avail="downloaded")},
        {**_entry(2, "CC-Tumor-Heterogeneity (CT)", "CT", folders=["/nas/CC-Tumor-Heterogeneity"],
                  link="https://www.cancerimagingarchive.net/collection/cc-tumor-heterogeneity/", avail="downloaded")},
        _entry(3, "SegRap 2025 Challenge (LN CTV dataset)", "CT", folders=["/raw/LNCTVSeg-DataSet"], avail="downloaded"),
        _entry(4, "Never-Downloaded", "CT"),
        _entry(5, "Broken-Run", "CT", folders=["/nas/broken"], avail="downloaded"),
        _entry(6, "AMOS 2022", "CT", folders=["/nas/amos"], avail="downloaded"),
    ]
    for e in entries:                                     # the probe's columns on the entries' folders
        for m in e["folders"]:
            m["folder"]["name"] = m["folder"]["path"].rsplit("/", 1)[-1]
    entries[0]["folders"][0]["folder"]["subject_prefix"] = "CCTH"
    datasets = [_ds("u-amos", "AMOS 2022", n_central=10, n_subjects=600, last_central="2026-11-02 06:24:28",
                    patient_id_prefix="AMOS_ABD_MRCT_PUB")]
    runs = [{"run_id": "20261204T132414-aaaa", "status": "PILOT_SENT", "input_root": "/raw/LNCTVSeg-DataSet",
             "dataset_uuid": "u-lnctv"},
            {"run_id": "20261201T000000-bbbb", "status": "ANALYSIS_FAILED", "input_root": "/nas/broken/sub",
             "dataset_uuid": "u-broken"},
            {"run_id": "20261101T204942-cccc", "status": "CENTRAL_SENT", "input_root": "/nas/amos", "dataset_uuid": "u-amos"},
            {"run_id": "20261203T000000-dddd", "status": "PLANNED", "input_root": "/nas", "dataset_uuid": "u-all"}]
    folders = [_folder(90, "/nas/TCIA/QIN-BREAST_2015-09-04", data_format="DICOM", case_count=68,
                       subject_prefix="QIN-BREAST", licence_note="Creative Commons Attribution 3.0 Unported License"),
               _folder(91, "/nas/Empty", top_entries=0), _folder(92, "/conv/X", role="converted")]
    rows = dl.build(entries, datasets, [], folders=folders, runs=runs, input_roots=("/nas",))
    by = {r["name"]: r for r in rows}
    assert "CC-Tumor-Heterogeneity" in by and len(by["CC-Tumor-Heterogeneity"]["entries"]) == 2   # one dataset
    assert by["CC-Tumor-Heterogeneity"]["tags"]["modality"] == ["MR", "CT"]
    st = {n: by[n]["status"]["key"] for n in by}
    assert st["AMOS 2022"] == "central" and by["AMOS 2022"]["status"]["detail"] == "600 cases · 2026-11-02"
    assert st["SegRap 2025 Challenge (LN CTV dataset)"] == "pilot"
    assert by["SegRap 2025 Challenge (LN CTV dataset)"]["status"]["next_url"] == "/runs/20261204T132414-aaaa"
    assert st["Broken-Run"] == "failed" and st["Never-Downloaded"] == "not_on_nas"
    assert st["CC-Tumor-Heterogeneity"] == "nas_only"                   # a run on a parent folder is not its run
    assert by["CC-Tumor-Heterogeneity"]["status"]["next_url"] == "/new?dir=/nas/CC-Tumor-Heterogeneity"
    qin = by["QIN-BREAST_2015-09-04"]                                     # on the NAS, in no list: still a row
    assert qin["kind"] == "nas" and qin["status"]["key"] == "nas_only" and qin["eff"]["licence"].startswith("Creative")
    assert "Empty" not in by and "X" not in by                            # empty folders and converted copies: no
    for q, want in (("ccth", "CC-Tumor-Heterogeneity"), ("lnctv", "SegRap 2025 Challenge (LN CTV dataset)"),
                    ("LN CTV", "SegRap 2025 Challenge (LN CTV dataset)"), ("qin", "QIN-BREAST_2015-09-04"),
                    ("cc-tumor-heterogeneity", "CC-Tumor-Heterogeneity"), ("amos_abd", "AMOS 2022")):
        assert want in [r["name"] for r in dl.apply_filters(rows, {}, q)[0]], q
    assert [r["name"] for r in dl.apply_filters(rows, {"status": ["pilot"]})[0]] == \
        ["SegRap 2025 Challenge (LN CTV dataset)"]
    assert dst.acronym("CC-Tumor-Heterogeneity") == "CCTH"


# --------------------------------------------------------------------------- the page (DB)
def test_page_finds_as_you_type_and_opens_the_detail(settings, test_db, tmp_path, nas):  # noqa: F811
    base, roots = nas
    _tcia(base / "Public_dataset")
    roots = roots + ((str(base / "Public_dataset" / "TCIA"), "source", "public"),)
    settings.db = test_db
    settings.input_roots = (str(base / "Public_dataset"),)
    with dbmod.connection(test_db) as conn:
        dbmod.migrate(conn)
        cat.import_list(conn, write_list(tmp_path / "list.xlsx"))
        rep = cat.scan(conn, folders=cat.list_folders(roots))
        assert rep["probed"] >= 2
        qin = dbmod.query(conn, "SELECT * FROM catalog_folders WHERE name='QIN-BREAST_2015-09-04'")[0]
        assert (qin["data_format"], qin["case_count"], qin["subject_prefix"]) == ("DICOM", 3, "QIN-BREAST")
    client = TestClient(create_app(settings))
    page = client.get("/datasets").text
    assert 'id="ds-q"' in page and "datasets.js" in page and 'id="ds-table"' in page
    assert "NAS에만 있음" in page and "QIN-BREAST_2015-09-04" in page
    r = client.get("/datasets?q=qin")                                     # the server filters without the script
    assert "QIN-BREAST_2015-09-04" in r.text and "CHAOS-MR" not in r.text
    assert 'data-server-q="qin"' in r.text
    link = f"/datasets/folder/{qin['folder_id']}"
    assert link in r.text
    d = client.get(link)
    assert d.status_code == 200 and "Creative Commons Attribution 3.0 Unported License" in d.text
    assert "인테이크 이력" in d.text and "케이스" in d.text
    assert client.get("/static/datasets.js").status_code == 200
    csv = client.get("/datasets.csv?q=qin").text
    assert "상태" in csv.splitlines()[0] and "NAS에만 있음" in csv
    entry = client.get("/datasets?q=pancreas").text                        # an entry row opens the entry page
    assert "/catalog/" in entry
