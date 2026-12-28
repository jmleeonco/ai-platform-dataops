"""A-DO-TABS (U319): four tabs (대시보드, 데이터셋, DB 테이블, 정책); the DB 테이블 page lists every table of the
management DB with its row count (the two joined views first, the pseudonymisation map DB's tables counted but hidden)
and shows a picked table as a plain grid with sort / filter / paging / CSV; the Central summary is a dashboard
section; every former URL (/browse, /db, /search, /legacy, /central, /new) still answers (the hub frames deep links)."""
import csv
import io
import re

import pytest
from conftest import DATASET
from fastapi.testclient import TestClient
from test_pipeline import make_run

from dataops import db as dbmod
from dataops.local_send import send_local
from dataops.prepare import prepare
from dataops.web.app import create_app

MARK = "ORIGINAL-SECRET-NAME-42"


@pytest.fixture
def client(settings, mixed, scp, test_db, test_map_db):
    run = make_run(settings, mixed, DATASET)
    prepare(run)
    send_local(run, scp.target())
    settings.db, settings.deid_map_db = test_db, test_map_db
    with dbmod.connection(test_db) as conn:
        dbmod.migrate(conn)
        dbmod.register_run(conn, run)
    with dbmod.connection(test_map_db) as conn:
        dbmod.migrate(conn, dbmod.DEIDMAP_MIGRATIONS_DIR)
        with conn.cursor() as cur:
            cur.execute("INSERT INTO deid_subject_mappings (subject_uuid, dataset_uuid, run_uuid, internal_hash,"
                        " original_patient_id, original_patient_name, pseudonym_patient_id)"
                        " VALUES (%s,%s,%s,%s,%s,%s,%s)", ("0" * 36, "1" * 36, "2" * 36, "h" * 32, MARK, MARK, "P_1"))
        conn.commit()
    return TestClient(create_app(settings))


def nav(html: str) -> list[str]:
    block = re.search(r'<nav class="tabs">(.*?)</nav>', html, re.S).group(1)
    return re.findall(r"<a [^>]*>([^<]+)</a>", block)


def test_four_tabs_and_the_dashboard_keeps_button_search_and_central(client):
    page = client.get("/").text
    assert nav(page) == ["대시보드", "데이터셋", "데이터 열람", "정책"]
    assert "새 데이터셋 분석" in page and 'id="dash-q"' in page           # the button (to /new) and the search box
    assert 'href="/new"' in page and 'id="central"' in page and "Central 업로드" in page
    for path in ("/datasets", "/tables", "/tables/raw", "/policy", "/search?q=syn", "/new"):
        assert nav(client.get(path).text) == ["대시보드", "데이터셋", "데이터 열람", "정책"], path


def test_db_tables_page_lists_every_table_with_counts_and_hides_the_map(client, test_db):
    with dbmod.connection(test_db) as conn:
        names = [r["t"] for r in dbmod.query(conn, "SELECT TABLE_NAME t FROM information_schema.TABLES"
                                                   " WHERE TABLE_SCHEMA=DATABASE() AND TABLE_TYPE='BASE TABLE'")]
        counts = dbmod.table_counts(conn, names)
    page = client.get("/tables/raw").text
    picker = re.search(r'<nav class="tpick"[^>]*>(.*?)</nav>', page, re.S).group(1)
    entries = re.findall(r'href="/tables/raw\?t=([^"]+)"[^>]*>([^<]+)<span class="n">([^<]+)</span>', picker)
    assert [e[0] for e in entries[:2]] == ["view-series", "view-patients"]          # the joined views first
    listed = {e[0]: int(e[2].replace(",", "")) for e in entries[2:] if not e[0].startswith("deid_")}
    assert listed == counts and {"series", "datasets", "dataset_names", "catalog_entries"} <= set(listed)
    assert all(f"t={t}" in picker for t in dbmod.DEID_TABLES) and picker.count("숨김") == len(dbmod.DEID_TABLES)
    assert re.search(r"t=deid_subject_mappings\"[^>]*>deid_subject_mappings <span class=\"n\">1</span>", picker)
    assert "migration" in page and "0015_dataset_copies" in page                     # the compact line
    # the map DB's rows are never shown: page, CSV and row view refuse
    r = client.get("/tables/raw?t=deid_subject_mappings")
    assert r.status_code == 403 and MARK not in r.text and "숨김" in r.text
    assert client.get("/db/deid_subject_mappings.csv").status_code == 403
    r = client.get(f"/db/deid_subject_mappings/row?subject_uuid={'0' * 36}")
    assert r.status_code == 403 and MARK not in r.text
    assert MARK not in client.get("/db/deid_subject_mappings").text                # the former URL redirects here


def test_series_and_datasets_rows_with_sort_filter_paging_and_csv(client, test_db):
    with dbmod.connection(test_db) as conn:
        series = dbmod.query(conn, "SELECT series_uid, modality FROM series ORDER BY series_uid DESC")
        before = dbmod.table_counts(conn)
    r = client.get("/tables/raw", params={"t": "series", "sort": "series_uid", "dir": "desc"})
    assert r.status_code == 200
    uids = re.findall(r'/db/series/row\?series_uid=([0-9.]+)"', r.text)
    assert uids == [s["series_uid"] for s in series]                                # every row, sorted
    head = re.search(r"<tr>(.*?)</tr>", r.text.split('class="std dbt"', 1)[1], re.S).group(1)
    assert all(c in head for c in ("series_uid", "study_uid", "modality", "metadata_json"))   # all columns
    rt = [s for s in series if s["modality"] == "RTSTRUCT"]
    r = client.get("/tables/raw", params={"t": "series", "modality": "RTSTRUCT"})       # exact filter
    assert len(re.findall(r"/db/series/row\?", r.text)) == len(rt) and "modality = RTSTRUCT" in r.text
    csv_link = re.search(r'href="(/db/series\.csv\?[^"]+)"', r.text).group(1).replace("&amp;", "&")
    rows = list(csv.reader(io.StringIO(client.get(csv_link).text.lstrip("﻿"))))
    assert rows[0][0] == "series_uid" and len(rows) == len(rt) + 1                  # CSV of the current filter
    r = client.get("/tables/raw", params={"t": "series", "n": 25, "p": 2})              # paging
    assert r.status_code == 200 and len(re.findall(r"/db/series/row\?", r.text)) == max(0, min(25, len(series) - 25))
    r = client.get("/tables/raw", params={"t": "datasets", "q": DATASET["name"][:6]})   # text filter
    assert DATASET["dataset_uuid"] in r.text and 'action="/tables/raw"' in r.text and 'name="t" value="datasets"' in r.text
    assert "1행" in client.get("/tables/raw", params={"t": "datasets"}).text
    assert client.get("/tables/raw", params={"t": "datasets", "q": "no-such-thing"}).text.count("행 없음") == 1
    assert client.get("/tables/raw?t=nope").status_code == 404 and client.get("/tables/raw?t=a.b").status_code == 404
    with dbmod.connection(test_db) as conn:
        assert dbmod.table_counts(conn) == before                                   # read only


def test_joined_views_are_picker_entries(client):
    r = client.get("/tables/raw", params={"t": "view-series", "f_modality": "RTSTRUCT"})
    assert r.status_code == 200 and "시리즈 단위 보기" in r.text and 'name="t" value="view-series"' in r.text
    assert "/browse.csv?view=series" in r.text and "f_modality=RTSTRUCT" in r.text
    r = client.get("/tables/raw", params={"t": "view-patients"})
    assert r.status_code == 200 and "환자 단위 보기" in r.text and "/static/browse.js" in r.text


def test_former_urls_still_answer(client):
    expect = {"/browse?view=patients&q=x": "/tables/raw?t=view-patients&q=x", "/db": "/tables/raw?",
              "/db/series?modality=CT": "/tables/raw?t=series&modality=CT", "/legacy": "/tables/raw?legacy=1#legacy",
              "/tables?t=series&modality=CT": "/tables/raw?t=series&modality=CT",
              "/central": "/#central"}
    for old, new in expect.items():
        r = client.get(old, follow_redirects=False)
        assert r.status_code == 307 and r.headers["location"] == new, old
        assert client.get(old).status_code == 200, old
    for same in ("/search?q=syn", "/new"):
        assert client.get(same).status_code == 200, same
    page = client.get("/search", params={"q": DATASET["name"][:6]}).text       # 검색 results lead into the tables
    assert "/tables/raw?t=datasets&amp;dataset_uuid=" in page and "/tables/raw?t=view-series" in page
    assert "기존 DB" in client.get("/legacy").text


def test_a_finished_job_renews_the_kept_counts_without_a_request(settings, test_db, monkeypatch):
    """D-DASH-SPEED: the web watches the job files; nobody has to open a page for the counts to be right."""
    import json
    import time

    from dataops.web import app as webapp
    monkeypatch.setattr(webapp, "KEEP_POLL_S", 0.05)
    settings.db = test_db
    with dbmod.connection(test_db) as conn:
        dbmod.migrate(conn)
    settings.jobs_dir.mkdir(parents=True, exist_ok=True)
    store = settings.runs_dir.parent / "summaries" / "db_facts_v2.json"

    def kept():
        try:
            return json.loads(store.read_text())["value"]["counts"]["external_mappings"]
        except (OSError, ValueError):
            return None

    def wait(n):
        end = time.monotonic() + 15
        while kept() != n:
            assert time.monotonic() < end, f"{kept()} != {n}"
            time.sleep(0.02)
    create_app(settings, warm_views=True)
    wait(0)                                             # warmed at the start
    time.sleep(0.5)
    with dbmod.connection(test_db) as conn:
        cols = {r["Field"]: r for r in dbmod.query(conn, "SHOW COLUMNS FROM external_mappings")}
        need = [c for c, r in cols.items() if r["Null"] == "NO" and r["Default"] is None and "auto" not in r["Extra"]]
        with conn.cursor() as cur:
            cur.execute("SET foreign_key_checks=0")
            cur.execute(f"INSERT INTO external_mappings ({', '.join(need)}) VALUES ({', '.join(['%s'] * len(need))})",
                        ["1"] * len(need))
        conn.commit()
    time.sleep(0.5)
    assert kept() == 0                                  # nothing finished yet
    (settings.jobs_dir / "20261228T000000-abcdef-publish.json").write_text('{"id": "x", "status": "done"}')
    wait(1)
