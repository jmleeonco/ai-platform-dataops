"""The dataset-centred 데이터 열람 tab (A-DO-FIND CHANGE, U320 as corrected 2026-12-08): "데이터셋명 검색하면 데이터셋명에다가
메타데이터, 헤더, 추가된 정보들을 쉽게 열람할 수 있는거야".

/tables            one search box (name, alias, old prefix, TCIA collection; suggestions as you type) and the plain list
                   of the datasets we hold data of (name, modality, body part, cases, series, licence).
/tables/ds/<key>   ONE dataset page, readable without knowing a table: (a) 메타데이터 — every field we hold as a
                   labelled sheet, '—' where we hold nothing; (b) 헤더 — the DICOM header as stored for a chosen series
                   (searchable tag / name / value) and the values that vary or are constant across the series;
                   (c) 추가된 정보 — what the platform wrote or changed relative to the provider's files; (d) 케이스 — the
                   case list with a filter, a case opening its series and their headers in place.
/tables/raw        the former raw table page (A-DO-TABS), linked once at the bottom as 원본 테이블 (고급).

A dataset is a row of the one dataset list (`dataset_list`, key e<entry> / d<uuid> / f<folder>): its catalogue
entries, its registered datasets in the management DB and its intake runs. Headers come from the run folders (the
frozen files, or `purged_headers.json` once images were purged — retention.header) and otherwise from what the
management DB stores. Read only; the pseudonymisation map DB is never read (de-identification shows on / off only).
"""
from __future__ import annotations

import collections
import functools
import json
import re
from pathlib import Path
from urllib.parse import urlencode

from fastapi import HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from .. import dataset_list as dl
from .. import dataset_status as dst
from .. import db as dbmod
from .. import naming, retention
from .. import roi_review as rr
from ..jobs import active_dataset_job, submit_dataset
from ..runs import Run, RunError
from .actions import checked_form
from .catalog import SOURCE_KINDS, roi_list
from .prefix import url

KEY_RE = re.compile(r"[edf][0-9A-Za-z-]{1,40}")
CASE_LIMIT = 1000                     # case rows rendered; a filter narrows beyond that
SUMMARY_KEYS = ("Modality", "Manufacturer", "ManufacturerModelName", "SliceThickness", "PixelSpacing", "KVP",
                "StudyDescription", "SeriesDescription", "BodyPartExamined", "ConvolutionKernel",
                "MagneticFieldStrength", "ContrastBolusAgent", "Rows", "Columns", "PhotometricInterpretation")
NIFTI_KEYS = ("shape_xyz", "spacing_mm", "axcodes", "dtype")
DB_SUMMARY = (("Modality", "se.modality"), ("Manufacturer", "se.manufacturer"),
              ("SliceThickness", "se.slice_thickness"), ("PixelSpacing", "se.pixel_spacing"),
              ("SeriesDescription", "se.description"), ("BodyPartExamined", "se.body_part_examined"),
              ("MagneticFieldStrength", "se.magnetic_field_strength"), ("ContrastBolusAgent", "se.contrast_bolus_agent"),
              ("StudyDescription", "st.description"))
SKIP_TAGS = {0x7FE00010, 0x7FE00008, 0x7FE00009}          # pixel data
BINARY_VR = {"OB", "OW", "OF", "OD", "OL", "OV", "UN"}
DASH = "—"


def has_data(row: dict) -> bool:
    return bool(row["datasets"] or row.get("runs"))


def _v(x):
    """A value for the sheet: None / '' / [] -> None (shown as '—')."""
    if x is None:
        return None
    if isinstance(x, (list, tuple, set)):
        x = ", ".join(str(i) for i in x if i not in (None, ""))
    x = str(x).strip()
    return x or None


# --------------------------------------------------------------------------- one run, read once per version
@functools.lru_cache(maxsize=32)
def _run_info(run_dir: str, stamp: tuple) -> dict:
    run = Run(Path(run_dir).parent, Path(run_dir).name)
    plan = run.load("plan.json") or {}
    meta = run.meta
    series = [s for s in plan.get("series") or [] if not s.get("excluded")]
    frozen = {}                                       # series uid -> (scope, first file of the series)
    for scope, name in (("full", "manifest.json"), ("pilot", "manifest-pilot.json")):
        for inst in (run.load(name) or {}).get("instances") or []:
            frozen.setdefault(inst.get("series_uid"), (scope, inst["path"]))
    return {"id": run.id, "dir": run_dir, "plan": plan, "meta": meta, "series": series, "frozen": frozen,
            "dataset": plan.get("dataset") or {}, "pilot": (plan.get("pilot") or {}).get("subjects") or [],
            "originals": run.load("header_originals.json") or {}}


def run_info(runs_dir: Path, run_id: str) -> dict | None:
    d = Path(runs_dir) / run_id
    stamp = tuple((n, (d / n).stat().st_mtime_ns if (d / n).exists() else 0)
                  for n in ("run.json", "plan.json", "manifest.json", "manifest-pilot.json", "header_originals.json"))
    if not (d / "run.json").exists():
        return None
    return _run_info(str(d), stamp)


def case_of(s: dict) -> str:
    return s.get("case_original") or (s.get("source_ids") or {}).get("patient_id") or s.get("subject_key") or ""


# --------------------------------------------------------------------------- header
def _frozen_values(info) -> tuple | None:
    """(series count, {keyword: [value per series]}) from the headers kept of the run's frozen files."""
    from pydicom.datadict import tag_for_keyword
    path = Path(info["dir"]) / retention.PURGED_HEADERS
    try:
        files = retention._kept_headers(str(path), path.stat().st_mtime_ns)
    except OSError:
        return None
    if not files:
        return None
    tags = {k: f"{tag_for_keyword(k):08X}" for k in SUMMARY_KEYS if tag_for_keyword(k)}
    values = {k: [] for k in tags}
    for js in files.values():
        for k, t in tags.items():
            el = js.get(t)
            if el is not None:
                v = el.get("Value") or [""]
                values[k].append("\\".join(str(x) for x in v))
    return len(files), values


def header_rows(ds, depth: int = 0, limit: int = 2000) -> list[dict]:
    """tag / name / VR / value of a pydicom Dataset; pixel data and private binary skipped, sequences one level in."""
    out = []
    for el in ds:
        if el.tag in SKIP_TAGS or (el.tag.is_private and el.VR in BINARY_VR):
            continue
        tag = f"({el.tag.group:04X},{el.tag.element:04X})"
        name = el.keyword or (el.name if el.tag.is_private else "") or ""
        if el.VR == "SQ":
            out.append({"tag": tag, "name": name, "vr": "SQ", "value": f"[{len(el.value)}개 항목]", "depth": depth})
            if depth < 2:
                for i, item in enumerate(el.value[:5]):
                    out.append({"tag": "", "name": f"항목 {i + 1}", "vr": "", "value": "", "depth": depth + 1})
                    out += header_rows(item, depth + 1, limit)
            continue
        if el.VR in BINARY_VR:
            value = f"[이진 {len(el.value or b'')} bytes]"
        else:
            v = el.value
            value = "\\".join(str(x) for x in v) if isinstance(v, (list, tuple)) or type(v).__name__ == "MultiValue" \
                else str(v if v is not None else "")
        out.append({"tag": tag, "name": name, "vr": el.VR, "value": value if len(value) <= 400 else value[:400] + " …",
                    "depth": depth})
        if len(out) >= limit:
            break
    return out


def summarize(values: dict[str, list]) -> list[dict]:
    """Per header key: constant (one value) or the value counts."""
    out = []
    for k, vals in values.items():
        c = collections.Counter("" if v in (None, "") else str(v) for v in vals)
        if not c or set(c) == {""}:
            continue
        top = c.most_common(6)
        out.append({"key": k, "constant": len(c) == 1, "n_values": len(c), "n": sum(c.values()),
                    "top": [(v or DASH, n) for v, n in top], "more": max(0, len(c) - 6)})
    return out


# --------------------------------------------------------------------------- the page
def register_dataset_view(app, settings, page, db_conn, lists):
    runs_dir = settings.runs_dir

    def open_db():
        conn, err = db_conn()
        if conn is None:
            raise HTTPException(503, err)
        return conn

    def row_of(conn, key: str) -> dict:
        if not KEY_RE.fullmatch(key):
            raise HTTPException(404)
        row = next((r for r in lists.get(conn)[0] if r.get("key") == key), None)
        if row is None:
            raise HTTPException(404)
        return row

    def ds_href(row) -> str:
        return url(f"/tables/ds/{row['key']}")

    def list_item(row: dict, run_counts: dict) -> dict:
        n_cases, n_series = row["n_subjects"], row["n_series"]
        if not row["datasets"] and row.get("runs"):
            info = [run_counts.get(r["run_id"]) for r in row["runs"]]
            info = [i for i in info if i]
            if info:
                n_cases = max(i["cases"] for i in info)
                n_series = max(i["series"] for i in info)
        return {"key": row["key"], "name": row["name"], "href": ds_href(row),
                "modality": ", ".join(row["tags"].get("modality") or []),
                "body": ", ".join(row["tags"].get("body") or []), "cases": n_cases or None,
                "series": n_series or None, "licence": row["eff"]["licence"], "stage": dst.STAGE_KO[dst.stage(row)],
                "reg": (row.get("reg") or {}).get("name")}

    def run_counts_of(rows) -> dict:
        out = {}
        for row in rows:
            for r in row.get("runs") or []:
                info = run_info(runs_dir, r["run_id"])
                if info and r["run_id"] not in out:
                    out[r["run_id"]] = {"cases": len({s.get("subject_key") for s in info["series"]}),
                                        "series": len(info["series"])}
        return out

    # ------------------------------------------------------------------ the tab
    @app.get("/tables", response_class=HTMLResponse)
    def tables(request: Request, q: str = ""):
        qp = request.query_params
        if qp.get("t") or qp.get("adv") == "1" or qp.get("legacy") == "1":     # A-DO-TABS deep links
            frag = "#legacy" if qp.get("legacy") == "1" else ""
            return RedirectResponse(url("/tables/raw?") + urlencode(list(qp.multi_items())) + frag, status_code=307)
        q = q.strip()[:200]
        conn, err = db_conn()
        if conn is None:
            return page(request, "tables.html", q=q, items=[], n=0, n_data=0, db_error=err)
        try:
            rows = lists.get(conn)[0]
        finally:
            conn.close()
        if q:
            hits = sorted((r for r in rows if dst.matches(r, q)), key=lambda r: (not has_data(r), dst.rank(r, q)))
        else:
            hits = sorted((r for r in rows if has_data(r)), key=lambda r: r["name"].lower())
        counts = run_counts_of(hits)
        items = [list_item(r, counts) for r in hits[:500]]
        return page(request, "tables.html", q=q, items=items, n=len(hits), n_data=sum(1 for r in rows if has_data(r)))

    @app.get("/tables/find.json")
    def tables_find(q: str = ""):
        q = q.strip()[:200]
        if len(q) < 2:
            return {"q": q, "items": []}
        conn = open_db()
        try:
            rows = lists.get(conn)[0]
        finally:
            conn.close()
        hits = sorted((r for r in rows if dst.matches(r, q)), key=lambda r: (not has_data(r), dst.rank(r, q)))
        return {"q": q, "n": len(hits), "items": [
            {"name": r["name"], "href": ds_href(r), "sub": " · ".join(x for x in (
                ", ".join(r["tags"].get("modality") or []), dst.STAGE_KO[dst.stage(r)],
                (r.get("reg") or {}).get("name")) if x)} for r in hits[:10]]}

    # ------------------------------------------------------------------ one dataset
    def build(conn, row: dict, series_pick: str | None) -> dict:
        uuids = [d["dataset_uuid"] for d in row["datasets"]]
        infos = [i for i in (run_info(runs_dir, r["run_id"]) for r in row.get("runs") or []) if i]
        infos.sort(key=lambda i: (i["meta"].get("status") != "CENTRAL_SENT", not i["frozen"], i["id"]), reverse=False)
        reg = row.get("reg") or _registry(conn, row, infos)
        det = dl.detail(conn, row)
        db = _db_facts(conn, uuids) if uuids else None
        return {"row": row, "reg": reg, "infos": infos, "det": det, "db": db,
                "meta": _meta(row, reg, infos, det, db), "entry_fields": _entry_fields(row),
                "header": _header(conn, row, infos, uuids, series_pick), "added": _added(conn, row, infos, reg),
                "cases": _cases(conn, row, infos, uuids),
                "roi_plan": _plan_facts(infos[0])["rois"] if infos and not db else [],
                "roi": _roi(conn, row, infos, db)}

    @app.get("/tables/ds/{key}", response_class=HTMLResponse)
    def dataset_page(request: Request, key: str, series: str = ""):
        conn = open_db()
        try:
            row = row_of(conn, key)
            v = build(conn, row, series or None)
        finally:
            conn.close()
        hub = getattr(request.state, "hub", None)
        return page(request, "dataset_view.html", v=v, key=key, case_limit=CASE_LIMIT,
                    hub_user=hub["user"] if hub else None, rq_statuses=rr.STATUSES, rq_ko=rr.STATUS_KO,
                    rq_cls=rr.STATUS_CLS)

    # ------------------------------------------------------------------ ROI review (A-DO-ROIQ)
    def roi_uuids(row: dict, infos: list[dict]) -> tuple[str | None, list[str]]:
        """(the dataset_uuid a review is stored under, every uuid whose reviews this page shows): the registered
        dataset, else the intake run's dataset_uuid (registration keeps it)."""
        allu = [d["dataset_uuid"] for d in row["datasets"]] + [i["meta"].get("dataset_uuid") for i in infos]
        allu = [u for u in dict.fromkeys(allu) if u]
        return (allu[0] if allu else None), allu

    def back(key: str, msg: str = "", err: str = "", anchor: str = "roi") -> RedirectResponse:
        q = ("?" + urlencode({"msg": msg})) if msg else (("?" + urlencode({"err": err})) if err else "")
        return RedirectResponse(url(f"/tables/ds/{key}{q}#{anchor}"), status_code=303)

    def infos_of(row):
        return [i for i in (run_info(runs_dir, r["run_id"]) for r in row.get("runs") or []) if i]

    @app.post("/tables/ds/{key}/roi")
    async def roi_review_post(request: Request, key: str):
        form = await checked_form(request)
        names = [str(n) for n in (await request.form()).getlist("roi")]
        conn = open_db()
        try:
            row = row_of(conn, key)
            target, _ = roi_uuids(row, infos_of(row))
            if not target:
                return back(key, err="이 데이터셋에는 ROI 검토를 저장할 UUID가 없습니다 (등록이나 입수 실행 전)")
            bulk = form.get("mode") == "bulk"
            status = form.get("status") or None
            if bulk and not status:
                return back(key, err="어떤 상태로 표시할지 고르세요")
            try:
                done = rr.set_reviews(conn, target, names, form.get("by", ""), status=status,
                                      reason=(form.get("reason") or None) if bulk else form.get("reason", ""),
                                      standard_name=None if bulk else form.get("standard_name", ""))
            except rr.ReviewError as e:
                return back(key, err=str(e))
        finally:
            conn.close()
        return back(key, msg=f"ROI {len(done)}개 검토를 저장했습니다" if done else "바뀐 값이 없습니다")

    @app.get("/tables/ds/{key}/roi/history", response_class=HTMLResponse)
    def roi_history(request: Request, key: str, roi: str = Query(..., max_length=255),
                    box: str = Query("rqh", pattern=r"^[A-Za-z0-9_-]{1,64}$")):
        conn = open_db()
        try:
            row = row_of(conn, key)
            _, allu = roi_uuids(row, infos_of(row))
            rows = rr.history(conn, allu, roi)
        finally:
            conn.close()
        return page(request, "_roi_history.html", rows=rows, box=box, roi=roi, key=key, rq_ko=rr.STATUS_KO)

    @app.post("/tables/ds/{key}/roistats")
    async def roi_stats_post(request: Request, key: str):
        form = await checked_form(request)
        conn = open_db()
        try:
            row = row_of(conn, key)
            target, _ = roi_uuids(row, infos_of(row))
        finally:
            conn.close()
        if not target:
            return back(key, err="계산할 데이터셋 UUID가 없습니다")
        try:
            submit_dataset(settings, "roistats", target, form.get("by", "") or "web")
        except RunError as e:
            return back(key, err=str(e))
        return back(key, msg="ROI 자동 수치 계산을 작업으로 올렸습니다 (worker가 순서대로 실행)")

    @app.get("/tables/ds/{key}/header", response_class=HTMLResponse)
    def header_fragment(request: Request, key: str, series: str = Query(..., max_length=128),
                        box: str = Query("hdr", pattern=r"^[A-Za-z0-9_-]{1,64}$")):
        conn = open_db()
        try:
            row = row_of(conn, key)
            uuids = [d["dataset_uuid"] for d in row["datasets"]]
            infos = [i for i in (run_info(runs_dir, r["run_id"]) for r in row.get("runs") or []) if i]
            h = _header(conn, row, infos, uuids, series)
        finally:
            conn.close()
        if not h["picked"] or h["picked"]["uid"] != series:
            raise HTTPException(404)
        return page(request, "_hdr_page.html", h=h, box=box, key=key)

    @app.get("/tables/ds/{key}/case", response_class=HTMLResponse)
    def case_fragment(request: Request, key: str, c: str = Query(..., max_length=256),
                      box: str = Query("case", pattern=r"^[A-Za-z0-9_-]{1,64}$")):
        conn = open_db()
        try:
            row = row_of(conn, key)
            uuids = [d["dataset_uuid"] for d in row["datasets"]]
            infos = [i for i in (run_info(runs_dir, r["run_id"]) for r in row.get("runs") or []) if i]
            series = _case_series(conn, infos, uuids, c)
        finally:
            conn.close()
        return page(request, "_case_page.html", series=series, box=box, key=key, case=c)

    # ------------------------------------------------------------------ sections
    def _roi(conn, row, infos, db) -> dict:
        """The ROI table: ROI · cases with it / all · automatic numbers · review (A-DO-ROIQ)."""
        target, allu = roi_uuids(row, infos)
        if db:
            counts, total, src = db["rois"], db["patients"], "관리 DB의 RTSTRUCT"
        elif infos:
            pf = _plan_facts(infos[0])
            counts, total, src = pf["rois"], pf["cases"], f"입수 실행 {infos[0]['id']}의 plan (원본 폴더)"
        else:
            counts, total, src = [], 0, None
        revs = rr.reviews(conn, allu) if allu else {}
        nums, run = rr.stats(conn, allu) if allu else ({}, None)
        if not counts and nums:          # ROI names not in the DB or the plan (DICOM RTSTRUCTs passed through):
            counts = sorted(((k, int(v["n_read"])) for k, v in nums.items()), key=lambda kv: (-kv[1], kv[0].lower()))
            src = "자동 수치 계산이 읽은 구조 세트 (구조 세트 수)"
        job = active_dataset_job(settings, target) if target else None
        if run and run["state"] == "running" and not job:
            run = dict(run, state="stopped")
        rows = rr.table(counts, total, revs, nums)
        return {"rows": rows, "uuid": target, "source": src, "total": total, "stat_run": run, "job": job,
                "summary": rr.summary(r["status"] for r in rows)}

    def _registry(conn, row, infos):
        try:
            names = naming.all_names(conn)
        except Exception:  # noqa: BLE001 - before migration 0012
            return None
        if row.get("reg"):                       # the list already chose (dataset_list.registered_name)
            return next((n for n in names if n["name"] == row["reg"]["name"]), row["reg"])
        ents = {e["entry_id"] for e in row["entries"]}
        uuids = {d["dataset_uuid"] for d in row["datasets"]} | {i["meta"].get("dataset_uuid") for i in infos}
        dnames = {(i["dataset"].get("dataset_name") or "").lower() for i in infos} - {""}
        return next((n for n in names if n.get("catalog_entry_id") in ents or n.get("dataset_uuid") in uuids
                     or n["name"].lower() in dnames), None)

    def _db_facts(conn, uuids):
        marks = ",".join(["%s"] * len(uuids))
        base = (f" FROM dataset_series m JOIN series se ON se.series_uid=m.series_uid"
                f" JOIN studies st ON st.study_uid=se.study_uid WHERE m.dataset_uuid IN ({marks})")
        tot = dbmod.query(conn, "SELECT COUNT(DISTINCT st.subject_uuid) patients, COUNT(DISTINCT st.study_uid) studies,"
                                " COUNT(DISTINCT se.series_uid) series, COALESCE(SUM(se.instance_count),0) files" + base,
                          uuids)[0]
        own = dbmod.query(conn, f"SELECT COUNT(*) n FROM subjects WHERE dataset_uuid IN ({marks})", uuids)[0]["n"]
        size = dbmod.query(conn, "SELECT COALESCE(SUM(i.size_bytes),0) b FROM dataset_series m STRAIGHT_JOIN instances i"
                                 f" ON i.series_uid=m.series_uid WHERE m.dataset_uuid IN ({marks})", uuids)[0]["b"]
        splits = dbmod.query(conn, "SELECT COALESCE(m.split,'') split, COUNT(*) n, COUNT(DISTINCT st.subject_uuid) cases"
                             + base + " GROUP BY m.split ORDER BY n DESC", uuids)
        mods = dbmod.query(conn, "SELECT se.modality, COUNT(*) n" + base + " GROUP BY se.modality ORDER BY n DESC", uuids)
        bodies = dbmod.query(conn, "SELECT se.body_part_examined b, COUNT(*) n" + base +
                             " AND se.body_part_examined IS NOT NULL GROUP BY b ORDER BY n DESC LIMIT 8", uuids)
        contrast = dbmod.query(conn, "SELECT SUM(se.contrast_bolus_agent IS NOT NULL AND se.contrast_bolus_agent<>'') ce,"
                               " SUM(se.modality IN ('CT','MR','PT')) img" + base, uuids)[0]
        rois = collections.defaultdict(set)
        for r in dbmod.query(conn, "SELECT st.subject_uuid su, se.roi_names" + base +
                             " AND se.modality='RTSTRUCT' AND se.roi_names IS NOT NULL", uuids):
            for name in roi_list(r["roi_names"]):
                rois[name].add(r["su"])
        return {"patients": max(int(tot["patients"] or 0), int(own or 0)), "studies": int(tot["studies"] or 0),
                "series": int(tot["series"] or 0), "files": int(tot["files"] or 0), "bytes": int(size or 0),
                "splits": [(s["split"] or "(없음)", int(s["n"]), int(s["cases"])) for s in splits],
                "modalities": [(m["modality"], int(m["n"])) for m in mods],
                "bodies": [(b["b"], int(b["n"])) for b in bodies],
                "contrast": (int(contrast["ce"] or 0), int(contrast["img"] or 0)),
                "rois": sorted(((k, len(v)) for k, v in rois.items()), key=lambda kv: (-kv[1], kv[0].lower()))}

    def _plan_facts(info):
        ser = info["series"]
        cases = {s.get("subject_key") for s in ser}
        rois = collections.defaultdict(set)
        for s in ser:
            names = list(((s.get("conversion") or {}).get("label_names") or {}).values()) or \
                roi_list((s.get("metadata") or {}).get("ROIName")) if s.get("modality") == "RTSTRUCT" else []
            for n in names:
                rois[n].add(s.get("subject_key"))
        splits = collections.Counter(s.get("split") or "(없음)" for s in ser)
        return {"cases": len(cases), "studies": len({s.get("study_uid") for s in ser}), "series": len(ser),
                "files": sum(int(s.get("instance_count") or 0) for s in ser),
                "modalities": collections.Counter(s.get("modality") for s in ser).most_common(),
                "splits": splits.most_common(),
                "rois": sorted(((k, len(v)) for k, v in rois.items()), key=lambda kv: (-kv[1], kv[0].lower()))}

    def _meta(row, reg, infos, det, db) -> list[tuple]:
        reg = reg or {}
        plan_ds = next((i["dataset"] for i in infos if i["dataset"]), {})
        ents = row["entries"]
        f = row.get("fields") or {}
        pf = _plan_facts(infos[0]) if infos and not db else None
        sheet = []

        def add(label, value, href=None):
            sheet.append((label, _v(value), href))
        add("데이터셋명", reg.get("name") or plan_ds.get("dataset_name"))
        add("전체 제목", reg.get("title") or plan_ds.get("title") or plan_ds.get("name") or row["name"])
        add("목록 이름", ", ".join(e["name"] for e in ents) if ents else None)
        add("별칭", reg.get("aliases"))
        dname = reg.get("name") or plan_ds.get("dataset_name")
        add("이전 접두어", sorted((set(row["prefixes"]) | {i["dataset"].get("patient_id_prefix") for i in infos
                                                    if i["dataset"].get("patient_id_prefix")}) - {dname}))
        origin = reg.get("origin") or (naming.origin_of(dname) if dname else None)
        add("공개 / 사내", f"{naming.ORIGIN_KO[origin]} ({origin}) — 데이터셋명에서 정해짐, 정책 v1.1" if origin else None)
        add("PatientID 형식", naming.patient_id(dname, "<원래 케이스 ID>", origin) if dname else dl.patient_id_form(row))
        if reg.get("central_patient_id"):
            add("Central의 PatientID", f"{reg['central_patient_id']} (이 시스템 이전에 올라감 — 다시 올리지 않음)")
        if row.get("copy_of"):
            add("중복", f"{row['copy_of']['held_by']}와 같은 영상 — 올리지 않음. {row['copy_of']['evidence']}")
        add("출처", reg.get("source") or plan_ds.get("source") or dst.source_of(row))
        link = row.get("link") or plan_ds.get("source_url") or next(
            (d.get("source_url") for d in row["datasets"] if d.get("source_url")), None)
        add("URL", link, link if link and str(link).startswith("http") else None)
        add("라이선스", " / ".join(dict.fromkeys([x for _, x in det["licences"]] or row["licences"])))
        comm = {"yes": "가능", "no": "불가", "unknown": "모름"}.get(row["eff"]["commercial_use"], row["eff"]["commercial_use"])
        add("상업적 이용", f"{comm}" + (f" ({row['commercial_reason']})" if row.get("commercial_reason") else ""))
        cited = "; ".join(v for _, v in det["citations"])
        if not cited and infos:
            cited = (infos[0]["plan"].get("analysis") or {}).get("citation")
        add("인용", cited)
        add("설명", plan_ds.get("description") or next((d.get("description") for d in row["datasets"]
                                                        if d.get("description")), None) or f.get("포함 영상 요약"))
        add("목적 · 질환", f.get("데이터셋_구축목적"))
        mods = [m for m, _ in (db["modalities"] if db else (pf["modalities"] if pf else []))]
        add("Modality", mods or row["tags"].get("modality"))
        body = [b for b, _ in db["bodies"]] if db and db["bodies"] else row["tags"].get("body")
        add("부위", body or f.get("촬영 신체 범위"))
        add("기관 · 국가", ", ".join(x for x in (reg.get("institution"), reg.get("country") or
                                               ", ".join(row["tags"].get("country") or [])) if x))
        if db and db["contrast"][1]:
            ce, img = db["contrast"]
            add("조영 (NC / CE)", f"조영제 기록 있음 {ce:,} / 영상 시리즈 {img:,}" + (f" — {f['조영/시퀀스 정보']}"
                                                                           if f.get("조영/시퀀스 정보") else ""))
        else:
            add("조영 (NC / CE)", f.get("조영/시퀀스 정보"))
        if db:
            add("환자 · 스터디 · 시리즈 · 파일", f"{db['patients']:,} · {db['studies']:,} · {db['series']:,} · {db['files']:,}")
            add("용량", f"{db['bytes'] / 1e9:.2f} GB (이 시스템이 보낸 파일)" if db["bytes"] else None)
            add("구분 (split)", ", ".join(f"{s} {n:,}시리즈 / {c:,}명" for s, n, c in db["splits"]))
        elif pf:
            add("환자 · 스터디 · 시리즈 · 파일", f"{pf['cases']:,} · {pf['studies']:,} · {pf['series']:,} · {pf['files']:,}"
                " (원본 폴더 목록, plan 기준)")
            add("용량", None)
            add("구분 (split)", ", ".join(f"{s} {n:,}" for s, n in pf["splits"]))
        else:
            add("환자 · 스터디 · 시리즈 · 파일", f.get("데이터 수"))
            add("용량", None)
            add("구분 (split)", None)
        add("ROI 목록", f.get("전체 ROI 리스트"))
        add("NAS 위치", [m["folder"]["path"] for m in row["folders"] if (m.get("folder") or {}).get("path")]
            or [i["meta"].get("input_root") for i in infos])
        add("Central", f"보냄 — {row['n_central']:,} 파일" if row["n_central"] else "아니오")
        add("배포 묶음", [f"{u['bundle']} ({u['n']}명)" for u in det["used"]])
        add("등록 데이터셋 (관리 DB)", [f"{d['name']} ({d['dataset_uuid']})" for d in row["datasets"]])
        add("입수 실행", [f"{i['id']} {i['meta'].get('status')} ({(i['meta'].get('created_at') or '')[:10]}"
                      f" ~ {(i['meta'].get('updated_at') or '')[:10]})" for i in infos])
        add("감수 목록 항목", [f"#{e['entry_id']} (목록 {e.get('list_row') or '-'}행, {e.get('list_source') or ''})"
                         for e in ents])
        return sheet

    def _entry_fields(row) -> list[tuple]:
        out = []
        for e in row["entries"]:
            for k, v in (e.get("fields") or {}).items():
                out.append((k, _v(v) if str(v) not in ("None", "-") else None))
            break
        return out

    def _header(conn, row, infos, uuids, pick) -> dict:
        """The chosen series' header (default: the first frozen series of the pilot / first case, an image first)
        and the per-dataset value summary."""
        choices, by_uid = [], {}
        for info in infos:
            for s in info["series"]:
                uid = s.get("series_uid")
                if uid in info["frozen"] and uid not in by_uid:
                    c = {"uid": uid, "run": info["id"], "path": info["frozen"][uid][1], "case": s.get("patient_id"),
                         "case_original": case_of(s), "modality": s.get("modality"), "desc": s.get("description"),
                         "pilot": s.get("subject_key") in info["pilot"], "kind": s.get("kind")}
                    choices.append(c)
                    by_uid[uid] = c
        stored = None
        if pick and pick not in by_uid and uuids:            # a registered series without a frozen file of ours
            marks = ",".join(["%s"] * len(uuids))
            got = dbmod.query(conn, "SELECT se.*, st.study_date, st.description AS study_description, sb.patient_id"
                                    " FROM series se JOIN dataset_series m ON m.series_uid=se.series_uid"
                                    " JOIN studies st ON st.study_uid=se.study_uid"
                                    " JOIN subjects sb ON sb.subject_uuid=st.subject_uuid"
                                    f" WHERE se.series_uid=%s AND m.dataset_uuid IN ({marks}) LIMIT 1", [pick, *uuids])
            if got:
                stored = got[0]
        choices.sort(key=lambda c: (not c["pilot"], c["case"] or "", c["modality"] in ("RTSTRUCT", "SEG"), c["uid"]))
        picked, rows, error = None, [], None
        if stored is not None:
            picked = {"uid": pick, "case": stored["patient_id"], "modality": stored["modality"],
                      "desc": stored["description"], "source": "관리 DB에 저장된 값 (이 시스템의 파일 없음)"}
            rows = [{"tag": "", "name": k, "vr": "", "value": str(v)[:400], "depth": 0}
                    for k, v in stored.items() if v not in (None, "") and k not in ("roi_names",)]
        elif choices:
            picked = by_uid.get(pick) or choices[0]
            info = next(i for i in infos if i["id"] == picked["run"])
            try:
                ds = retention.header(Run(Path(info["dir"]).parent, info["id"]), picked["path"])
                rows = header_rows(ds)
                picked = dict(picked, source=f"실행 {info['id']}의 고정 파일 헤더 (보낸 파일 그대로)")
            except (FileNotFoundError, OSError, ValueError) as e:
                error = f"헤더를 읽지 못했습니다: {e}"
        elif uuids:                                          # registered only: the first series the DB stores
            marks = ",".join(["%s"] * len(uuids))
            got = dbmod.query(conn, "SELECT se.series_uid FROM dataset_series m JOIN series se ON se.series_uid=m.series_uid"
                                    f" WHERE m.dataset_uuid IN ({marks}) ORDER BY se.modality='RTSTRUCT', se.series_uid"
                                    " LIMIT 1", uuids)
            if got:
                return _header(conn, row, infos, uuids, got[0]["series_uid"])
        return {"choices": choices[:300], "n_choices": len(choices), "picked": picked, "rows": rows, "error": error,
                "summary": _summary(conn, infos, uuids)}

    def _summary(conn, infos, uuids) -> list[dict]:
        """Values that vary or stay constant across the dataset's series: (1) the provider's files, as the plan's
        inventory read them (DICOM tags, or the NIfTI header), (2) the headers of the files this system froze and
        sent, (3) otherwise what the management DB stores."""
        out = []
        info = next((i for i in infos if any(s.get("metadata") for s in i["series"])), None)
        if info:
            keys = SUMMARY_KEYS + NIFTI_KEYS
            values = {k: [] for k in keys}
            for s in info["series"]:
                md = s.get("metadata") or {}
                for k in keys:
                    if k == "Modality":
                        values[k].append(s.get("modality"))
                    elif k in md:
                        v = md.get(k)
                        values[k].append("\\".join(str(x) for x in v) if isinstance(v, list) else v)
            out.append({"source": f"원본 파일 (실행 {info['id']}의 목록, 시리즈 {len(info['series']):,}개)",
                        "items": summarize(values)})
        for info in infos:
            kept = _frozen_values(info)
            if kept:
                out.append({"source": f"이 시스템이 고정해 보낸 파일의 헤더 (실행 {info['id']}, 시리즈 {kept[0]:,}개)",
                            "items": summarize(kept[1])})
                break
        if uuids and not out:
            marks = ",".join(["%s"] * len(uuids))
            rows = dbmod.query(conn, "SELECT " + ", ".join(f"{e} AS `{k}`" for k, e in DB_SUMMARY) +
                               " FROM dataset_series m JOIN series se ON se.series_uid=m.series_uid"
                               " JOIN studies st ON st.study_uid=se.study_uid"
                               f" WHERE m.dataset_uuid IN ({marks}) LIMIT 200000", uuids)
            out.append({"source": f"관리 DB에 저장된 값 (시리즈 {len(rows):,}개)",
                        "items": summarize({k: [r[k] for r in rows] for k, _ in DB_SUMMARY})})
        return [x for x in out if x["items"]]

    def _added(conn, row, infos, reg) -> dict:
        """What the platform wrote or changed, per intake run, plus hand edits of the catalogue entry."""
        out = []
        for info in infos:
            plan, ds = info["plan"], info["dataset"]
            v1 = naming.is_v1(plan)
            ser = info["series"]
            ids = []
            seen = set()
            for s in ser:
                orig, new = case_of(s), s.get("patient_id")
                if (orig, new) not in seen:
                    seen.add((orig, new))
                    ids.append((orig, new))
            kinds = collections.Counter(s.get("kind") for s in ser)
            convs = []
            if kinds.get("dicom"):
                convs.append(f"DICOM 그대로 복사 {kinds['dicom']:,} 시리즈 (PatientID/PatientName" +
                             (", Clinical Trial 태그 4개" if v1 else "") + "만 바꿈)")
            if kinds.get("nifti"):
                convs.append(f"NIfTI → DICOM 변환 {kinds['nifti']:,} 시리즈")
            if kinds.get("rtstruct"):
                convs.append(f"라벨 맵 → RTSTRUCT 변환 {kinds['rtstruct']:,} 시리즈")
            labels = {}
            for s in ser:
                for val, name in ((s.get("conversion") or {}).get("label_names") or {}).items():
                    labels[str(val)] = name
            deid = plan.get("deid") or {}
            if deid.get("enabled"):          # original -> pseudonym is the re-identification key: never shown
                ids = []
            tags = naming.header_tags(ds, "<원래 케이스 ID>") if v1 else None
            originals = (info["originals"] or {}).get("files") or {}
            replaced = []
            for rel, kept in list(originals.items())[:50]:
                for k, old in kept.items():
                    replaced.append((rel, k, old))
            events = [e for e in (info["meta"].get("events") or []) if e.get("event")][-40:]
            out.append({"run": info["id"], "status": info["meta"].get("status"), "v1": v1,
                        "naming": ("정책 v1.1 — PUBLIC_<데이터셋명>_<원래 케이스 ID> (공개 데이터)" if ds.get("origin") == "public"
                                   else "정책 v1.1 — <데이터셋명>_<원래 케이스 ID> (사내 데이터)" if ds.get("origin")
                                   else "정책 v1.0 — <데이터셋명>_<원래 케이스 ID>") if v1 else
                        f"이전 접두어 규칙 — {ds.get('patient_id_prefix') or '-'}_<케이스>",
                        "ids": sorted(ids)[:200], "n_ids": len(seen), "case_map": {} if deid.get("enabled") else (plan.get("case_ids") or {}),
                        "tags": tags, "deid": deid.get("enabled", False), "deid_profile": deid.get("profile"),
                        "convs": convs, "labels": sorted(labels.items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 0),
                        "replaced": replaced, "events": events})
        edits = []
        ents = [e["entry_id"] for e in row["entries"]]
        if ents:
            marks = ",".join(["%s"] * len(ents))
            edits = dbmod.query(conn, f"SELECT entry_id, field, old_value, new_value, note, edited_by, edited_at"
                                      f" FROM catalog_edits WHERE entry_id IN ({marks}) ORDER BY edited_at DESC LIMIT 100",
                                ents)
        origins = sorted({d["origin"] for d in row["datasets"]})
        return {"runs": out, "edits": edits, "copied_only": bool(row["datasets"]) and not infos,
                "origins": origins, "reg": reg}

    def _cases(conn, row, infos, uuids) -> dict:
        if uuids:
            marks = ",".join(["%s"] * len(uuids))
            rows = dbmod.query(conn, f"""
                SELECT sb.patient_id, sb.source_subject_key AS original, COUNT(DISTINCT se.series_uid) AS series,
                       GROUP_CONCAT(DISTINCT se.modality ORDER BY se.modality SEPARATOR ', ') AS modalities,
                       GROUP_CONCAT(DISTINCT m.split ORDER BY m.split SEPARATOR ' / ') AS splits,
                       GROUP_CONCAT(CASE WHEN se.modality='RTSTRUCT' THEN se.roi_names END SEPARATOR '\x1f') AS rois
                FROM dataset_series m JOIN series se ON se.series_uid=m.series_uid
                JOIN studies st ON st.study_uid=se.study_uid JOIN subjects sb ON sb.subject_uuid=st.subject_uuid
                WHERE m.dataset_uuid IN ({marks}) GROUP BY sb.subject_uuid ORDER BY sb.patient_id LIMIT 20000""", uuids)
            out = []
            for r in rows:
                names = []
                for part in (r["rois"] or "").split("\x1f"):
                    for n in roi_list(part):
                        if n not in names:
                            names.append(n)
                out.append({"case": r["patient_id"], "original": r["original"], "splits": r["splits"],
                            "modalities": r["modalities"], "series": int(r["series"]), "rois": names})
            return {"source": "관리 DB", "rows": out}
        if infos:
            info = infos[0]
            hidden = bool((info["plan"].get("deid") or {}).get("enabled"))
            by = collections.OrderedDict()
            for s in sorted(info["series"], key=lambda s: s.get("patient_id") or ""):
                e = by.setdefault(s.get("patient_id"), {"case": s.get("patient_id"),
                                                         "original": "(가명화 — 숨김)" if hidden else case_of(s),
                                                         "splits": set(), "modalities": collections.Counter(),
                                                         "series": 0, "rois": []})
                e["series"] += 1
                e["modalities"][s.get("modality")] += 1
                if s.get("split") and s.get("split") != "none":
                    e["splits"].add(s["split"])
                names = list(((s.get("conversion") or {}).get("label_names") or {}).values()) or \
                    roi_list((s.get("metadata") or {}).get("ROIName"))
                for n in names if s.get("modality") == "RTSTRUCT" else []:
                    if n not in e["rois"]:
                        e["rois"].append(n)
            rows = [dict(e, splits=" / ".join(sorted(e["splits"])),
                         modalities=", ".join(m for m, _ in e["modalities"].most_common())) for e in by.values()]
            return {"source": f"실행 {info['id']}의 plan (원본 폴더의 모든 케이스)", "rows": rows}
        return {"source": None, "rows": []}

    def _case_series(conn, infos, uuids, case) -> list[dict]:
        out, seen = [], set()
        frozen = {}
        for info in infos:
            for uid, (scope, path) in info["frozen"].items():
                frozen.setdefault(uid, info["id"])
        if uuids:
            marks = ",".join(["%s"] * len(uuids))
            for r in dbmod.query(conn, "SELECT se.series_uid, se.modality, se.description, se.instance_count, se.roi_names,"
                                       " se.source_kind, st.study_date, m.split FROM dataset_series m"
                                       " JOIN series se ON se.series_uid=m.series_uid JOIN studies st ON st.study_uid=se.study_uid"
                                       " JOIN subjects sb ON sb.subject_uuid=st.subject_uuid"
                                       f" WHERE m.dataset_uuid IN ({marks}) AND sb.patient_id=%s"
                                       " ORDER BY st.study_date, se.series_number, se.modality LIMIT 500", [*uuids, case]):
                if r["series_uid"] in seen:
                    continue
                seen.add(r["series_uid"])
                out.append({"uid": r["series_uid"], "modality": r["modality"], "desc": r["description"],
                            "date": r["study_date"], "files": r["instance_count"], "rois": ", ".join(roi_list(r["roi_names"])),
                            "source": SOURCE_KINDS.get(r["source_kind"], r["source_kind"] or "NIfTI→DICOM"),
                            "split": r["split"], "frozen": r["series_uid"] in frozen})
        for info in infos if not uuids else []:
            for s in info["series"]:
                if s.get("patient_id") != case or s.get("series_uid") in seen:
                    continue
                seen.add(s.get("series_uid"))
                md = s.get("metadata") or {}
                names = list(((s.get("conversion") or {}).get("label_names") or {}).values()) or roi_list(md.get("ROIName"))
                out.append({"uid": s.get("series_uid"), "modality": s.get("modality"), "desc": s.get("description"),
                            "date": md.get("StudyDate") or md.get("SeriesDate"), "files": s.get("instance_count"),
                            "rois": ", ".join(names) if s.get("modality") == "RTSTRUCT" else "",
                            "source": {"dicom": "DICOM", "nifti": "NIfTI→DICOM", "rtstruct": "라벨 → RTSTRUCT"}.get(
                                s.get("kind"), s.get("kind")), "split": s.get("split"),
                            "frozen": s.get("series_uid") in frozen})
        return out

    return {"run_info": run_info}
