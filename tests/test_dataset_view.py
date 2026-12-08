"""A-DO-FIND CHANGE (U320 as corrected 2026-12-08): the 데이터 열람 tab is dataset-centred — a search box for the dataset
name with the plain list under it; one dataset page with 메타데이터 (every field, '—' when we hold nothing), 헤더 (the
header as stored, searchable, plus the values that vary / stay constant), 추가된 정보 (what the platform wrote:
PatientID, the four Clinical Trial tags, de-identification, conversions, edits) and 케이스 (opening series and headers
in place); the raw tables only behind one link, /tables/raw."""
import json
import re

import pydicom
import pytest
from conftest import DATASET
from fastapi.testclient import TestClient
from test_pipeline import make_run

from dataops import db as dbmod
from dataops.prepare import prepare
from dataops.retention import purge_images
from dataops.synthetic import write_ct_series
from dataops.web.app import create_app

V1 = {**DATASET, "patient_id_prefix": None, "dataset_name": "Syn-View", "title": "Synthetic view set (test)",
      "source": "TEST-REPO"}


@pytest.fixture
def view(settings, tmp_path, test_db):
    root = tmp_path / "public" / "SynView"
    write_ct_series(root / "a", "CASE-001", n=3)
    write_ct_series(root / "b", "CASE-002", n=2, seed=1)
    run = make_run(settings, root, dataset=V1)
    plan = run.load("plan.json")
    assert run.meta["status"] == "PLANNED", run.load("plan_errors.json")
    prepare(run)
    settings.db = test_db
    with dbmod.connection(test_db) as conn:
        dbmod.migrate(conn)
        dbmod.register_run(conn, run)
    purge_images(run, "test", by="test")                 # the header must come from purged_headers.json
    client = TestClient(create_app(settings))
    key = "d" + DATASET["dataset_uuid"]
    return client, run, plan, key


def section(html: str, sid: str) -> str:
    return html.split(f'<section id="{sid}">', 1)[1].split("</section>", 1)[0]


def test_tab_opens_on_search_and_the_plain_list(view):
    client, run, plan, key = view
    page = client.get("/tables").text
    nav = re.search(r'<nav class="tabs">(.*?)</nav>', page, re.S).group(1)
    assert re.findall(r"<a [^>]*>([^<]+)</a>", nav) == ["대시보드", "데이터셋", "데이터 열람", "정책"]
    body = page.split("<main>", 1)[1]
    assert body.index('id="dv-q"') < body.index('class="std dv-list"')            # the box, then the data
    assert "tpick" not in page and "migration" not in page and "실시간" not in page  # no raw-table text on the tab
    assert f'href="/tables/ds/{key}"' in page and 'href="/tables/raw"' in page
    found = client.get("/tables/find.json", params={"q": DATASET["name"][:6]}).json()
    assert found["items"] and found["items"][0]["href"] == f"/tables/ds/{key}"
    assert client.get("/tables", params={"q": "no-such-dataset-zz"}).text.count("맞는 데이터셋이 없습니다") == 1


def test_one_dataset_page_metadata_header_added_cases(view):
    client, run, plan, key = view
    r = client.get(f"/tables/ds/{key}")
    assert r.status_code == 200
    page = r.text
    meta = section(page, "meta")
    assert "데이터셋명" in meta and "Syn-View" in meta and "라이선스" in meta and "NAS 위치" in meta
    assert '<span class="muted">—</span>' in meta                                  # a gap shows as '—'
    hdr = section(page, "header")
    assert "(0010,0020)" in hdr and "Syn-View_CASE-001" in hdr and "ClinicalTrialProtocolID" in hdr
    assert "7FE0,0010" not in hdr and "PixelData" not in hdr                        # no pixel data
    assert "모두 같음" in hdr and "시리즈마다 같은 값" in hdr                          # the value summary
    added = section(page, "added")
    assert "정책 v1.1" in added and "CASE-001" in added and "PUBLIC_Syn-View_CASE-001" in added
    assert "PUBLIC_Syn-View_&lt;원래 케이스 ID&gt;" in meta and "공개 (public)" in meta     # PatientID 형식 (v1.1)
    assert "ClinicalTrialSponsorName" in added and "TEST-REPO" in added and "꺼짐" in added
    cases = section(page, "cases")
    assert cases.count('class="dv-case"') == 2
    src = re.search(r'data-src="(/tables/ds/[^"]+/case\?c=PUBLIC_Syn-View_CASE-001[^"]*)"', cases).group(1).replace("&amp;", "&")
    frag = client.get(src)
    assert frag.status_code == 200 and frag.text.count('class="dv-series"') == 1
    hsrc = re.search(r'data-src="(/tables/ds/[^"]+/header\?series=[^"]+)"', frag.text).group(1).replace("&amp;", "&")
    h = client.get(hsrc)
    assert h.status_code == 200 and "(0008,0060)" in h.text and "CT" in h.text
    assert client.get(f"/tables/ds/{key}/header", params={"series": "1.2.3.nope"}).status_code == 404
    assert client.get("/tables/ds/zz-bad!").status_code == 404 and client.get("/tables/ds/e999999").status_code == 404


def test_pseudonymised_run_never_shows_original_to_pseudonym(view):
    client, run, plan, key = view
    p = json.loads(run.path("plan.json").read_text())
    p["deid"] = {"enabled": True, "profile": "pseudonym-v2"}
    run.path("plan.json").write_text(json.dumps(p))
    added = section(client.get(f"/tables/ds/{key}").text, "added")
    assert "켜짐" in added and "보이지 않습니다" in added
    assert "<td class=\"mono small\">CASE-001</td>" not in added


def test_raw_tables_only_behind_the_link_and_old_urls(view):
    client, run, plan, key = view
    raw = client.get("/tables/raw")
    assert raw.status_code == 200 and "원본 테이블 (고급)" in raw.text and 'class="tpick"' in raw.text
    for old, new in {"/tables?t=series": "/tables/raw?t=series", "/db": "/tables/raw?",
                     "/browse": "/tables/raw?t=view-series", "/legacy": "/tables/raw?legacy=1#legacy"}.items():
        r = client.get(old, follow_redirects=False)
        assert r.status_code == 307 and r.headers["location"] == new, old
    h = {"x-forwarded-prefix": "/dataops-ui"}
    page = client.get(f"/tables/ds/{key}", headers=h).text
    assert 'data-src="/dataops-ui/tables/ds/' in page and 'href="/dataops-ui/tables/raw"' in page
