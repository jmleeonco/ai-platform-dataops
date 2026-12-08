"""A-DO-ROIQ (U325): a person's review of each ROI of a dataset (status, reason, standard name, who / when, every change
kept), automatic numbers that help it (cases on page load; empty contours, volume and slice spread from a background
job, 'not computed yet' before) and never set a status, the ROI table on the 데이터 열람 dataset page with an edit
control per row and a bulk 'mark selected as …', and a status filter + chip on the dataset list and the ROI search."""
import dataclasses
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_agent_flow import analyzed, make_settings
from test_web import _hub_headers, _hub_token

from dataops import db as dbmod
from dataops import jobs
from dataops import roi_review as rr
from dataops.prepare import prepare
from dataops.synthetic import make_challenge
from dataops.web.app import create_app

NAME = "SynChallenge"


@pytest.fixture
def reg(tmp_path, monkeypatch, test_db):
    """A registered dataset with RTSTRUCTs made from label maps (liver, spleen), its intake run kept."""
    global UUID, KEY
    settings = make_settings(tmp_path, monkeypatch)
    run = analyzed(settings, make_challenge(tmp_path / "public" / NAME))
    run.store_plan(run.load("plan.json"), [], "test")                    # back to PLANNED: the CLI flow
    prepare(run)
    UUID = run.meta["dataset_uuid"]
    KEY = "d" + UUID
    settings.db = test_db
    with dbmod.connection(test_db) as conn:
        dbmod.migrate(conn)
        dbmod.register_run(conn, run)
        rois = sorted({n for r in dbmod.query(conn, "SELECT roi_names FROM series WHERE modality='RTSTRUCT'")
                       for n in json.loads(r["roi_names"])})
    assert rois, "the mixed set has an RTSTRUCT"
    return settings, run, rois


def section(html: str, sid: str) -> str:
    return html.split(f'<section id="{sid}">', 1)[1].split("</section>", 1)[0]


def csrf_of(client, path):
    page = client.get(path).text
    return re.search(r'name="csrf" value="([^"]+)"', page).group(1)


def post(client, path, data, headers=None):
    return client.post(path, data=data, headers=headers or {}, follow_redirects=False)


def test_roi_section_lists_cases_and_not_reviewed_chips(reg):
    settings, run, rois = reg
    client = TestClient(create_app(settings))
    page = client.get(f"/tables/ds/{KEY}").text
    roi = section(page, "roi")
    assert 'href="#roi"' in page and 'id="rq-table"' in roi
    for name in rois:
        assert f'<td class="mono">{name}</td>' in roi
    assert re.search(r"3 / 4 <span", roi)                                  # cases with it / all 4 cases
    assert roi.count('rq-chip rq-none">미검토</span>') == len(rois)          # absence = not reviewed
    assert "아직 계산 안 됨" in roi and "계산하기" in roi                       # numbers: a job, not page load
    assert 'name="by"' in roi                                                # asked when not framed by the hub
    with dbmod.connection(settings.db) as conn:
        assert dbmod.query(conn, "SELECT COUNT(*) n FROM roi_reviews")[0]["n"] == 0


def test_set_usable_then_not_usable_with_reason_and_read_history(reg):
    settings, run, rois = reg
    client = TestClient(create_app(settings))
    name = rois[0]
    csrf = csrf_of(client, f"/tables/ds/{KEY}")
    r = post(client, f"/tables/ds/{KEY}/roi", {"csrf": csrf, "roi": name, "status": "usable", "reason": "clean",
                                               "standard_name": "Liver", "by": "tester"})
    assert r.status_code == 303 and r.headers["location"].startswith(f"/tables/ds/{KEY}?msg=") \
        and r.headers["location"].endswith("#roi")
    roi = section(client.get(f"/tables/ds/{KEY}").text, "roi")
    assert 'rq-chip rq-ok">사용 가능</span>' in roi and "clean" in roi and "Liver" in roi and "tester" in roi
    r = post(client, f"/tables/ds/{KEY}/roi", {"csrf": csrf, "roi": name, "status": "not_usable",
                                               "reason": "contours cut at the dome", "standard_name": "Liver",
                                               "by": "tester2"})
    assert r.status_code == 303
    roi = section(client.get(f"/tables/ds/{KEY}").text, "roi")
    assert 'rq-chip rq-bad">사용 불가</span>' in roi and "contours cut at the dome" in roi
    hist = client.get(f"/tables/ds/{KEY}/roi/history", params={"roi": name, "box": "h1"}).text
    assert hist.index("사용 가능 → 사용 불가") < hist.index("— → 사용 가능")     # newest first, old -> new
    assert "clean → contours cut at the dome" in hist and "tester2" in hist
    with dbmod.connection(settings.db) as conn:
        h = dbmod.query(conn, "SELECT * FROM roi_review_history ORDER BY history_id")
        assert [(x["old_status"], x["new_status"], x["changed_by"]) for x in h] == \
            [(None, "usable", "tester"), ("usable", "not_usable", "tester2")]
        rev = dbmod.query(conn, "SELECT * FROM roi_reviews")
        assert len(rev) == 1 and rev[0]["dataset_uuid"] == UUID and rev[0]["roi_name"] == name
    # the same values again: nothing recorded
    post(client, f"/tables/ds/{KEY}/roi", {"csrf": csrf, "roi": name, "status": "not_usable",
                                           "reason": "contours cut at the dome", "standard_name": "Liver", "by": "x"})
    with dbmod.connection(settings.db) as conn:
        assert dbmod.query(conn, "SELECT COUNT(*) n FROM roi_review_history")[0]["n"] == 2
    # no reviewer: refused, nothing stored
    r = post(client, f"/tables/ds/{KEY}/roi", {"csrf": csrf, "roi": name, "status": "usable", "by": ""})
    assert "err=" in r.headers["location"]
    assert post(client, f"/tables/ds/{KEY}/roi", {"roi": name, "status": "usable", "by": "x"}).status_code == 403


def test_bulk_mark_selected_keeps_the_other_fields(reg):
    settings, run, rois = reg
    with dbmod.connection(settings.db) as conn:
        rr.set_reviews(conn, UUID, ["A"], "p1", status="caution", reason="small", standard_name="Std_A")
        done = rr.set_reviews(conn, UUID, ["A", "B", "B", ""], "p2", status="usable")      # bulk: reason kept
        assert done == ["A", "B"]
        got = rr.reviews(conn, [UUID])
        assert got["A"]["status"] == "usable" and got["A"]["reason"] == "small" and got["A"]["standard_name"] == "Std_A"
        assert got["B"]["status"] == "usable" and got["B"]["reason"] is None and got["B"]["reviewed_by"] == "p2"
        assert rr.set_reviews(conn, UUID, ["C"], "p3", status="not_reviewed") == []      # absence already says so
        for bad in ({"status": "great"}, {"status": None}):
            with pytest.raises(rr.ReviewError):
                rr.set_reviews(conn, UUID, ["A"], "p", **bad)
        with pytest.raises(rr.ReviewError):
            rr.set_reviews(conn, "not-a-uuid", ["A"], "p", status="usable")
        with pytest.raises(rr.ReviewError):
            rr.set_reviews(conn, UUID, ["A"], " ", status="usable")
    client = TestClient(create_app(settings))
    csrf = csrf_of(client, f"/tables/ds/{KEY}")
    r = client.post(f"/tables/ds/{KEY}/roi", data={"csrf": csrf, "mode": "bulk", "roi": rois[:2], "status": "caution",
                                                    "by": "bulker"}, follow_redirects=False)
    assert r.status_code == 303 and "msg=" in r.headers["location"]
    with dbmod.connection(settings.db) as conn:
        got = rr.reviews(conn, [UUID])
        assert all(got[n]["status"] == "caution" and got[n]["reviewed_by"] == "bulker" for n in rois[:2])
    r = client.post(f"/tables/ds/{KEY}/roi", data={"csrf": csrf, "mode": "bulk", "roi": rois[:1], "by": "b"},
                    follow_redirects=False)
    assert "err=" in r.headers["location"]                                   # bulk needs a status


def test_numbers_come_from_a_background_job_and_never_set_a_status(reg):
    settings, run, rois = reg
    client = TestClient(create_app(settings))
    csrf = csrf_of(client, f"/tables/ds/{KEY}")
    r = post(client, f"/tables/ds/{KEY}/roistats", {"csrf": csrf})
    assert r.status_code == 303 and "msg=" in r.headers["location"]
    queued = [j for j in jobs.list_jobs(settings) if j["kind"] == "roistats"]
    assert len(queued) == 1 and queued[0]["dataset_uuid"] == UUID and queued[0]["run_id"] is None
    assert "계산 중" in section(client.get(f"/tables/ds/{KEY}").text, "roi")
    assert "err=" in post(client, f"/tables/ds/{KEY}/roistats", {"csrf": csrf}).headers["location"]   # one at a time
    jobs.worker(settings, once=True)
    job = jobs.list_jobs(settings)[0]
    assert job["status"] == "done", job["error"]
    assert client.get(f"/jobs/{job['id']}").status_code == 200 and client.get("/jobs").status_code == 200
    with dbmod.connection(settings.db) as conn:
        stats, srun = rr.stats(conn, [UUID])
        assert srun["state"] == "done" and srun["files_read"] >= 1
        assert set(stats) == set(rois)
        s = stats[rois[0]]
        assert s["n_read"] == 3 and s["n_empty"] == 0 and s["volume_ml_median"] > 0 and s["slices_max"] >= 1
        assert dbmod.query(conn, "SELECT COUNT(*) n FROM roi_reviews")[0]["n"] == 0     # numbers never judge
    roi = section(client.get(f"/tables/ds/{KEY}").text, "roi")
    assert "아직 계산 안 됨" not in roi and "다시 계산" in roi and roi.count("미검토</span>") == len(rois)


def test_rtstruct_and_label_numbers_agree(reg):
    """The structure set our converter wrote and the label map it came from give the same slice count and about the
    same volume."""
    settings, run, rois = reg
    plan = run.load("plan.json")
    rs = next(s for s in plan["series"] if s["modality"] == "RTSTRUCT" and not s.get("excluded"))
    label = rr.read_label(Path(run.meta["input_root"]) / rs["sources"][0], rs["conversion"]["label_names"])
    files = list((run.dir / "artifacts").rglob("*.dcm"))
    rt = next(f for f in files if rr.read_rtstruct(f))
    struct = rr.read_rtstruct(rt)
    assert set(label) == set(struct) == set(rois)
    for n in rois:
        assert struct[n]["slices"] == label[n]["slices"] and not struct[n]["empty"]
        assert struct[n]["volume_ml"] == pytest.approx(label[n]["volume_ml"], rel=0.6)
    agg = rr.aggregate([struct, {rois[0]: {"empty": True, "slices": 0, "volume_ml": None}}])
    assert agg[rois[0]]["n_read"] == 2 and agg[rois[0]]["n_empty"] == 1


def test_list_and_roi_search_filter_and_chip(reg):
    settings, run, rois = reg
    name = rois[0]
    client = TestClient(create_app(settings))
    listed = lambda **p: NAME in client.get("/datasets", params=p).text.split('id="ds-table"', 1)[1]  # noqa: E731
    assert listed() and not listed(roiq="usable")                       # nothing reviewed yet: no usable ROI
    with dbmod.connection(settings.db) as conn:
        rr.set_reviews(conn, UUID, [name], "t", status="usable", reason="ok")
    assert listed(roiq="usable") and listed(q=name, roiq="hide_not_usable")
    page = client.get("/datasets", params={"q": name}).text
    assert f'{name} · 사용 가능</span>' in page                          # the asked ROI's chip
    assert 'rq-chip rq-ok">사용 가능 1</span>' in client.get("/datasets").text   # the dataset's summary chip
    with dbmod.connection(settings.db) as conn:
        rr.set_reviews(conn, UUID, [name], "t", status="not_usable", reason="bad")
    assert not listed(q=name, roiq="hide_not_usable") and listed(roiq="hide_not_usable")
    assert client.get("/datasets.csv", params={"q": name, "roiq": "hide_not_usable"}).text.count("\n") == 1
    s = client.get("/search", params={"q": name}).text
    roi_sec = s.split("ROI 이름 ", 1)[1].split("</section>", 1)[0]
    assert re.search(r'rq-chip rq-bad"[^>]*>사용 불가</span>', roi_sec)
    s = client.get("/search", params={"q": name, "roiq": "hide_not_usable"}).text
    assert f"f_roi={name}&amp;f_roi_exact=1" not in s and 'value="hide_not_usable" selected' in s
    s = client.get("/search", params={"q": name, "roiq": "usable"}).text
    assert f"f_roi={name}&amp;f_roi_exact=1" not in s


def test_reviewer_is_the_hub_user_when_framed(reg, tmp_path):
    settings, run, rois = reg
    secret = "s" * 64
    (tmp_path / "hub.secret").write_text(secret + "\n")
    settings = dataclasses.replace(settings, hub_secret_file=tmp_path / "hub.secret")
    client = TestClient(create_app(settings))
    admin = _hub_headers(_hub_token(secret, "admin", "admin1"), "admin", "admin1")
    page = client.get(f"/tables/ds/{KEY}", headers=admin).text
    roi = section(page, "roi")
    assert 'name="by"' not in roi and "검토자 admin1 (허브)" in roi
    csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
    h = {**admin, "origin": "https://hub.example", "cookie": f"dataops_csrf={csrf}"}
    r = post(client, f"/tables/ds/{KEY}/roi", {"csrf": csrf, "roi": rois[0], "status": "usable", "by": "someone"}, h)
    assert r.status_code == 303 and r.headers["location"].startswith(f"/dataops-ui/tables/ds/{KEY}?msg=")
    research = _hub_headers(_hub_token(secret, "lead", "lead1"), "research", "lead1")
    assert post(client, f"/tables/ds/{KEY}/roi", {"csrf": csrf, "roi": rois[0], "status": "caution"},
                {**research, "origin": "https://hub.example", "cookie": f"dataops_csrf={csrf}"}).status_code == 403
    with dbmod.connection(settings.db) as conn:
        assert rr.reviews(conn, [UUID])[rois[0]]["reviewed_by"] == "hub:admin1"


def test_keep_rules():
    st = {"liver": "usable", "spleen": "not_usable"}
    assert rr.keep(st, "usable") and not rr.keep({"spleen": "not_usable"}, "usable")
    assert rr.keep(st, "usable", ["liver"]) and not rr.keep(st, "usable", ["spleen"])
    assert not rr.keep(st, "hide_not_usable", ["spleen"]) and rr.keep(st, "hide_not_usable", ["spleen", "kidney"])
    assert rr.keep(st, "hide_not_usable") and rr.keep({"spleen": "not_usable"}, "hide_not_usable")  # one bad ROI
    assert rr.keep({}, "") and rr.keep({}, "nonsense")
    rows = rr.table([("liver", 3), ("spleen", 1)], 4, {"gone": {"status": "caution", "reason": "r",
                                                               "standard_name": None, "reviewed_by": "p",
                                                               "reviewed_at": None}}, {})
    assert [(r["name"], r["status"], r["cases"]) for r in rows] == [("liver", "not_reviewed", 3),
                                                                  ("spleen", "not_reviewed", 1), ("gone", "caution", 0)]
