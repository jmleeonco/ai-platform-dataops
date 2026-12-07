"""A-DO-POLICY (U317, CONTRACT §136, D443): the naming policy v1.0 — PatientID = <DatasetName>_<original case ID>,
the dataset-name rules, the four Clinical Trial header tags on frozen files (originals kept in the run record),
legacy prefix plans untouched, the dataset-name registry with aliases read by the search, and the 정책 page."""
import json
import re

import pydicom
import pytest
from conftest import DATASET
from fastapi.testclient import TestClient
from test_agent_flow import RS_CLASS, analyzed, make_settings
from test_pipeline import make_run

from dataops import catalogue as cat
from dataops import dataset_list as dl
from dataops import db as dbmod
from dataops import naming
from dataops.plan import validate_plan
from dataops.prepare import HEADER_ORIGINALS, prepare, verify_artifacts
from dataops.synthetic import make_challenge, write_ct_series
from dataops.web.app import create_app
from test_catalogue import nas, write_list  # noqa: F401 - fixture

V1 = {**DATASET, "patient_id_prefix": None, "dataset_name": "Syn-Mixed", "title": "Synthetic mixed set (test)",
      "source": "TEST-REPO"}


# --------------------------------------------------------------------------- the rules (§136, POLICY.md §3, §7)
@pytest.mark.parametrize("name", ["NSCLC-Radiomics", "RIDER-Lung-CT", "CRLM", "MSD-Liver", "MSD-Lung", "UPENN-GBM",
                                  "SMC-Esophagus", "YCC-HNN", "NCC-Cervix-MR", "TumorSynth-Esophagus", "Pancreas-CT",
                                  "A" * 32, "Abc"])
def test_good_dataset_names(name):
    assert naming.name_problems(name) == []


@pytest.mark.parametrize("name, why", [
    ("NSCLC_Radiomics", "'_'"),                     # an underscore would split the PatientID in the wrong place
    ("TCIA_THX_CT_LUNG1_NC", "'_'"),                # the old prefix form
    ("Decathlon-Task03", "Task 번호"),               # a task number says nothing about the content
    ("Pancreas CT", "' '"), ("폐암-CT", "영문자로 시작"), ("CRLM(TCIA)", "'('"),
    ("ab", "3~32자"), ("A" * 33, "3~32자"), ("2020-YCC", "영문자로 시작"), ("NSCLC-", "하이픈(-)으로 끝나지"),
    ("", "없습니다"),
])
def test_bad_dataset_names(name, why):
    problems = naming.name_problems(name)
    assert problems and why in " ".join(problems), (name, problems)


def test_unique_case_insensitively_against_names_and_earlier_prefixes():
    taken = {"nsclc-radiomics": "등록된 데이터셋명 NSCLC-Radiomics", "amos": "기존 접두어 AMOS"}
    assert "이미 쓰는" in " ".join(naming.name_problems("nsclc-RADIOMICS", taken))
    assert naming.name_problems("Amos", taken) and naming.name_problems("AMOS-2022", taken) == []


def test_case_ids_and_patient_id_length():
    assert naming.case_id("LUNG1-233") == "LUNG1-233" and naming.case_id("liver_12") == "liver_12"
    assert naming.case_id("P 01/x#2") == "P-01-x-2"
    assert naming.split_patient_id("MSD-Liver_liver_12") == ("MSD-Liver", "liver_12")      # the FIRST underscore
    assert naming.patient_id("NSCLC-Radiomics", "LUNG1-233") == "NSCLC-Radiomics_LUNG1-233"
    assert naming.id_problems("NSCLC-Radiomics", "LUNG1-233") == []
    assert "64자" in " ".join(naming.id_problems("A" * 32, "x" * 32))                       # 65 characters
    assert naming.public_name("RIDER Lung CT") == "RIDER-Lung-CT"


# --------------------------------------------------------------------------- plans: legacy and v1.0
def test_a_legacy_prefix_plan_is_still_valid_and_unchanged(settings, mixed):
    run = make_run(settings, mixed)                                    # DATASET carries the old prefix
    plan = run.load("plan.json")
    assert run.meta["status"] == "PLANNED" and "case_ids" not in plan
    dicom = [s for s in plan["series"] if s["kind"] == "dicom"]
    assert all(s["patient_id"] == f"SYN_FULL_MULTI_IO_{s['source_ids']['patient_id']}" for s in dicom)
    assert not any("case_original" in s for s in plan["series"])
    m = prepare(run)
    out = pydicom.dcmread(run.dir / next(i["path"] for i in m["instances"] if i["source"]["kind"] == "dicom"))
    assert "ClinicalTrialProtocolID" not in out                       # the old rule writes no Clinical Trial tag
    assert not run.path(HEADER_ORIGINALS).exists()


def test_v1_passthrough_changes_only_the_id_and_four_tags(settings, tmp_path):
    root = tmp_path / "public" / "SynDicom"
    write_ct_series(root / "a", "P 01/x", n=3)                         # a case ID with characters the rule maps
    files = write_ct_series(root / "b", "LUNG1-233", n=3, seed=1)
    ds = pydicom.dcmread(files[0])
    ds.ClinicalTrialSponsorName, ds.ClinicalTrialSubjectID = "Original Sponsor", "LUNG1-233"
    ds.save_as(files[0], enforce_file_format=True)
    run = make_run(settings, root, dataset=V1)
    plan = run.load("plan.json")
    assert run.meta["status"] == "PLANNED", run.load("plan_errors.json")
    assert plan["case_ids"] == {"P 01/x": "P-01-x"}
    assert {s["patient_id"] for s in plan["series"]} == {"Syn-Mixed_P-01-x", "Syn-Mixed_LUNG1-233"}
    m = prepare(run)
    for inst in m["instances"]:
        out = pydicom.dcmread(run.dir / inst["path"])
        src = pydicom.dcmread(root / inst["source"]["rel"])
        case = src.PatientID
        assert out.PatientID == out.PatientName == f"Syn-Mixed_{naming.case_id(case)}"
        assert (out.ClinicalTrialProtocolID, out.ClinicalTrialProtocolName, out.ClinicalTrialSponsorName,
                out.ClinicalTrialSubjectID) == ("Syn-Mixed", "Synthetic mixed set (test)", "TEST-REPO", case)
        changed = {"PatientID", "PatientName", *naming.TAG_KEYWORDS}
        assert {e.keyword for e in out} - changed == {e.keyword for e in src} - changed       # nothing else added
        assert all(out[e.tag].value == e.value for e in src if e.keyword not in changed)      # nor changed
        assert out.PixelData == src.PixelData and out.SOPInstanceUID == src.SOPInstanceUID
    kept = run.load(HEADER_ORIGINALS)
    assert kept["files"] == {"b/IM000.dcm": {"ClinicalTrialSponsorName": "Original Sponsor"}}   # equal value: not kept
    assert verify_artifacts(run) == []


def test_v1_plan_refuses_bad_names_and_long_ids(settings, tmp_path):
    root = tmp_path / "public" / "SynDicom"
    write_ct_series(root / "a", "C" * 40, n=2)
    run = make_run(settings, root, dataset={**V1, "dataset_name": "NSCLC_Radiomics"})
    errors = json.dumps(run.load("plan_errors.json"), ensure_ascii=False)
    assert run.meta["status"] != "PLANNED" and "'_'" in errors
    run = make_run(settings, root, dataset={**V1, "dataset_name": "A" * 30})
    assert "64자" in json.dumps(run.load("plan_errors.json"), ensure_ascii=False)
    run = make_run(settings, root, dataset={**V1, "source": None})
    assert "dataset.source" in json.dumps(run.load("plan_errors.json"), ensure_ascii=False)


def test_v1_converted_image_and_rtstruct_carry_the_tags(tmp_path, monkeypatch):
    challenge = make_challenge(tmp_path / "public" / "SynChallenge")
    run = analyzed(make_settings(tmp_path, monkeypatch), challenge)
    plan = run.load("plan.json")
    plan["dataset"].update(dataset_name="Syn-Challenge", title="Synthetic challenge (test)", source="TEST-REPO",
                           patient_id_prefix=None)
    plan, errors = validate_plan(plan, run.load("inventory.json"))
    assert errors == []
    run.store_plan(plan, errors, "policy v1.0")
    m = prepare(run, "pilot")
    seen = set()
    for inst in m["instances"]:
        ds = pydicom.dcmread(run.dir / inst["path"])
        case = ds.ClinicalTrialSubjectID
        assert ds.PatientID == ds.PatientName == f"Syn-Challenge_{case}" and case.startswith("case_")
        assert (ds.ClinicalTrialProtocolID, ds.ClinicalTrialSponsorName) == ("Syn-Challenge", "TEST-REPO")
        seen.add(ds.SOPClassUID == RS_CLASS)
    assert seen == {True, False}                                       # both an image and an RTSTRUCT


# --------------------------------------------------------------------------- the registry, the search, the page
def test_registry_aliases_search_and_policy_page(settings, test_db, tmp_path, nas):  # noqa: F811
    base, roots = nas
    settings.db = test_db
    with dbmod.connection(test_db) as conn:
        dbmod.migrate(conn)
        cat.import_list(conn, write_list(tmp_path / "list.xlsx"))
        cat.scan(conn, folders=cat.list_folders(roots))
        entry = dbmod.query(conn, "SELECT entry_id FROM catalog_entries WHERE name='CHAOS-MR'")[0]["entry_id"]
        row = naming.register(conn, "CHAOS-MR", title="Combined Healthy Abdominal Organ Segmentation (MR)",
                              source="Grand Challenge", aliases=["CHAOS", "chaos-mr", "Combined Healthy Organs"],
                              catalog_entry_id=entry, by="test", licence="CC BY-NC-SA 4.0", commercial_use="N")
        assert row["aliases"] == ["CHAOS", "Combined Healthy Organs"]   # the name itself is not its own alias
        assert row["patient_id_form"] == "CHAOS-MR_<원래 케이스 ID>"
        with pytest.raises(ValueError, match="이미 쓰는"):
            naming.register(conn, "Chaos", title="x", source="y")                  # an alias is taken too
        with pytest.raises(ValueError, match="'_'"):
            naming.register(conn, "CHAOS_MR2", title="x", source="y")
        naming.register(conn, "chaos-mr", title="Combined Healthy Abdominal Organ Segmentation (MR) v2",
                        source="Grand Challenge", aliases=["CHAOS"], catalog_entry_id=entry)   # same key: update
        assert naming.get(conn, "CHAOS-MR")["title"].endswith("v2") and len(naming.all_names(conn)) == 1
        assert naming.record_case_ids(conn, "CHAOS-MR", {"P 1": "P-1"}, "run-x") == 1
        rows, *_ = dl.ListCache(settings.runs_dir).get(conn)
    hits, n = dl.find(rows, "combined healthy organs")                 # an alias only the registry knows
    assert hits and hits[0]["reg_name"] == "CHAOS-MR" and hits[0]["pid_form"] == "CHAOS-MR_<원래 케이스 ID>"
    client = TestClient(create_app(settings))
    page = client.get("/policy").text
    assert "데이터셋 이름 · 환자 ID 규칙" in page and "v1.0" in page and "2026-12-07" in page
    assert naming.POLICY_NOTION in page and "<table>" in page and "NSCLC-Radiomics_LUNG1-233" in page
    assert "STMARY" in page and "CHAOS-MR_&lt;원래 케이스 ID&gt;" in page              # codes + the registry
    assert re.search(r'<a href="/policy"[^>]*>정책</a>', client.get("/").text)          # the nav entry
    assert "CHAOS-MR_&lt;원래 케이스 ID&gt;" in client.get("/", params={"q": "chaos"}).text
    assert "CHAOS-MR_&lt;원래 케이스 ID&gt;" in client.get(f"/catalog/{entry}").text
    assert "<script" not in page.split("<article", 1)[1].split("</article>", 1)[0]
