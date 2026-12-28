"""Local HTML app: start an analysis from a folder, read the agent's report, pilot 2 cases to the local SCP,
approve, publish to Central; browse runs, extracted metadata, proposed vs registered DB rows, deliveries,
prepared slices (with RTSTRUCT contours), DB tables and nightly backups. Mutations live in actions.py and
run as worker jobs."""
from __future__ import annotations

import csv
import functools
import hashlib
import io
import json
import os
import re
import secrets
import sys
import threading
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pydicom
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .. import __version__
from .. import db as dbmod
from .. import dataset_list, naming, retention, summaries
from ..compare import sample_view
from ..config import Settings
from ..kept import Kept
from ..jobs import ACTIVE, active_job, deid_allowed, job_log, list_jobs
from ..progress import job_progress
from ..local_send import journals
from ..metadata import build as build_metadata
from ..report import INDEX_COLUMNS, TITLES, dataset_index, db_preview, dicom_columns, source_columns
from ..report import build as build_report
from ..prepare import MANIFESTS
from ..publish import central_history, central_ready, coverage
from ..records import TABLES
from ..rtstruct import read_overlay
from ..runs import EDITABLE, Run, RunError, list_runs
from ..util import RUN_ID_RE, read_json, valid_uid
from .actions import CSRF_COOKIE, SPLIT_NAMES, register_actions
from .browse import register_browse_views
from .catalog import register_catalog_views
from .catalogue_view import LABELS as CATALOGUE_LABELS, register_catalogue_views
from .dataset_actions import register_dataset_actions
from . import hubauth, mdlite, prefix
from .steps import Steps
from .dbview import all_tables, register_db_views
from .dataset_view import register_dataset_view

HERE = Path(__file__).resolve().parent
POLICY_FILE = HERE.parent.parent / "docs" / "POLICY.md"     # the policy copy /policy renders (A-DO-POLICY)
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
PAGE = 100
# frame-ancestors 'self' (§79.2 d-b): through the hub proxy the page is served from the hub's origin, so the hub's
# 데이터 운영 page may frame it; the direct site can only be framed by itself.
CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
       "frame-ancestors 'self'; base-uri 'none'; form-action 'self'")
WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")


def _short(v, n=14):
    s = "" if v is None else str(v)
    return s if len(s) <= n + 1 else "…" + s[-n:]


def _jsonfmt(v, limit=400):
    if v is None:
        return ""
    if isinstance(v, (dict, list, tuple)):
        s = json.dumps(v, ensure_ascii=False, sort_keys=True, default=str)
    else:
        s = str(v)
    return s if len(s) <= limit else s[:limit] + " …"


PREVIEW_TTL = 60        # seconds one DB-state reading of table 7 is reused
KEEP_POLL_S = 5         # how often the web looks whether a job has finished
KEEP_MAX_S = 600        # the kept DB values are never older than this while the web runs
WARM_RUNS = 5           # newest runs whose pages are kept ready (warm_loop)
PREVIEW_ROWS = 2000     # table 7 rows sent to the browser per table


def run_fingerprint(run_dir: Path) -> tuple:
    """(name, mtime, size) of every file directly in a run folder and in transfers/: what its views derive from.
    run.json's own bytes too, since two quick saves can share an mtime tick (every plan/status change saves it)."""
    try:
        out = [("run.json", (run_dir / "run.json").read_bytes())]
    except OSError:
        out = []
    for d in (run_dir, run_dir / "transfers"):
        try:
            for e in os.scandir(d):
                if e.is_file():
                    st = e.stat()
                    out.append((d.name + "/" + e.name, st.st_mtime_ns, st.st_size))
        except OSError:
            pass
    return tuple(sorted(out, key=lambda x: x[0]))


def create_app(settings: Settings, warm_views: bool = False) -> FastAPI:
    app = FastAPI(title="AI Platform DataOps", docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    app.add_middleware(GZipMiddleware, minimum_size=50_000)
    tpl = Jinja2Templates(directory=HERE / "templates")
    tpl.env.filters.update(short=_short, jsonfmt=_jsonfmt)
    # static files carry a content stamp in their URL, so a browser never keeps an old script or stylesheet
    static_v = hashlib.sha256(b"".join(p.read_bytes() for p in sorted((HERE / "static").iterdir()) if p.is_file())).hexdigest()[:10]
    tpl.env.globals.update(version=__version__, static_v=static_v, root=prefix.Root())

    @app.middleware("http")
    async def headers(request: Request, call_next):
        root = prefix.resolve(request.headers.get("x-forwarded-prefix"), settings.root_path)
        ctx = prefix.set_root(root)
        try:
            hub = hubauth.identity(request.headers, hubauth.secret(settings.hub_secret_file))
            request.state.hub = hub
            token = request.cookies.get(CSRF_COOKIE)
            request.state.csrf = token or secrets.token_urlsafe(24)
            if hub and hub["role"] == "general" and request.url.path != "/health":
                resp = _refused("데이터 운영은 허브의 리드와 관리자만 볼 수 있습니다.")
            elif hub and request.method in WRITE_METHODS and hub["role"] != "admin":
                resp = _refused(f"이 작업은 허브 관리자만 할 수 있습니다 (지금 역할: {hub['role']}). "
                                "보기는 그대로 할 수 있습니다.")
            else:
                resp = await call_next(request)
                if request.method in WRITE_METHODS:
                    board.refresh()              # the run list shows what was just done
        finally:
            prefix.reset(ctx)
        if not token:
            resp.set_cookie(CSRF_COOKIE, request.state.csrf, httponly=True, samesite="strict", path=root or "/")
        resp.headers["Content-Security-Policy"] = CSP
        resp.headers["X-Content-Type-Options"] = "nosniff"
        if request.url.path.startswith("/static/"):
            resp.headers["Cache-Control"] = "no-cache"
        resp.headers["Referrer-Policy"] = "no-referrer"
        return resp

    def _refused(why: str) -> HTMLResponse:
        return HTMLResponse(f"<!doctype html><meta charset=utf-8><title>권한 없음</title><p>{why}</p>", status_code=403)

    @app.get("/health")
    def health():
        """For the hub proxy's status check: no token, no DB (§79.2 e)."""
        return {"ok": True, "version": __version__}

    def page(request, name, status_code: int = 200, **ctx):
        return tpl.TemplateResponse(request, name, {"settings": settings, "csrf": request.state.csrf,
                                                    "msg": request.query_params.get("msg"),
                                                    "err_msg": request.query_params.get("err"), **ctx},
                                    status_code=status_code)

    def db_conn():
        if not settings.db_configured:
            return None, "DB 설정 없음"
        try:
            return dbmod.connect(settings.db), None
        except dbmod.DbError as e:
            return None, str(e)

    def map_conn():
        if not settings.deid_map_configured:
            return None, "가명 대응 DB 설정 없음"
        try:
            return dbmod.connect(settings.deid_map_db), None
        except dbmod.DbError as e:
            return None, str(e)

    def get_run(run_id: str) -> Run:
        if not RUN_ID_RE.fullmatch(run_id):
            raise HTTPException(404)
        run = Run(settings.runs_dir, run_id)
        if not run.exists:
            raise HTTPException(404)
        return run

    # ------------------------------------------------------------------ derived views
    view_cache: dict[tuple[str, str], tuple[tuple, object]] = {}
    view_locks: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)

    def run_view(run: Run, what: str, fn):
        """A view derived from a run's files (report, sample comparison, coverage), recomputed only when one of the
        run's own files changed: a full run (~10^5 files) takes ~10 s to derive, and the run page needs all three."""
        with view_locks[run.id]:
            fp = run_fingerprint(run.dir)
            hit = view_cache.get((run.id, what))
            if hit and hit[0] == fp:
                return hit[1]
            out = fn()
            view_cache[(run.id, what)] = (fp, out)
            return out

    def warm(run: Run) -> None:
        """Derive a run's views ahead of the next page load (startup, and whenever a polled run changed)."""
        try:
            plan = run.load("plan.json") or {}
            if not plan.get("series"):
                return
            internal = deid_allowed(settings, run.meta["input_root"])
            run_view(run, "report", lambda: build_report(run, settings))
            run_view(run, "sample", lambda: sample_view(run, internal))
            run_view(run, "cover", lambda: coverage(run, plan, run.load("manifest.json")))
        except Exception:  # noqa: BLE001 - only a head start: the page derives (and reports) it itself
            pass

    def warm_later(run: Run) -> None:
        hit = view_cache.get((run.id, "cover"))
        if (hit is None or hit[0] != run_fingerprint(run.dir)) and not view_locks[run.id].locked():
            threading.Thread(target=warm, args=(run,), daemon=True).start()

    def warm_loop() -> None:
        """Keep the views of the WARM_RUNS newest runs current: a run that changes while the web is up is re-derived
        within ~30 s of its job ending, so a click on it rarely waits. Not the runs as they were at the start: five
        large ones held every page for 30 s after a restart; their page derives its views when it is opened."""
        at_start = None
        while True:
            newest = sorted((d for d in settings.runs_dir.iterdir() if RUN_ID_RE.fullmatch(d.name)),
                            reverse=True)[:WARM_RUNS] if settings.runs_dir.is_dir() else []
            marks = {d.name: run_fingerprint(d) for d in newest if (d / "run.json").exists()}
            if at_start is None:
                at_start = marks
            for name, mark in marks.items():
                if at_start.get(name) == mark:
                    continue
                run = Run(settings.runs_dir, name)
                hit = view_cache.get((run.id, "cover"))
                if (hit is None or hit[0] != mark) and not active_job(settings, run.id):
                    warm(run)                    # not while a job keeps rewriting it (a send journals every 15 s)
            time.sleep(30)

    # ------------------------------------------------------------------ slow DB values, kept (D-DASH-SPEED)
    def central_files() -> dict:
        """{run id: [[file, mtime, size]]} of the journal, run.json and registration.json of each Central run."""
        files = defaultdict(list)
        for jp in sorted(settings.runs_dir.glob("*/transfers/central_*.json")):
            d = jp.parent.parent
            for f in (jp, d / "run.json", d / "registration.json"):
                st = f.stat() if f.exists() else None
                files[d.name].append([f.name, st and st.st_mtime_ns, st and st.st_size])
        return files

    def read_facts() -> dict:
        """What the dashboard shows of the DB, read together: the row count of every table, the migrations (their
        files are compared too), each Central publication's part and the names and licences of the runs' datasets."""
        st = Steps("[refresh] DB facts", 30)
        conn, err = db_conn()
        if conn is None:
            raise dbmod.DbError(err)
        try:
            out = {"counts": dbmod.table_counts(conn, all_tables(conn))}
            st.done("row counts")
            out["migrations"] = dbmod.migration_status(conn)
            st.done("migrations")
            out["central"] = summaries.central_db(conn, settings.runs_dir, central_files())
            st.done("central publications")
            out["about"] = {r["run_label"]: r for r in dbmod.query(
                conn, "SELECT r.run_label, d.dataset_uuid, d.name, d.patient_id_prefix, d.license, d.commercial_use,"
                      " (SELECT COUNT(*) FROM subjects s WHERE s.dataset_uuid=d.dataset_uuid) AS n_subjects"
                      " FROM ingest_runs r JOIN datasets d ON d.dataset_uuid=r.dataset_uuid")}
            st.done("names and licences")
        finally:
            conn.close()
        st.end()
        return out

    def read_board() -> dict:
        """What the dashboard shows of the run folders and job files. Hundreds of small reads: 0.3 s from the page
        cache, many seconds from a busy disk, so never inside a request of the live web (D-DASH-SPEED-2)."""
        st = Steps("[refresh] run folders", 2)
        runs = list_runs(settings.runs_dir)
        st.done("list runs")
        jobs = {}                              # the job files are read once, not once per run; newest first
        for j in list_jobs(settings, limit=10_000):
            if j["status"] in ACTIVE:
                jobs.setdefault(j.get("run_id"), {"kind": j["kind"], "status": j["status"]})
        st.done("job files")
        for m in runs:
            d = settings.runs_dir / m["run_id"]
            m["instances"] = summaries.manifest_instances(d)
            m["registered"] = (read_json(d / "registration.json") or {}).get("last")
            m["transfers"] = [{"target": j["target_key"], "scope": j["scope"], "counts": j["counts"]}
                              for j in summaries.journal_heads(d)]
            m["job"] = jobs.get(m["run_id"])
            st.done("run files")
            m["images"] = images_of(m["run_id"])
            st.done("walk of the run folders")
        names = {m["run_id"]: m.get("dataset_name") for m in runs}
        sends = [{**s, "name": names.get(s["run_id"])} for s in central_history(settings.runs_dir)]
        st.done("central journals")
        st.end()
        return {"runs": runs, "sends": sends}

    # the live web never computes them on a request; without its watcher (tests, a one-off app) they are read live
    quick = 0.0 if warm_views else float("inf")
    kept_dir = settings.runs_dir.parent / "summaries"
    facts = Kept(read_facts, fresh_s=30, quick_s=quick, store=kept_dir / "db_facts_v2.json")
    board = Kept(read_board, fresh_s=5, quick_s=quick, store=kept_dir / "board.json")

    def finished_work() -> tuple:
        """Changes when a job starts or ends and when a run is registered, sends or changes state, here or by a
        script."""
        out = []
        for f in [*settings.jobs_dir.glob("*.json"), *settings.runs_dir.glob("*/registration.json"),
                  *settings.runs_dir.glob("*/run.json"), *settings.runs_dir.glob("*/transfers/*.json")]:
            try:
                out.append((str(f), f.stat().st_mtime_ns))
            except OSError:
                pass
        return tuple(sorted(out))

    def keep_loop() -> None:
        """Renew the kept values when work has finished, and at least every KEEP_MAX_S. The journal of a running send
        changes every 15 s: that renews the run list only."""
        def without_journals(work: tuple) -> list:
            return [w for w in work if "/transfers/" not in w[0]]
        seen = finished_work()
        while True:
            time.sleep(KEEP_POLL_S)
            try:
                now = finished_work()
                finished = without_journals(now) != without_journals(seen)
                for k, changed in ((board, now != seen), (facts, finished), (lists.kept, finished)):
                    if changed or k.age() >= KEEP_MAX_S:
                        k.refresh()
                seen = now
            except Exception as e:  # noqa: BLE001 - keep watching
                print(f"[kept] {type(e).__name__}: {e}", file=sys.stderr, flush=True)

    def start_warm() -> None:
        board.refresh()
        facts.refresh()                         # a value kept from before the restart is shown meanwhile
        lists.kept.refresh()
        threading.Thread(target=keep_loop, daemon=True).start()
        threading.Thread(target=warm_loop, daemon=True).start()

    fp_cache: dict = {}

    def images_of(run_id: str) -> dict:
        """A run's local image footprint (files, bytes); walked at most every 10 s (a full run has ~10^5 files)."""
        hit = fp_cache.get(run_id)
        if hit and time.monotonic() - hit[0] < 10:
            return hit[1]
        fp = retention.footprint(settings.runs_dir / run_id)
        fp_cache[run_id] = (time.monotonic(), fp)
        return fp

    def slot_view(run_id: str) -> list[dict]:
        """Other runs holding images (the one-slot rule, §78.6), with their size and whether they can be purged."""
        out = []
        for h in retention.slot_holders(settings.runs_dir, except_id=run_id):
            meta = Run(settings.runs_dir, h["run_id"]).meta
            out.append({**h, **images_of(h["run_id"]), "refusal": retention.purge_refusal(meta),
                        "busy": bool(active_job(settings, h["run_id"]))})
        return out

    # ------------------------------------------------------------------ dashboard
    @app.get("/", response_class=HTMLResponse)
    def index(request: Request):
        st = Steps("/")
        conn, db_error = db_conn()
        st.done("connect")
        db_info = None
        q = (request.query_params.get("q") or "").strip()[:200]
        found = {"q": q, "hits": [], "n": 0}
        now, runs_at = board.get()
        st.done("run list")
        if conn:
            try:
                value, taken_at = facts.get()
                db_info = {"migrations": value["migrations"], "counts": value["counts"]}
                st.done("DB facts")
                if q:                  # A-DO-SEARCH (U313): the dashboard's dataset search, also without the script
                    found["hits"], found["n"] = dataset_list.find(lists.get(conn)[0], q)
                    st.done("dataset search")
                sent = central_summary(now["sends"], value, taken_at)
            finally:
                conn.close()
        else:
            sent = central_summary(now["sends"], None, None, db_error)
        runs = now["runs"]
        holders = [m for m in runs if m["images"]["files"]]
        images = {"bytes": sum(m["images"]["bytes"] for m in holders), "holders": holders}
        st.done("central summary")
        out = page(request, "index.html", runs=runs, db_info=db_info, db_error=db_error, images=images,
                   mb=retention.mb, central=central_ready(settings.central), found=found, sent=sent, runs_at=runs_at)
        st.done("template")
        st.end()
        return out

    @app.get("/policy", response_class=HTMLResponse)
    def policy(request: Request):
        """정책 / Policy (A-DO-POLICY, U317, §136): docs/POLICY.md (the copy of Notion "04-1") in full, with the
        version and date, and the dataset names registered so far."""
        text = POLICY_FILE.read_text(encoding="utf-8")
        body, toc = mdlite.render(text)
        names, names_error = [], None
        conn, db_error = db_conn()
        if conn:
            try:
                names = naming.all_names(conn)
            except Exception as e:  # noqa: BLE001 - the page still shows the policy
                names_error = str(e)[:200]
            finally:
                conn.close()
        return page(request, "policy.html", body=body, toc=toc, names=names, names_error=names_error or db_error,
                    policy_version=naming.POLICY_VERSION, policy_date=naming.POLICY_DATE, notion=naming.POLICY_NOTION,
                    sha=hashlib.sha256(text.encode()).hexdigest()[:12])

    @app.get("/find.json")
    def find_json(request: Request):
        """The dashboard's search as you type: the best rows of the one dataset list for ?q= (read only)."""
        q = (request.query_params.get("q") or "").strip()[:200]
        conn, db_error = db_conn()
        if not conn:
            return JSONResponse({"q": q, "hits": [], "n": 0, "error": db_error}, status_code=503)
        try:
            hits, n = dataset_list.find(lists.get(conn)[0], q)
        finally:
            conn.close()
        return JSONResponse({"q": q, "hits": hits, "n": n})

    # ------------------------------------------------------------------ run
    @app.get("/runs/{run_id}", response_class=HTMLResponse)
    def run_page(request: Request, run_id: str):
        """Two actions (Local SCP, approval → Central) and three tables: extracted values, DB rows, DICOM values."""
        run = get_run(run_id)
        meta, plan = run.meta, run.load("plan.json", {}) or {}
        internal = deid_allowed(settings, meta["input_root"])
        pilot = run.load("manifest-pilot.json")
        jobs = list_jobs(settings, run.id, limit=1)
        job = jobs[0] if jobs else None
        active = active_job(settings, run.id)
        editable = (meta["status"] in EDITABLE and meta["status"] not in ("ANALYZING", "ANALYSIS_FAILED")
                    and not active)
        report = run_view(run, "report", lambda: build_report(run, settings)) if plan.get("series") else None
        secs = {s["no"]: s for s in (report or {}).get("sections", []) if s["no"] != 10}
        return page(request, "run.html", run=run, meta=meta, plan=plan, pilot=pilot,
                    pilot_stale=bool(pilot and pilot.get("plan_sha256") != meta.get("plan_sha256")),
                    journals=journals(run), plan_errors=run.load("plan_errors.json", []),
                    blocking=[r[2] for r in (secs.get(4) or {}).get("rows", []) if r[1] == "오류"],
                    registration=run.load("registration.json"), summary=_summary(plan),
                    subjects=sorted({x["subject_key"] for x in plan.get("series", []) if not x.get("excluded")}),
                    job=job, job_log=job_log(settings, job["id"], 15) if job else [], active=active,
                    progress=job_progress(run.dir, active, settings.jobs_dir) if active else None,
                    editable=editable, central=central_ready(settings.central), split_names=SPLIT_NAMES,
                    db_sec=secs.get(7),
                    sample=run_view(run, "sample", lambda: sample_view(run, internal)) if plan.get("series")
                    else {"ready": False},
                    internal=internal, mb=retention.mb,
                    retention={**retention.state(run, meta), "refusal": retention.purge_refusal(meta)},
                    slot=slot_view(run.id),
                    header_secs=[s for s in (report or {}).get("sections", []) if s["no"] == 10 and s["rows"]],
                    cover=run_view(run, "cover", lambda: coverage(run, plan, run.load("manifest.json")))
                    if plan.get("series") else None)

    @app.get("/runs/{run_id}/report", response_class=HTMLResponse)
    def report_page(request: Request, run_id: str, refresh: bool = False):
        run = get_run(run_id)
        report = build_report(run, settings, True) if refresh else run_view(run, "report", lambda: build_report(run, settings))
        return page(request, "report.html", run=run, report=report, titles=TITLES)

    @app.get("/runs/{run_id}/report.json")
    def report_json(run_id: str):
        run = get_run(run_id)
        return run_view(run, "report", lambda: build_report(run, settings))

    @app.get("/runs/{run_id}/metadata")
    def metadata_redirect(run_id: str):
        return RedirectResponse(prefix.url(f"/runs/{get_run(run_id).id}/report#s6"), status_code=301)

    def series_tables(run: Run, which: str) -> dict:
        md = build_metadata(run)
        if not md["ready"]:
            raise HTTPException(404)
        if which == "dicom":
            return {"columns": dicom_columns(), "rows": md["dicom"]["rows"],
                    "filters": ["split", "kind", "pilot", "origin", "check"],
                    "dataset": (md["plan"].get("dataset") or {}).get("name")}
        return {"columns": source_columns(md), "rows": md["rows"], "filters": ["split", "kind", "included", "pilot"],
                "dataset": (md["plan"].get("dataset") or {}).get("name")}

    @app.get("/runs/{run_id}/dicom.json")
    def dicom_json(run_id: str):
        return series_tables(get_run(run_id), "dicom")

    @app.get("/runs/{run_id}/series.json")
    def series_json(run_id: str):
        return series_tables(get_run(run_id), "series")

    @app.get("/runs/{run_id}/dicom.csv")
    def dicom_csv(run_id: str):
        return table_csv(get_run(run_id), "dicom")

    @app.get("/runs/{run_id}/series.csv")
    def series_csv(run_id: str):
        return table_csv(get_run(run_id), "series")

    def table_csv(run: Run, which: str):
        t = series_tables(run, which)
        return _csv([["데이터셋"] + [c["label"] for c in t["columns"]]] +
                    [[t["dataset"]] + [r.get(c["key"]) for c in t["columns"]] for r in t["rows"]],
                    f"{which}-{run.id}.csv")

    preview_cache: dict[str, tuple[float, float, dict]] = {}       # run id -> (read at, seconds it took, result)
    preview_lock = threading.Lock()

    def live_preview(run: Run) -> dict:
        """Table 7 with each row's state in the DB as of now (the report polls this). A full run has ~10^5 rows per
        big table and takes tens of seconds, so one reading serves every request for PREVIEW_TTL seconds, or five
        times as long as it took to read."""
        with preview_lock:
            hit = preview_cache.get(run.id)
            if hit and time.monotonic() - hit[0] < max(PREVIEW_TTL, 5 * hit[1]):
                return hit[2]
            t0 = time.monotonic()
            out = _live_preview(run)
            preview_cache[run.id] = (time.monotonic(), time.monotonic() - t0, out)
            return out

    def _live_preview(run: Run) -> dict:
        conn, err = db_conn()
        mconn, _ = map_conn()
        try:
            return db_preview(run, conn, err, mconn)
        except Exception as e:  # noqa: BLE001 - show without the DB state rather than fail
            return db_preview(run, None, f"DB 비교 실패: {e}")
        finally:
            for c in (conn, mconn):
                if c:
                    c.close()

    @app.get("/runs/{run_id}/records.json")
    def records_json(run_id: str):
        run = get_run(run_id)
        if not (run.load("plan.json") or {}).get("series"):
            raise HTTPException(404)
        out = live_preview(run)
        tables = {}
        for t, v in out["tables"].items():       # the browser gets the first rows; the CSV has them all
            n = len(v["rows"])
            if n > PREVIEW_ROWS:
                v = {**v, "rows": v["rows"][:PREVIEW_ROWS],
                     "note": "; ".join(filter(None, [v.get("note"), f"화면에는 처음 {PREVIEW_ROWS:,}행 (전체 {n:,}행은 CSV)"]))}
            tables[t] = v
        return {**out, "tables": tables}

    @app.get("/runs/{run_id}/records/{table}.csv")
    def records_csv(run_id: str, table: str):
        if table not in TABLES:
            raise HTTPException(404)
        run = get_run(run_id)
        t = live_preview(run)["tables"][table]
        return _csv([[c["label"] for c in t["columns"]]] + [[r.get(c["key"]) for c in t["columns"]] for r in t["rows"]],
                    f"{table}-{run.id}.csv")

    @app.get("/reports", response_class=HTMLResponse)
    def reports_page(request: Request):
        return page(request, "reports.html", rows=dataset_index(settings.runs_dir), columns=INDEX_COLUMNS)

    @app.get("/reports.csv")
    def reports_csv():
        return _csv([INDEX_COLUMNS] + dataset_index(settings.runs_dir), "datasets.csv")

    @app.get("/runs/{run_id}/state.json")
    def run_state(run_id: str):
        run = get_run(run_id)
        job = active_job(settings, run.id)
        if not job and warm_views:
            warm_later(run)                    # the page reloads when the job ends: have its views ready
        return {"status": run.meta["status"], "updated_at": run.meta["updated_at"],
                "job": {"id": job["id"], "kind": job["kind"], "status": job["status"],
                        "log": job_log(settings, job["id"], 8),
                        "progress": job_progress(run.dir, job, settings.jobs_dir)} if job else None}

    @app.get("/jobs", response_class=HTMLResponse)
    def jobs_page(request: Request):
        return page(request, "jobs.html", jobs=list_jobs(settings, limit=200))

    @app.get("/jobs/{job_id}", response_class=HTMLResponse)
    def job_page(request: Request, job_id: str):
        job = next((j for j in list_jobs(settings, limit=10_000) if j["id"] == job_id), None)
        if job is None:
            raise HTTPException(404)
        return page(request, "job.html", job=job, log=job_log(settings, job_id, 2000))

    @app.get("/runs/{run_id}/series/{series_uid}", response_class=HTMLResponse)
    def series_page(request: Request, run_id: str, series_uid: str):
        run = get_run(run_id)
        if not valid_uid(series_uid):
            raise HTTPException(404)
        plan = run.load("plan.json", {})
        s = next((x for x in plan.get("series", []) if x.get("series_uid") == series_uid), None)
        if s is None:
            raise HTTPException(404)
        instances, report, frozen_in = [], None, None
        for name in MANIFESTS.values():
            manifest = run.load(name)
            if manifest and any(i["series_uid"] == series_uid for i in manifest["instances"]):
                instances = [i for i in manifest["instances"] if i["series_uid"] == series_uid]
                report = next((x.get("conversion_report") for x in manifest["series"]
                               if x["series_uid"] == series_uid), None)
                frozen_in = name
                break
        overlays = []
        if s["kind"] in ("nifti", "dicom") and frozen_in:
            m = run.load(frozen_in)
            for x in plan["series"]:
                if x["kind"] == "rtstruct" and x.get("reference") == s["series_key"]:
                    rs = next((i for i in m["instances"] if i["series_uid"] == x["series_uid"]), None)
                    if rs:
                        overlays.append({"sop_uid": rs["sop_uid"], "series_uid": x["series_uid"],
                                         "legend": _overlay(run, rs["path"])["legend"]})
        if s["kind"] != "rtstruct":
            instances = _slice_order(run, instances)
        status = {}
        for j in journals(run):
            for i in instances:
                rec = j["instances"].get(i["sop_uid"])
                if rec:
                    status.setdefault(i["sop_uid"], []).append(f"{j['target_key']}: {rec['status']}")
        geometry = _geometry(run, instances[0]) if instances else None
        return page(request, "series.html", run=run, s=s, purged=run.meta.get("images_purged")
                    if not retention.holds_images(run.dir) else None, instances=[] if s["kind"] == "rtstruct" else instances,
                    rs_instances=instances if s["kind"] == "rtstruct" else [], report=report, delivery=status,
                    frozen_in=frozen_in, overlays=overlays,
                    geometry=geometry, study=next((st for st in plan["studies"] if st["study_uid"] == s["study_uid"]),
                                                  None))

    @app.get("/runs/{run_id}/instances/{sop_uid}.png")
    def slice_png(run_id: str, sop_uid: str, wc: float | None = None, ww: float | None = Query(None, gt=0),
                  rs: str | None = None):
        run = get_run(run_id)
        if not valid_uid(sop_uid) or (rs is not None and not valid_uid(rs)):
            raise HTTPException(404)
        frozen = _frozen(run)
        inst = frozen.get(sop_uid)
        if inst is None:
            raise HTTPException(404)
        path = (run.dir / inst["path"]).resolve()
        if not path.is_relative_to(run.dir.resolve()) or not path.is_file():
            raise HTTPException(404)
        contours = None
        if rs:
            rsi = frozen.get(rs)
            if rsi is None or not rsi["sop_class_uid"].endswith(".481.3"):
                raise HTTPException(404)
            contours = _overlay(run, rsi["path"])["contours"].get(sop_uid, [])
        try:
            png = _render(path, wc, ww, contours)
        except Exception as e:  # noqa: BLE001 - compressed / non-image objects
            return JSONResponse({"detail": f"미리보기 불가: {type(e).__name__}: {e}"}, status_code=422)
        return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})

    # ------------------------------------------------------------------ DB browsing
    @app.get("/central")
    def central_page(request: Request):
        """The former Central tab: its summary is a section of the dashboard now (A-DO-TABS)."""
        return RedirectResponse(prefix.url("/") + "#central", status_code=307)

    def central_summary(sends: list[dict], value: dict | None, taken_at: str | None, err: str | None = None) -> dict:
        """What this system has sent to Central: one row per run (its journal), with what the management DB holds of
        it (`facts`, `taken_at`). A run not registered yet has its name from the plan."""
        held, mods = {}, {}
        for run_label, parts in (value["central"] if value else {}).items():
            about = value["about"].get(run_label)
            for part in parts if about else []:
                key = (run_label, part["target_key"])
                held[key] = {**about, **{k: v for k, v in part.items() if k != "mods"}}
                mods[key] = [{"run_label": run_label, "target_key": part["target_key"], **m} for m in part["mods"]]
        totals = {k: sum(r[k] for r in held.values()) for k in ("n_files", "n_ok", "bytes", "n_series", "n_studies")}
        return {"sends": sends, "held": held, "mods": mods, "totals": totals, "db_error": err, "taken_at": taken_at}

    # ------------------------------------------------------------------ backups
    @app.get("/backups", response_class=HTMLResponse)
    def backups(request: Request):
        return page(request, "backups.html", backups=_backups(settings),
                    log_tail=_log_tail(settings.backup_root / settings.backup_system / "backup.log"))

    register_actions(app, settings, page, get_run)
    lists = dataset_list.ListCache(settings.runs_dir, jobs_dir=settings.jobs_dir, input_roots=settings.input_roots,
                                   connect=db_conn)      # the one dataset list (§78.8), shared by both views
    register_dataset_actions(app, settings, page, db_conn, lists, CATALOGUE_LABELS)
    register_catalog_views(app, page, db_conn, settings.runs_dir, lists, settings=settings)
    browse_ctx = register_browse_views(app, page, db_conn, _csv)
    register_dataset_view(app, settings, page, db_conn, lists)   # 데이터 열람: /tables, /tables/ds/<key> (A-DO-FIND)
    register_db_views(app, settings, page, db_conn, _csv, map_conn, browse_ctx, facts)   # the DB 테이블 page (A-DO-TABS)
    register_catalogue_views(app, settings, page, db_conn, _csv, lists)

    @app.get("/healthz")
    def healthz():
        conn, err = db_conn()
        if conn:
            conn.close()
        return {"ok": True, "db": err or "ok", "runs_dir": str(settings.runs_dir)}

    if warm_views:
        start_warm()
    return app


# ---------------------------------------------------------------------- helpers
def _csv(rows: list[list], filename: str) -> Response:
    buf = io.StringIO()
    csv.writer(buf).writerows([[_cell(v) for v in r] for r in rows])
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "Y" if v else "N"
    if isinstance(v, (list, tuple)):
        return " ".join(_cell(x) for x in v)
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v                      # dataset text must not become a spreadsheet formula
    return str(v)


def _frozen(run: Run) -> dict:
    out = {}
    for name in MANIFESTS.values():
        m = run.load(name)
        for i in (m or {}).get("instances", []):
            out.setdefault(i["sop_uid"], i)
    return out


def _overlay(run: Run, rel: str) -> dict:
    p = (run.dir / rel).resolve()
    if not p.is_relative_to(run.dir.resolve()) or not p.is_file():
        return {"contours": {}, "legend": []}
    return _overlay_cached(str(p), p.stat().st_mtime_ns)


@functools.lru_cache(maxsize=16)
def _overlay_cached(path: str, mtime_ns: int) -> dict:
    return read_overlay(Path(path))


def _summary(plan: dict) -> dict:
    """Counts per split: subjects, CT/MR images, labels; active and left out."""
    rows = defaultdict(lambda: Counter())
    for s in plan.get("series", []):
        split = s.get("split") or (s.get("metadata") or {}).get("split") or "none"
        state = "out" if s.get("excluded") else "in"
        kind = s["modality"] if s["kind"] in ("nifti", "dicom") else "labels"
        rows[split][f"{state}:{kind}"] += 1
        if s["kind"] != "rtstruct":
            rows[split][f"{state}:subjects:{s['subject_key']}"] = 1
    out = {}
    for split, c in rows.items():
        out[split] = {"subjects_in": sum(1 for k in c if k.startswith("in:subjects:")),
                      "subjects_out": sum(1 for k in c if k.startswith("out:subjects:")),
                      **{k: v for k, v in c.items() if ":subjects:" not in k}}
    order = ["train", "validation", "test", "other", "none"]
    return dict(sorted(out.items(), key=lambda kv: order.index(kv[0]) if kv[0] in order else 99))


def _slice_order(run: Run, instances: list[dict]) -> list[dict]:
    def key(i):
        try:
            ds = pydicom.dcmread(run.dir / i["path"], stop_before_pixels=True,
                                 specific_tags=["ImagePositionPatient", "ImageOrientationPatient", "InstanceNumber"])
            iop = [float(v) for v in ds.ImageOrientationPatient]
            normal = np.cross(iop[:3], iop[3:])
            return (0, float(np.dot(normal, [float(v) for v in ds.ImagePositionPatient])))
        except Exception:  # noqa: BLE001 - no geometry: fall back to instance number
            return (1, i.get("instance_number") or 0)
    if len(instances) > 2000:            # keep the page fast on huge series
        return sorted(instances, key=lambda i: i.get("instance_number") or 0)
    return sorted(instances, key=key)


def _geometry(run: Run, inst: dict) -> dict:
    try:
        ds = retention.header(run, inst["path"])
    except Exception:  # noqa: BLE001
        return {}
    out = {}
    for tag in ("Rows", "Columns", "PixelSpacing", "SliceThickness", "ImageOrientationPatient", "PatientPosition",
                "WindowCenter", "WindowWidth", "RescaleSlope", "RescaleIntercept", "PhotometricInterpretation"):
        if tag in ds and ds.get(tag) not in (None, ""):
            v = ds.get(tag)
            out[tag] = [str(x) for x in v] if isinstance(v, pydicom.multival.MultiValue) else str(v)
    iop = ds.get("ImageOrientationPatient")
    if iop is not None and len(iop) == 6:
        normal = np.cross([float(x) for x in iop[:3]], [float(x) for x in iop[3:]])
        axis = int(np.argmax(np.abs(normal)))
        out["plane"] = ["sagittal", "coronal", "axial"][axis]
        row, col = [float(x) for x in iop[:3]], [float(x) for x in iop[3:]]
        out["screen_right"], out["screen_down"] = _lps_dir(row), _lps_dir(col)
        opposite = {"L": "R", "R": "L", "P": "A", "A": "P", "S": "I", "I": "S"}
        right, down = out["screen_right"][:1], out["screen_down"][:1]
        if right and down:
            out["edges"] = {"l": opposite[right], "r": right, "t": opposite[down], "b": down}
    return out


def _lps_dir(v) -> str:
    names = [("L", "R"), ("P", "A"), ("S", "I")]
    return "".join(names[a][0 if v[a] > 0 else 1] for a in sorted(range(3), key=lambda a: -abs(v[a])) if abs(v[a]) > 0.3)


def _render(path: Path, wc, ww, contours=None) -> bytes:
    from PIL import Image, ImageDraw
    ds = pydicom.dcmread(path)
    arr = ds.pixel_array.astype(np.float64)
    if arr.ndim == 3 and ds.get("SamplesPerPixel", 1) == 1:
        arr = arr[arr.shape[0] // 2]
    if arr.ndim != 2:
        raise ValueError(f"2D 단일 채널이 아님 (shape {arr.shape})")
    arr = arr * float(ds.get("RescaleSlope", 1) or 1) + float(ds.get("RescaleIntercept", 0) or 0)
    if wc is None or ww is None:
        lo, hi = np.percentile(arr, [0.5, 99.5])
        wc, ww = (lo + hi) / 2, max(hi - lo, 1.0)
    img = np.clip((arr - (wc - ww / 2)) / ww, 0, 1) * 255
    if ds.get("PhotometricInterpretation") == "MONOCHROME1":
        img = 255 - img
    out = Image.fromarray(img.astype(np.uint8), mode="L")
    if contours:
        out = out.convert("RGB")
        draw = ImageDraw.Draw(out)
        ipp = np.array([float(v) for v in ds.ImagePositionPatient])
        iop = [float(v) for v in ds.ImageOrientationPatient]
        row_dir, col_dir = np.array(iop[:3]), np.array(iop[3:])
        dr, dc = (float(v) for v in ds.PixelSpacing)          # row spacing, column spacing
        for color, pts in contours:
            col = (pts - ipp) @ row_dir / dc
            row = (pts - ipp) @ col_dir / dr
            xy = [(float(c), float(r)) for c, r in zip(col, row)]
            if len(xy) >= 2:
                draw.line(xy + [xy[0]], fill=tuple(color), width=1)
    buf = io.BytesIO()
    out.save(buf, format="PNG", optimize=False)
    return buf.getvalue()


def _backups(settings: Settings) -> list[dict]:
    base = settings.backup_root / settings.backup_system
    out = []
    try:
        dirs = sorted((d for d in base.iterdir() if d.is_dir() and DATE_RE.fullmatch(d.name)), reverse=True)
    except OSError:
        return out
    for d in dirs:
        try:
            m = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            m = {"ok": False, "error": "manifest.json 없음/손상"}
        out.append({"date": d.name, "ok": m.get("ok"), "finished_at": m.get("finished_at"),
                    "duration_s": m.get("duration_s"), "total_bytes": sum(f.get("size", 0) for f in m.get("files", [])),
                    "files": m.get("files", []), "db_counts": m.get("db_counts"), "commit": m.get("commit"),
                    "error": m.get("error")})
    return out


def _log_tail(path: Path, n: int = 30) -> list[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()[-n:]
    except OSError:
        return []


__all__ = ["create_app", "RunError"]
