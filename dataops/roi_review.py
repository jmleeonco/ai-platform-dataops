"""A-DO-ROIQ (U325): a person's review of each ROI of a dataset, and the automatic numbers that help it.

"Datasets hold many ROIs; some are usable, some are consistently poor and hard to use — a field to store and show
that, entered by a person later."

Review   roi_reviews (one row per dataset x ROI name as stored in the RTSTRUCTs, once someone reviewed it; no row =
         not reviewed): status not_reviewed / usable / caution / not_usable, reason, standard name (our ROI name it
         corresponds to, free text for now), reviewed_by, reviewed_at. Every change is a row of roi_review_history
         (who, when, old -> new). The dataset is its dataset_uuid: the management DB dataset, or before registration
         the intake run's dataset_uuid, which registration keeps — a review made at the pilot stays with the dataset.
         A per-case exception table can be added later keyed on (dataset_uuid, roi_name, subject); this one does not
         change for it.
Numbers  computed, never judged, and never setting a status. Cases that have the ROI / all cases come from what the
         DB (or the intake plan) already holds, on page load. Empty contours, volume (ml) and slice-count spread need
         every structure set read, so they come from a background job (`roistats`, one dataset at a time) and are
         "not computed yet" until it ran: the RTSTRUCT files of our intake runs (or the label maps our RTSTRUCTs were
         made from), and the files of the /mnt/deploy bundles (read only). Series copied from the existing DB or found
         on Central have no file here: counted as missing.
"""
from __future__ import annotations

import json
import os
import re
import statistics
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from . import nfs
from .db import query
from .runs import Run, RunError, list_runs

STATUSES = ("not_reviewed", "usable", "caution", "not_usable")
STATUS_KO = {"not_reviewed": "미검토", "usable": "사용 가능", "caution": "주의", "not_usable": "사용 불가"}
STATUS_CLS = {"not_reviewed": "rq-none", "usable": "rq-ok", "caution": "rq-warn", "not_usable": "rq-bad"}
FILTERS = {"usable": "사용 가능 ROI만", "hide_not_usable": "사용 불가 ROI 숨김"}
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
MAX_NAME, MAX_REASON, MAX_BULK = 255, 4000, 2000
DEPLOY_ROOT = Path("/mnt/deploy/data")


class ReviewError(Exception):
    pass


# --------------------------------------------------------------------------- reviews
def _marks(xs) -> str:
    return ",".join(["%s"] * len(xs))


def reviews(conn, uuids) -> dict[str, dict]:
    """{roi name: review row} over the dataset's uuids (one row per ROI; the latest review wins)."""
    uuids = [u for u in dict.fromkeys(uuids) if u]
    if not uuids:
        return {}
    out: dict[str, dict] = {}
    for r in query(conn, f"SELECT * FROM roi_reviews WHERE dataset_uuid IN ({_marks(uuids)})"
                         " ORDER BY reviewed_at, dataset_uuid", uuids):
        out[r["roi_name"]] = r
    return out


def all_reviews(conn) -> dict[str, dict[str, str]]:
    """{dataset_uuid: {roi name: status}} — the list filters read every review at once (one small table)."""
    out: dict[str, dict[str, str]] = defaultdict(dict)
    try:
        for r in query(conn, "SELECT dataset_uuid, roi_name, status FROM roi_reviews"):
            out[r["dataset_uuid"]][r["roi_name"]] = r["status"]
    except Exception:  # noqa: BLE001 - before migration 0014
        return {}
    return dict(out)


def set_reviews(conn, dataset_uuid: str, roi_names, by: str, status: str | None = None, reason: str | None = None,
                standard_name: str | None = None) -> list[str]:
    """Set the review of one ROI (all three fields) or of several (bulk: a None field is kept as it is). Every change
    becomes a history row; an unchanged ROI is skipped. Returns the ROI names that changed."""
    if not UUID_RE.fullmatch(dataset_uuid or ""):
        raise ReviewError("데이터셋 UUID가 잘못되었습니다")
    by = (by or "").strip()
    if not by:
        raise ReviewError("누가 검토했는지 적어 주세요")
    names = [n for n in dict.fromkeys((n or "").strip() for n in roi_names) if n]
    if not names:
        raise ReviewError("ROI를 고르세요")
    if len(names) > MAX_BULK or any(len(n) > MAX_NAME for n in names):
        raise ReviewError("ROI 이름이 너무 많거나 깁니다")
    if status is not None and status not in STATUSES:
        raise ReviewError(f"상태는 {', '.join(STATUSES)} 중 하나")
    if status is None and reason is None and standard_name is None:
        raise ReviewError("바꿀 값이 없습니다")
    reason = None if reason is None else (reason.strip()[:MAX_REASON] or "")
    standard_name = None if standard_name is None else (standard_name.strip()[:MAX_NAME] or "")
    changed = []
    with conn.cursor() as cur:
        cur.execute(f"SELECT * FROM roi_reviews WHERE dataset_uuid=%s AND roi_name IN ({_marks(names)}) FOR UPDATE",
                    [dataset_uuid, *names])
        old = {r["roi_name"]: r for r in cur.fetchall()}
        for name in names:
            o = old.get(name) or {}
            o_status, o_reason, o_std = o.get("status"), o.get("reason"), o.get("standard_name")
            n_status = status if status is not None else (o_status or "not_reviewed")
            n_reason = (reason or None) if reason is not None else o_reason
            n_std = (standard_name or None) if standard_name is not None else o_std
            if o and (n_status, n_reason, n_std) == (o_status, o_reason, o_std):
                continue
            if not o and n_status == "not_reviewed" and not n_reason and not n_std:
                continue                                        # nothing to record: absence already says so
            cur.execute("INSERT INTO roi_reviews (dataset_uuid, roi_name, status, reason, standard_name, reviewed_by)"
                        " VALUES (%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE status=VALUES(status),"
                        " reason=VALUES(reason), standard_name=VALUES(standard_name),"
                        " reviewed_by=VALUES(reviewed_by), reviewed_at=CURRENT_TIMESTAMP",
                        (dataset_uuid, name, n_status, n_reason, n_std, by[:128]))
            cur.execute("INSERT INTO roi_review_history (dataset_uuid, roi_name, old_status, new_status, old_reason,"
                        " new_reason, old_standard_name, new_standard_name, changed_by)"
                        " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        (dataset_uuid, name, o_status, n_status, o_reason, n_reason, o_std, n_std, by[:128]))
            changed.append(name)
    conn.commit()
    return changed


def history(conn, uuids, roi_name: str, limit: int = 200) -> list[dict]:
    uuids = [u for u in dict.fromkeys(uuids) if u]
    if not uuids:
        return []
    return query(conn, f"SELECT * FROM roi_review_history WHERE dataset_uuid IN ({_marks(uuids)}) AND roi_name=%s"
                       " ORDER BY history_id DESC LIMIT %s", [*uuids, roi_name, limit])


# --------------------------------------------------------------------------- automatic numbers: read
def stats(conn, uuids) -> tuple[dict[str, dict], dict | None]:
    """({roi name: numbers}, the latest computation of the dataset or None = not computed yet)."""
    uuids = [u for u in dict.fromkeys(uuids) if u]
    if not uuids:
        return {}, None
    try:
        runs = query(conn, f"SELECT * FROM roi_stat_runs WHERE dataset_uuid IN ({_marks(uuids)})"
                           " ORDER BY started_at DESC", uuids)
        rows = query(conn, f"SELECT * FROM roi_stats WHERE dataset_uuid IN ({_marks(uuids)})", uuids)
    except Exception:  # noqa: BLE001 - before migration 0014
        return {}, None
    return {r["roi_name"]: r for r in rows}, (runs[0] if runs else None)


# --------------------------------------------------------------------------- automatic numbers: compute
def _shoelace(pts: np.ndarray) -> float:
    x, y = pts[:, 0], pts[:, 1]
    return 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))


def read_rtstruct(path) -> dict[str, dict]:
    """{ROI name: {empty, slices, volume_ml}} of one structure set. Volume = contour areas x the slice spacing of the
    structure set (axial contours; an approximation, holes not subtracted)."""
    import pydicom
    ds = pydicom.dcmread(str(path), force=True)
    names = {int(r.ROINumber): str(r.get("ROIName", "") or "") for r in ds.get("StructureSetROISequence", [])
             if "ROINumber" in r}
    per: dict[int, dict[float, float]] = {n: {} for n in names}
    zs_all = set()
    for rc in ds.get("ROIContourSequence", []):
        num = int(rc.get("ReferencedROINumber", -1))
        slices = per.setdefault(num, {})
        for c in rc.get("ContourSequence", []) or []:
            data = c.get("ContourData")
            if not data or len(data) < 3:
                continue
            pts = np.asarray([float(v) for v in data], dtype=float).reshape(-1, 3)
            z = round(float(pts[0, 2]), 2)
            zs_all.add(z)
            area = _shoelace(pts) if str(c.get("ContourGeometricType", "CLOSED_PLANAR")) == "CLOSED_PLANAR" \
                and len(pts) >= 3 else 0.0
            slices[z] = slices.get(z, 0.0) + area
    zs = sorted(zs_all)
    gaps = [b - a for a, b in zip(zs, zs[1:]) if b - a > 1e-3]
    spacing = statistics.median(gaps) if gaps else None
    out = {}
    for num, name in names.items():
        sl = per.get(num) or {}
        if not name:
            continue
        out[name] = {"empty": not sl, "slices": len(sl),
                     "volume_ml": (sum(sl.values()) * spacing / 1000.0) if sl and spacing else None}
    return out


def read_label(path, label_names: dict) -> dict[str, dict]:
    """{ROI name: {empty, slices, volume_ml}} from a label map (the file our RTSTRUCT was converted from): voxels x
    voxel volume, slices along the axis nearest to head-feet. A label absent from the case is not in the result
    (the converter writes no ROI for it either)."""
    import nibabel as nib
    img = nib.load(str(path))
    data = np.asarray(img.dataobj)
    if data.ndim > 3:
        data = data[..., 0]
    data = data.astype(np.int64, copy=False)
    voxel_ml = float(np.prod(img.header.get_zooms()[:3])) / 1000.0
    codes = nib.aff2axcodes(img.affine)
    axis = next((i for i, c in enumerate(codes) if c in ("S", "I")), 2)
    counts = np.bincount(data[data > 0].ravel()) if (data > 0).any() else np.zeros(1, dtype=np.int64)
    moved = np.moveaxis(data, axis, 0)
    present = defaultdict(int)
    for k in range(moved.shape[0]):
        for v in np.unique(moved[k]):
            if v > 0:
                present[int(v)] += 1
    out = {}
    for value, name in (label_names or {}).items():
        try:
            v = int(value)
        except (TypeError, ValueError):
            continue
        n = int(counts[v]) if v < len(counts) else 0
        if n:
            out[str(name)] = {"empty": False, "slices": present.get(v, 0), "volume_ml": n * voxel_ml}
    return out


def _deploy_file(dirpath: Path, series_uid: str, cache: dict) -> Path | None:
    """The file of an RTSTRUCT series in a deploy bundle folder (headers only, one listing per folder)."""
    import pydicom
    key = str(dirpath)
    if key not in cache:
        found = {}
        try:
            names = sorted(os.listdir(dirpath))
        except OSError:
            names = []
        for n in names:
            p = dirpath / n
            try:
                ds = pydicom.dcmread(str(p), stop_before_pixels=True, specific_tags=["SeriesInstanceUID", "Modality"])
            except Exception:  # noqa: BLE001 - not DICOM
                continue
            if str(ds.get("Modality", "")) == "RTSTRUCT":
                found.setdefault(str(ds.get("SeriesInstanceUID", "")), p)
        cache[key] = found
    return cache[key].get(series_uid)


def targets(settings, conn, dataset_uuid: str) -> tuple[list[dict], int, str]:
    """What to read for the dataset: [{kind: dicom|label|deploy, path, labels, series_uid}], how many structure sets
    have no file here, and where they came from."""
    try:                                    # the runs registered under this dataset (a run's own uuid may differ)
        labels = {r["run_label"] for r in query(conn, "SELECT run_label FROM ingest_runs WHERE dataset_uuid=%s",
                                                (dataset_uuid,))}
    except Exception:  # noqa: BLE001
        labels = set()
    runs = [r for r in list_runs(settings.runs_dir) if r.get("dataset_uuid") == dataset_uuid or r["run_id"] in labels]
    runs.sort(key=lambda r: (r.get("status") != "CENTRAL_SENT", r["run_id"]), reverse=False)
    for meta in runs:
        try:
            run = Run(settings.runs_dir, meta["run_id"])
        except RunError:
            continue
        plan = run.load("plan.json") or {}
        ser = [s for s in plan.get("series") or [] if s.get("modality") == "RTSTRUCT" and not s.get("excluded")
               and s.get("sources") and not (s.get("conversion") or {}).get("seg")]     # a SEG source is not read here
        if not ser:
            continue
        root = Path(meta.get("input_root") or "")
        out = [{"kind": "label" if s.get("kind") == "rtstruct" else "dicom", "path": root / s["sources"][0],
                "labels": (s.get("conversion") or {}).get("label_names") or {}, "series_uid": s.get("series_uid")}
               for s in ser]
        return out, 0, f"입수 실행 {run.id}의 원본 폴더"
    rows = query(conn, "SELECT se.series_uid, se.source_kind, se.metadata_json FROM dataset_series m"
                       " JOIN series se ON se.series_uid=m.series_uid WHERE m.dataset_uuid=%s"
                       " AND se.modality='RTSTRUCT'", (dataset_uuid,))
    out, missing = [], 0
    for r in rows:
        try:
            md = json.loads(r["metadata_json"] or "{}")
        except ValueError:
            md = {}
        dep = md.get("deploy") if isinstance(md, dict) else None
        if r["source_kind"] == "deploy" and isinstance(dep, dict) and dep.get("bundle") and dep.get("dir"):
            out.append({"kind": "deploy", "path": DEPLOY_ROOT / dep["bundle"] / dep["dir"], "labels": {},
                        "series_uid": r["series_uid"]})
        else:
            missing += 1
    return out, missing, "배포 묶음 폴더 (/mnt/deploy, 읽기만)" if out else "파일 없음"


def _read_one(t: dict, cache: dict):
    try:
        if t["kind"] == "label":
            return read_label(nfs.readable(t["path"]), t["labels"])
        if t["kind"] == "deploy":
            p = _deploy_file(Path(t["path"]), t["series_uid"], cache)
            return read_rtstruct(p) if p else None
        return read_rtstruct(nfs.readable(t["path"]))
    except Exception:  # noqa: BLE001 - one unreadable file is counted, not fatal
        return None


def aggregate(results: list[dict]) -> dict[str, dict]:
    per: dict[str, dict] = defaultdict(lambda: {"n_read": 0, "n_empty": 0, "vol": [], "sl": []})
    for res in results:
        for name, v in res.items():
            e = per[name]
            e["n_read"] += 1
            if v["empty"]:
                e["n_empty"] += 1
                continue
            e["sl"].append(v["slices"])
            if v["volume_ml"] is not None:
                e["vol"].append(v["volume_ml"])
    out = {}
    for name, e in per.items():
        vol, sl = e["vol"], e["sl"]
        out[name] = {"n_read": e["n_read"], "n_empty": e["n_empty"],
                     "volume_ml_median": statistics.median(vol) if vol else None,
                     "volume_ml_min": min(vol) if vol else None, "volume_ml_max": max(vol) if vol else None,
                     "slices_median": statistics.median(sl) if sl else None,
                     "slices_min": min(sl) if sl else None, "slices_max": max(sl) if sl else None}
    return out


def compute(settings, conn, dataset_uuid: str, log=print, job_id: str | None = None, workers: int = 8) -> dict:
    """Read every structure set of the dataset we can reach and store the numbers (the background job)."""
    if not UUID_RE.fullmatch(dataset_uuid or ""):
        raise ReviewError("데이터셋 UUID가 잘못되었습니다")
    with conn.cursor() as cur:
        cur.execute("INSERT INTO roi_stat_runs (dataset_uuid, state, job_id) VALUES (%s,'running',%s)"
                    " ON DUPLICATE KEY UPDATE state='running', job_id=VALUES(job_id), files_read=0, files_missing=0,"
                    " note=NULL, started_at=CURRENT_TIMESTAMP, finished_at=NULL", (dataset_uuid, job_id))
    conn.commit()
    try:
        todo, missing, where = targets(settings, conn, dataset_uuid)
        log(f"구조 세트 {len(todo):,}개 읽기 ({where}); 파일 없음 {missing:,}개")
        cache: dict = {}
        results, failed = [], 0
        with ThreadPoolExecutor(workers) as pool:
            for i, res in enumerate(pool.map(lambda t: _read_one(t, cache), todo), 1):
                if res is None:
                    failed += 1
                else:
                    results.append(res)
                if i % 100 == 0:
                    log(f"  {i:,}/{len(todo):,}")
        agg = aggregate(results)
        note = f"{where}; 읽음 {len(results):,} · 읽지 못함 {failed:,} · 파일 없음 {missing:,}"
        with conn.cursor() as cur:
            cur.execute("DELETE FROM roi_stats WHERE dataset_uuid=%s", (dataset_uuid,))
            for name, v in agg.items():
                if len(name) > MAX_NAME:
                    continue
                cur.execute("INSERT INTO roi_stats (dataset_uuid, roi_name, n_read, n_empty, volume_ml_median,"
                            " volume_ml_min, volume_ml_max, slices_median, slices_min, slices_max)"
                            " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                            (dataset_uuid, name, v["n_read"], v["n_empty"], v["volume_ml_median"], v["volume_ml_min"],
                             v["volume_ml_max"], v["slices_median"], v["slices_min"], v["slices_max"]))
            cur.execute("UPDATE roi_stat_runs SET state='done', files_read=%s, files_missing=%s, note=%s,"
                        " finished_at=CURRENT_TIMESTAMP WHERE dataset_uuid=%s",
                        (len(results), missing + failed, note, dataset_uuid))
        conn.commit()
        log(note)
        return {"dataset_uuid": dataset_uuid, "rois": len(agg), "read": len(results), "missing": missing,
                "failed": failed}
    except Exception as e:
        conn.rollback()
        with conn.cursor() as cur:
            cur.execute("UPDATE roi_stat_runs SET state='failed', note=%s, finished_at=CURRENT_TIMESTAMP"
                        " WHERE dataset_uuid=%s", (f"{type(e).__name__}: {e}"[:2000], dataset_uuid))
        conn.commit()
        raise


# --------------------------------------------------------------------------- the table of a dataset
def table(case_counts: list[tuple[str, int]], total_cases: int, revs: dict, nums: dict) -> list[dict]:
    """One row per ROI: name, cases with it / all, the automatic numbers (or None), the review (or not reviewed).
    ROIs only known from a review (renamed away since) are kept at the end."""
    rows = []
    seen = set()
    for name, n in case_counts:
        seen.add(name)
        rows.append(_row(name, n, total_cases, revs.get(name), nums.get(name)))
    for name in sorted(set(revs) - seen):
        rows.append(_row(name, 0, total_cases, revs[name], nums.get(name)))
    return rows


def _row(name, n, total, rev, num) -> dict:
    status = (rev or {}).get("status") or "not_reviewed"
    return {"name": name, "cases": n, "total": total, "num": num, "status": status,
            "status_ko": STATUS_KO[status], "cls": STATUS_CLS[status], "reason": (rev or {}).get("reason"),
            "standard_name": (rev or {}).get("standard_name"), "by": (rev or {}).get("reviewed_by"),
            "at": (rev or {}).get("reviewed_at")}


def summary(statuses) -> dict[str, int]:
    """{status: count} over reviewed ROIs (not_reviewed rows left out)."""
    out: dict[str, int] = {}
    for s in statuses:
        if s != "not_reviewed":
            out[s] = out.get(s, 0) + 1
    return out


def keep(statuses: dict[str, str], how: str, names=None) -> bool:
    """The list filter for one dataset. statuses: {ROI name: status} of its reviews; names: the ROI names of the
    dataset the search asked about (None = the search named no ROI).
    usable: some asked ROI (any ROI when none was asked) is marked usable.
    hide_not_usable: drop the dataset when every asked ROI it has is marked not usable; without an asked ROI it
    drops nothing (one bad ROI does not make a dataset bad)."""
    if how == "usable":
        return any(v == "usable" for k, v in statuses.items() if names is None or k in names)
    if how == "hide_not_usable" and names:
        return not all(statuses.get(k) == "not_usable" for k in names)
    return True


# --------------------------------------------------------------------------- the dataset list and the ROI search
def row_uuids(row: dict) -> list[str]:
    """Every dataset_uuid of a dataset-list row: its registered datasets and its intake runs."""
    us = [d["dataset_uuid"] for d in row.get("datasets") or []] + [r.get("dataset_uuid") for r in row.get("runs") or []]
    return [u for u in dict.fromkeys(us) if u]


def roi_names_matching(conn, q: str) -> dict[str, set[str]]:
    """{dataset_uuid: ROI names of its RTSTRUCTs containing q} (case-insensitive, as /search reads them)."""
    q = (q or "").strip()
    if len(q) < 2:
        return {}
    out: dict[str, set[str]] = defaultdict(set)
    for r in query(conn, "SELECT m.dataset_uuid, se.roi_names FROM dataset_series m JOIN series se"
                         " ON se.series_uid=m.series_uid WHERE se.modality='RTSTRUCT' AND se.roi_names LIKE %s",
                   (f"%{q}%",)):
        try:
            names = json.loads(r["roi_names"])
        except ValueError:
            names = [r["roi_names"]]
        for n in names if isinstance(names, list) else [names]:
            if q.lower() in str(n).lower():
                out[r["dataset_uuid"]].add(str(n))
    return dict(out)


def list_marks(conn, rows: list[dict], q: str = "", hits: dict | None = None) -> dict[str, dict]:
    """{row key: {statuses: {ROI: status}, summary: {status: n}, asked: {ROI: status} | None}} for the rows that
    have a review or (with a search naming an ROI) an ROI matching it."""
    revs = all_reviews(conn)
    hits = (roi_names_matching(conn, q) if q else {}) if hits is None else hits
    ql = (q or "").strip().lower()
    out = {}
    for r in rows:
        us = row_uuids(r)
        st: dict[str, str] = {}
        for u in us:
            st.update(revs.get(u, {}))
        asked = set()
        for u in us:
            asked |= hits.get(u, set())
        if ql and len(ql) >= 2:
            asked |= {n for n in st if ql in n.lower()}
        if st or asked:
            out[r["key"]] = {"statuses": st, "summary": summary(st.values()),
                             "asked": {n: st.get(n, "not_reviewed") for n in sorted(asked)} if asked else None}
    return out


def search_rows(conn, rows: list[dict], params: dict, q: str, apply_filters) -> tuple[list[dict], dict, dict]:
    """The dataset list's search + facets, with datasets whose RTSTRUCTs hold an ROI named like the search found
    too, then the ROI review filter (params["roiq"]). Returns (rows, facet counts, marks for the chips)."""
    hits = roi_names_matching(conn, q) if q else {}
    shown, counts = apply_filters(rows, params, q, also=(lambda r: any(u in hits for u in row_uuids(r))) if hits
                                  else None)
    marks = list_marks(conn, shown, q, hits)
    return filter_rows(shown, marks, (params.get("roiq") or [""])[0]), counts, marks


def filter_rows(rows: list[dict], marks: dict, how: str) -> list[dict]:
    if how not in FILTERS:
        return rows
    out = []
    for r in rows:
        m = marks.get(r["key"]) or {}
        names = list(m["asked"]) if m.get("asked") else None
        if keep(m.get("statuses") or {}, how, names):
            out.append(r)
    return out
