"""A-DO-SEARCH (U313): find a dataset from the dashboard by name, alias, collection id, source, modality, body part,
disease / keyword and provider, as you type; and the job worker never runs a job with code older than the tree."""
import pytest
from fastapi.testclient import TestClient

from dataops import catalogue as cat
from dataops import dataset_list as dl
from dataops import dataset_status as dst
from dataops import db as dbmod
from dataops import jobs
from dataops.web.app import create_app
from test_catalogue import nas, write_list  # noqa: F401 - fixture
from test_dataset_actions import _entry
from test_dataset_find import _folder, _tcia

TCIA = "https://www.cancerimagingarchive.net/collection/"


def _rows():
    lung = _entry(1, "NSCLC-Radiomics", "CT", folders=["/nas/TCIA/NSCLC-Radiomics"], link=TCIA + "nsclc-radiomics/",
                  avail="downloaded")
    lung["tags"]["body"] = ["흉부"]
    lung["tags"]["country"] = ["네덜란드"]
    lung["fields"].update({"데이터셋_구축목적": "422명의 비소세포성 폐암(NSCLC) 환자의 치료 전 CT",
                           "데이터 수집 나라": "네덜란드 (Maastricht University Medical Centre+, MAASTRO)",
                           "데이터 수": "422 subjects / 422 studies / 1,265 series"})
    entries = [lung,
               _entry(2, "NSCLC-Radiomics-Genomics", "CT", link=TCIA + "nsclc-radiomics-genomics/", avail="downloaded"),
               _entry(3, "HaN-Seg", "CT", link="https://han-seg2023.grand-challenge.org/"),
               _entry(4, "Pancreas-CT", "CT", link=TCIA + "pancreas-ct/")]
    datasets = [{"dataset_uuid": "u-amos", "name": "AMOS 2022", "license": None, "commercial_use": "U",
                 "patient_id_prefix": None, "origin": "own", "modalities": ["CT"], "runs": [], "n_subjects": 600,
                 "n_series": 1200, "n_instances": 0, "n_central": 10, "last_central": "2026-11-02 06:24:28"}]
    runs = [{"run_id": "20261207T160120-aaaa", "status": "ANALYSIS_FAILED", "input_root": "/nas/TCIA/NSCLC-Radiomics",
             "dataset_uuid": "u-nsclc"},
            {"run_id": "20261101T204942-cccc", "status": "CENTRAL_SENT", "input_root": "/nas/amos", "dataset_uuid": "u-amos"}]
    folders = [_folder(90, "/nas/TCIA/NSCLC-Radiomics-Interobserver1", licence_note="CC BY-NC 3.0"),
               _folder(91, "/nas/NSCLC-Radiomics-Interobserver1")]          # the same collection in two roots
    return dl.build(entries, datasets, [], folders=folders, runs=runs, input_roots=("/nas",))


@pytest.mark.parametrize("q", ["nsclc", "NSCLC", "NSCLC-Radiomics", "nsclc radiomics", "NSCLC_Radiomics",
                               "nsclcradiomics", "nsclc-radio", "Radiomics", "  nsclc   RADIOMICS  ",
                               "tcia", "TCIA nsclc", "ct nsclc", "흉부", "비소세포", "maastro", "네덜란드",
                               "nsclc-radiomics/"])
def test_matcher_variants_find_nsclc_radiomics(q):
    rows = _rows()
    hits, n = dl.find(rows, q)
    assert "NSCLC-Radiomics" in [h["name"] for h in hits], q


@pytest.mark.parametrize("q", ["nsclc pancreas", "radiomicsx", "mr nsclc", "zzzz"])
def test_matcher_does_not_find_what_is_not_there(q):
    assert "NSCLC-Radiomics" not in [h["name"] for h in dl.find(_rows(), q)[0]], q


def test_short_list_ranks_names_first_and_says_where_and_how_far():
    rows = _rows()
    hits, n = dl.find(rows, "nsclc radiomics")
    assert [h["name"] for h in hits][:2] == ["NSCLC-Radiomics", "NSCLC-Radiomics-Genomics"]
    top = hits[0]
    assert top["source"] == "TCIA" and top["modality"] == "CT" and top["href"] == "/catalog/1"
    assert top["counts"].startswith("422 subjects")
    assert top["stage"] == "failed" and top["stage_ko"] == "실패"        # a failed analysis is not 'analysed'
    amos = dl.find(rows, "amos")[0][0]                                 # a registered dataset outside the list
    assert (amos["stage"], amos["counts"], amos["href"]) == ("in Central", "환자 600 · 시리즈 1,200", "/datasets/u-amos")
    assert dl.find(rows, "grand challenge")[0][0]["name"] == "HaN-Seg"
    pan = dl.find(rows, "pancreas")[0][0]
    assert pan["stage"] == "catalogued" and pan["source"] == "TCIA"
    assert dl.find(rows, "") == ([], 0) and dl.find(rows, "zzzz") == ([], 0)


def test_one_nas_row_per_collection_name():
    rows = [r for r in _rows() if r["name"] == "NSCLC-Radiomics-Interobserver1"]
    assert len(rows) == 1 and len(rows[0]["folders"]) == 2
    assert rows[0]["eff"]["licence"] == "CC BY-NC 3.0" and dst.source_of(rows[0]) == "TCIA"


# --------------------------------------------------------------------------- the worker reloads after a deploy
def test_worker_reloads_before_a_job_when_the_code_changed(settings, monkeypatch):
    """2026-12-07: a worker started 2026-11-23 imported the new spec.py against its old rules.py and failed the
    NSCLC-Radiomics analysis ("cannot import name 'OUR_LABEL_REASON'"). It now starts again from the tree first."""
    stamps = iter([("old",), ("new",)])
    monkeypatch.setattr(jobs, "code_stamp", lambda *a: next(stamps))
    ran = []
    monkeypatch.setattr(jobs, "run_job", lambda s, j: ran.append(j["id"]))

    class Reloaded(Exception):
        pass

    def reload(lock):
        lock.close()
        raise Reloaded

    monkeypatch.setattr(jobs, "_reload", reload)
    settings.jobs_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(jobs, "list_jobs", lambda s, limit=50: [{"id": "j1", "status": "queued", "run_id": "r",
                                                                 "created_at": "1"}])
    with pytest.raises(Reloaded):
        jobs.worker(settings)
    assert ran == []                                               # the job waits for the new code


def test_code_stamp_sees_an_edit(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    before = jobs.code_stamp(tmp_path)
    (tmp_path / "a.py").write_text("x = 22\n")
    assert jobs.code_stamp(tmp_path) != before
    assert jobs.code_stamp() and all(p.endswith(".py") for p, *_ in jobs.code_stamp())


# --------------------------------------------------------------------------- the page (DB)
def test_dashboard_finds_as_you_type(settings, test_db, tmp_path, nas):  # noqa: F811
    base, roots = nas
    _tcia(base / "Public_dataset")
    roots = roots + ((str(base / "Public_dataset" / "TCIA"), "source", "public"),)
    settings.db = test_db
    settings.input_roots = (str(base / "Public_dataset"),)
    with dbmod.connection(test_db) as conn:
        dbmod.migrate(conn)
        cat.import_list(conn, write_list(tmp_path / "list.xlsx"))
        cat.scan(conn, folders=cat.list_folders(roots))
    client = TestClient(create_app(settings))
    page = client.get("/").text
    assert 'id="dash-q"' in page and "dashboard.js" in page and 'data-endpoint="/find.json"' in page
    assert "<kbd>/</kbd>" in page
    for q in ("qin", "QIN-BREAST", "qin breast", "qin_breast"):
        r = client.get("/", params={"q": q}).text                     # without the script: the server lists them
        assert "QIN-BREAST_2015-09-04" in r and "/datasets/folder/" in r, q
        j = client.get("/find.json", params={"q": q}).json()
        assert j["q"] == q and j["n"] >= 1 and j["hits"][0]["name"] == "QIN-BREAST_2015-09-04", q
        assert j["hits"][0]["source"] == "TCIA" and j["hits"][0]["stage"] == "catalogued"
    none = client.get("/", params={"q": "zzzz-nothing"}).text
    assert "찾은 데이터셋이 없습니다" in none and "catalog-import" in none
    assert client.get("/find.json", params={"q": "zzzz"}).json() == {"q": "zzzz", "hits": [], "n": 0}
    assert client.get("/static/dashboard.js").status_code == 200
    s = client.get("/search", params={"q": "qin-breast"}).text          # the 검색 page finds the dataset too
    assert "QIN-BREAST_2015-09-04" in s and "찾은 것이 없습니다" not in s
