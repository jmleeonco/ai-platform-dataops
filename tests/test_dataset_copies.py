"""Datasets sharing one parent folder stay separate rows once the name registry ties each to its entry; duplicates and
datasets in Central under an earlier ID have a status one can filter by; aliases find them all."""
from dataops import dataset_list as dl
from dataops import dataset_status as dst
from dataops import db as dbmod
from dataops import naming
from test_dataset_actions import _entry
from test_dataset_find import _ds


def _rows(names=(), copies=None):
    entries = [_entry(i, n, "CT", folders=["/nas/Decathlon"], avail="downloaded")
               for i, n in ((14, "Decathlon (Task02_Heart)"), (18, "Decathlon (Task06_Lung)"), (22, "Decathlon (Task10_Colon)"))]
    entries.append(_entry(6, "LiTS", "CT", folders=["/nas/LiTS"], avail="downloaded"))
    for e in entries:
        for m in e["folders"]:
            m["folder"]["name"] = m["folder"]["path"].rsplit("/", 1)[-1]
    ds = [_ds(u, n, n_central=5, n_subjects=k, runs=[{"run_uuid": u, "run_label": u, "input_root": f"/nas/Decathlon/{t}"}])
          for u, n, k, t in (("u-heart", "MSD-Heart", 20, "Task02_Heart"), ("u-colon", "MSD-Colon", 126, "Task10_Colon"))]
    runs = [{"run_id": f"r-{d['dataset_uuid']}", "status": "CENTRAL_SENT", "dataset_uuid": d["dataset_uuid"],
             "input_root": d["runs"][0]["input_root"]} for d in ds]
    return dl.build(entries, ds, [], runs=runs, input_roots=("/nas",), names=list(names), copies=copies)


def _name(name, entry, uuid=None, aliases=(), central=None):
    return {"name": name, "catalog_entry_id": entry, "dataset_uuid": uuid, "aliases": list(aliases), "origin": "public",
            "central_patient_id": central}


NAMES = [_name("MSD-Colon", 22, "u-colon", ["Task10_Colon"]), _name("MSD-Heart", 14, "u-heart", ["Left Atrium (MSD)"]),
         _name("MSD-Lung", 18, None, ["lung_001", "MSD Task06"], "lung_NNN")]
COPIES = {6: {"catalog_entry_id": 6, "held_by": "MSD-Liver", "evidence": "4 of 4"}}


def test_the_registry_beats_the_parent_folder():
    assert len(_rows()) == 2                                       # without it one folder made them one row
    rows = _rows(NAMES, COPIES)
    by = {r["entry_id"]: r for r in rows}
    assert len(rows) == 4
    assert [by[i]["reg"]["name"] for i in (14, 18, 22)] == ["MSD-Heart", "MSD-Lung", "MSD-Colon"]
    assert [len(by[i]["runs"]) for i in (14, 18, 22)] == [1, 0, 1]
    assert by[14]["status"]["detail"].startswith("20 cases") and by[22]["status"]["detail"].startswith("126 cases")


def test_old_central_ids_and_duplicates_have_a_status():
    by = {r["entry_id"]: r for r in _rows(NAMES, COPIES)}
    assert by[18]["status"]["key"] == "central" and "lung_NNN" in by[18]["status"]["detail"]
    assert by[6]["status"]["key"] == "duplicate" and "MSD-Liver" in by[6]["status"]["detail"]
    assert by[6]["status"]["next_url"] is None and dst.stage(by[6]) == "duplicate"        # no 'start the analysis'
    assert set(dst.STATUSES) == set(dst.STATUS_KO) == set(dst.STATUS_CLASS) == set(dst.FURTHEST) == set(dst.STAGE)


def test_aliases_find_the_right_row():
    rows = _rows(NAMES, COPIES)
    for q, entry in (("lung_001", 18), ("msd task06", 18), ("left atrium", 14), ("Task10_Colon", 22)):
        assert [r["entry_id"] for r in rows if dst.matches(r, q)][:1] == [entry], q


def test_register_and_copies_in_the_db(test_db):
    with dbmod.connection(test_db) as conn:
        dbmod.migrate(conn)
        naming.register(conn, "MSD-Lung", title="Lung", source="MSD", aliases=["lung_001"], central_patient_id="lung_NNN")
        assert naming.get(conn, "MSD-Lung")["central_patient_id"] == "lung_NNN"
        naming.record_copy(conn, 6, "MSD-Liver", "4 of 4 the same", "test")
        naming.record_copy(conn, 6, "MSD-Liver", "again", "test")
        assert naming.copies(conn)[6]["evidence"] == "again" and len(naming.copies(conn)) == 1
