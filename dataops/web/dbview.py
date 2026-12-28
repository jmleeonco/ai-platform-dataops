"""The DB 테이블 page (A-DO-TABS, U319): one read-only page for the management DB. A compact line (schema, migrations,
live) on top, a picker of every table of public_dataops with its row count (the two joined views of the former 표 tab
first), the picked table as a plain grid (every column, sort, text filter, exact filters, paging, CSV of the current
filter) or the picked joined view, and the structure of the old DB (기존 DB) as a collapsed section at the bottom. The
pseudonymisation map DB's tables are listed with their counts only, marked hidden: their rows are the
re-identification key. The row view follows foreign keys up (parent rows) and down (child rows). Every view is live:
it polls /db/state.json and re-renders itself when a table it shows changes. Only SELECTs; table and column names
come from information_schema and are whitelisted, values are always bound parameters. The old URLs (/db, /db/<table>,
/legacy, /browse) redirect here."""
from __future__ import annotations

import json
import re
from urllib.parse import quote, urlencode

from fastapi import HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from .. import db as dbmod
from .. import legacy_db
from .actions import checked_form
from .browse import VIEW_PREFIX, VIEWS
from .prefix import url
from ..util import now_iso

PAGE_SIZES = (25, 50, 100, 200)
LIVE_SECONDS = 5
CSV_LIMIT = 100_000
RESERVED = {"q", "sort", "dir", "p", "n", "t", "legacy", "msg", "err"}
TABLE_DESC = {
    "datasets": "공개 데이터셋 (이름·출처·라이선스·상업적 이용)",
    "subjects": "데이터셋별 대상자 (원본 키 → PatientID)",
    "studies": "대상자별 검사 (Study UID)",
    "series": "검사별 시리즈 (Modality·설명·메타데이터·인스턴스 수)",
    "dataset_series": "데이터셋과 시리즈의 소속 관계",
    "ingest_runs": "등록 실행 (plan·승인 기록·manifest)",
    "instances": "DICOM 파일 (SOP UID·산출물 경로·해시·원본 파일)",
    "transfer_results": "SOP별 전송 결과 (대상·상태·시도 횟수)",
    "external_mappings": "외부 시스템의 데이터셋 ID 매핑",
    "schema_migrations": "적용된 DB migration",
    "dataset_names": "데이터셋명 등록부 (정책 v1.1 — 이름·별칭·출처·공개/사내·메타데이터)",
    "case_id_map": "바꾼 케이스 ID의 원래 값 (정책 v1.0~)",
    "catalog_entries": "감수 데이터셋 목록 (카탈로그 항목)",
    "catalog_folders": "NAS 폴더 (읽기 전용 스캔)",
    "catalog_matches": "카탈로그 항목 ↔ NAS 폴더 연결",
    "catalog_dataset_links": "카탈로그 항목 ↔ 등록 데이터셋 연결",
    "catalog_imports": "목록(xlsx) 가져오기 기록",
    "catalog_edits": "카탈로그 손 수정 기록",
    "roi_reviews": "데이터셋 × ROI 검토 (사람이 정한 상태·사유·표준 이름; 없음 = 미검토)",
    "roi_review_history": "ROI 검토 변경 기록 (누가·언제·이전 → 새 값)",
    "roi_stats": "데이터셋 × ROI 자동 수치 (빈 윤곽·부피·슬라이스 수; 상태는 바꾸지 않음)",
    "roi_stat_runs": "ROI 자동 수치 계산 기록 (데이터셋마다 마지막 한 번)",
    "deid_runs": "가명화한 run (가명화 방식·접두어) — 가명 대응 DB",
    "deid_subject_mappings": "원본 PatientID ↔ 가명 PatientID — 가명 대응 DB",
    "deid_series_mappings": "원본 Series/Study UID·경로 ↔ 보낸 Series UID — 가명 대응 DB",
    "deid_instance_mappings": "원본 SOP UID·파일 경로 ↔ 보낸 SOP UID — 가명 대응 DB",
}
SOFT_FKS = {("series", "first_run_uuid"): ("ingest_runs", "run_uuid")}   # links without a DB constraint
CHAIN = ["datasets", "subjects", "studies", "series", "instances", "transfer_results"]
FIRST = CHAIN + ["dataset_series", "ingest_runs", "external_mappings", "dataset_names", "case_id_map"]
T_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")         # a table name or view-<name>
HIDDEN_NOTE = "원본 ↔ 가명 대응(재식별 키)이라 이 화면에서는 내용을 보이지 않습니다. 행 수만 표시합니다."
TEXTY = ("char", "varchar", "text", "tinytext", "mediumtext", "longtext", "json", "enum")


def all_tables(conn) -> list[str]:
    """Every base table of the connected schema: the data chain first, the rest by name, schema_migrations last."""
    names = [r["t"] for r in dbmod.query(conn, "SELECT TABLE_NAME t FROM information_schema.TABLES"
                                               " WHERE TABLE_SCHEMA=DATABASE() AND TABLE_TYPE='BASE TABLE'")]
    first = [t for t in FIRST if t in names]
    rest = sorted(t for t in names if t not in first and t != "schema_migrations")
    return first + rest + (["schema_migrations"] if "schema_migrations" in names else [])


def schema(conn, browsable: list[str] = dbmod.BROWSABLE) -> dict:
    """{table: {"columns": [...], "types": {col: data_type}, "pk": [...], "fks": {col: (table, col)},
    "children": [(child_table, child_col, col)]}} for the browsable tables."""
    cols = dbmod.query(conn, "SELECT TABLE_NAME t, COLUMN_NAME c, DATA_TYPE d, COLUMN_TYPE ct, IS_NULLABLE n,"
                             " COLUMN_KEY k FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE()"
                             " ORDER BY TABLE_NAME, ORDINAL_POSITION")
    fks = dbmod.query(conn, "SELECT TABLE_NAME t, COLUMN_NAME c, REFERENCED_TABLE_NAME rt, REFERENCED_COLUMN_NAME rc"
                            " FROM information_schema.KEY_COLUMN_USAGE WHERE TABLE_SCHEMA=DATABASE()"
                            " AND REFERENCED_TABLE_NAME IS NOT NULL")
    pks = dbmod.query(conn, "SELECT TABLE_NAME t, COLUMN_NAME c FROM information_schema.KEY_COLUMN_USAGE"
                            " WHERE TABLE_SCHEMA=DATABASE() AND CONSTRAINT_NAME='PRIMARY' ORDER BY ORDINAL_POSITION")
    out = {t: {"columns": [], "types": {}, "column_info": [], "pk": [], "fks": {}, "children": []}
           for t in browsable}
    for r in cols:
        if r["t"] in out:
            out[r["t"]]["columns"].append(r["c"])
            out[r["t"]]["types"][r["c"]] = r["d"]
            out[r["t"]]["column_info"].append(r)
    for r in pks:
        if r["t"] in out:
            out[r["t"]]["pk"].append(r["c"])
    fks = fks + [{"t": t, "c": c, "rt": rt, "rc": rc} for (t, c), (rt, rc) in SOFT_FKS.items()]
    for r in fks:
        if r["t"] in out and r["rt"] in out and r["c"] in out[r["t"]]["types"]:
            out[r["t"]]["fks"][r["c"]] = (r["rt"], r["rc"])
            out[r["rt"]]["children"].append((r["t"], r["c"], r["rc"]))
    return {t: v for t, v in out.items() if v["columns"]}


def _where(meta: dict, params: dict, q: str) -> tuple[str, list, dict]:
    clauses, args, filters = [], [], {}
    for col, val in params.items():
        if col in meta["columns"] and col not in RESERVED:
            clauses.append(f"`{col}` <=> %s" if val != "NULL" else f"`{col}` IS NULL")
            if val != "NULL":
                args.append(val)
            filters[col] = val
    if q:
        texty = [c for c in meta["columns"] if meta["types"][c] in TEXTY]
        if texty:
            clauses.append("(" + " OR ".join(f"`{c}` LIKE %s" for c in texty) + ")")
            args += [f"%{q}%"] * len(texty)
    return (" WHERE " + " AND ".join(clauses)) if clauses else "", args, filters


def fk_href(sch: dict, fk, value) -> str | None:
    """Row page of the referenced row when the reference is its whole primary key, else a filtered list."""
    if not fk or value is None:
        return None
    rt, rc = fk
    if sch.get(rt, {}).get("pk") == [rc]:
        return url(f"/db/{rt}/row?") + urlencode({rc: str(value)})
    return table_url(rt, **{rc: str(value)})


def table_url(table: str, **filters) -> str:
    return url("/tables/raw?") + urlencode({"t": table, **filters})


def live_sig(marks: dict, tables: list[str]) -> str:
    """What dblive.js compares: the change marks of the tables a page shows, in page order."""
    return ";".join(marks.get(t, "") for t in tables)


def _display(v, limit=160):
    if v is None:
        return None
    if isinstance(v, (bytes, bytearray)):
        return v.decode("utf-8", "replace")
    s = str(v)
    return s if len(s) <= limit else s[:limit] + " …"


def _pretty(v):
    if isinstance(v, str) and v[:1] in "{[":
        try:
            return json.dumps(json.loads(v), ensure_ascii=False, indent=2, sort_keys=True)
        except ValueError:
            pass
    return None if v is None else str(v)


def register_db_views(app, settings, page, db_conn, to_csv, map_conn=None, browse_ctx=None, facts=None):
    """map_conn(): (connection, error) of the pseudonymisation map DB — only its row counts are read (hidden tables).
    browse_ctx(request, vname): the context of a joined view (browse.py). facts: the web's kept row counts (kept.py);
    the overview and its live poll read the same ones, so the poll reloads the page exactly when they were renewed."""
    def row_counts(conn, tables) -> tuple[dict, str]:
        value, at = facts.get()
        new = [t for t in tables if t not in value["counts"]]            # a table made since (a migration)
        return {**value["counts"], **(dbmod.table_counts(conn, new) if new else {})}, at

    def open_db():
        conn, err = db_conn()
        if conn is None:
            raise _NoDb(err)
        return conn

    def is_map(table) -> bool:
        return table in dbmod.DEID_TABLES

    @app.exception_handler(_NoDb)
    async def no_db(request: Request, exc: _NoDb):
        return page(request, "raw.html", **{**_empty(), **legacy_ctx(), "db_error": exc.message,
                                               "legacy_open": request.query_params.get("legacy") == "1"})

    def table_meta(conn, table) -> tuple[dict, dict]:
        sch = schema(conn, all_tables(conn))
        if table not in sch:
            raise HTTPException(404)
        return sch, sch[table]

    def live(conn, tables, exact=True) -> dict:
        return {"tables": ",".join(tables), "exact": int(exact), "every": LIVE_SECONDS, "at": now_iso(),
                "sig": live_sig(dbmod.change_marks(conn, tables, exact), tables)}

    def hidden(request, table):
        return page(request, "raw.html", **{**_empty(), **legacy_ctx(), "db_error": None, "kind": "hidden",
                                               "t": table, "hidden_note": HIDDEN_NOTE}, status_code=403)

    def again(path: str, request: Request, **extra) -> RedirectResponse:
        """A former URL answers with a redirect to its place on the DB 테이블 page (the hub frames deep links)."""
        rest = [(k, v) for k, v in request.query_params.multi_items() if k not in extra]
        return RedirectResponse(url(path + "?") + urlencode([*extra.items(), *rest]), status_code=307)

    # ------------------------------------------------------------------ former URLs
    @app.get("/legacy")
    def legacy_page(request: Request):
        return RedirectResponse(url("/tables/raw?") + urlencode({"legacy": 1, **dict(request.query_params)}) + "#legacy",
                                status_code=307)

    @app.post("/legacy/refresh")
    async def legacy_refresh(request: Request):
        await checked_form(request)
        try:
            snap = legacy_db.refresh(settings.legacy_db, settings.runtime_dir)
        except legacy_db.LegacyError as e:
            return RedirectResponse(url(f"/tables/raw?legacy=1&err={quote(str(e))}#legacy"), status_code=303)
        msg = f"{len(snap['tables'])}개 테이블 구조를 읽었습니다 ({snap['host']}, {snap['version']})"
        return RedirectResponse(url(f"/tables/raw?legacy=1&msg={quote(msg)}#legacy"), status_code=303)

    @app.get("/db")
    def db_overview(request: Request):
        return again("/tables/raw", request)

    @app.get("/db/state.json")
    def db_state(t: str = "", exact: int = 0):
        asked = [x for x in t.split(",") if x]
        marks = {}
        for in_map in (False, True):
            if in_map and not (map_conn and (not asked or any(is_map(x) for x in asked))):
                continue
            if not in_map and asked and all(is_map(x) for x in asked):
                continue
            conn, err = map_conn() if in_map else db_conn()
            if conn is None:
                if in_map and not asked:
                    continue
                return JSONResponse({"error": err, "checked_at": now_iso()})
            try:
                known = dbmod.DEID_TABLES if in_map else all_tables(conn)
                tables = [x for x in asked if x in known and is_map(x) == in_map] if asked else \
                    [x for x in known if is_map(x) == in_map]
                if in_map or exact:
                    marks.update(dbmod.change_marks(conn, tables, bool(exact) and not in_map))
                else:
                    counts, _ = row_counts(conn, tables)
                    marks.update({x: str(counts[x]) for x in tables})
            except Exception as e:  # noqa: BLE001 - the page shows it and keeps polling
                return JSONResponse({"error": str(e)[:300], "checked_at": now_iso()})
            finally:
                conn.close()
        return {"marks": marks, "checked_at": now_iso()}

    def select(request, table, q, sort, dir, p, n, limit=None):
        conn = open_db()
        try:
            sch, meta = table_meta(conn, table)
            where, args, filters = _where(meta, dict(request.query_params), q)
            order_col = sort if sort in meta["columns"] else (meta["pk"][0] if meta["pk"] else meta["columns"][0])
            order = f" ORDER BY `{order_col}` {'DESC' if dir == 'desc' else 'ASC'}"
            total = dbmod.query(conn, f"SELECT COUNT(*) AS n FROM `{table}`{where}", args)[0]["n"]
            lim = limit or n
            rows = dbmod.query(conn, f"SELECT * FROM `{table}`{where}{order} LIMIT {int(lim)} OFFSET %s",
                               [*args, 0 if limit else (p - 1) * n])
            lv = None if limit else live(conn, [table])
        finally:
            conn.close()
        return sch, meta, rows, total, filters, order_col, lv

    @app.get("/db/{table}.csv")
    def db_table_csv(request: Request, table: str, q: str = "", sort: str = "", dir: str = "asc"):
        if is_map(table):
            raise HTTPException(403, HIDDEN_NOTE)
        sch, meta, rows, total, filters, _, _ = select(request, table, q, sort, dir, 1, 0, limit=CSV_LIMIT)
        return to_csv([meta["columns"]] + [[_display(r[c], 10**9) for c in meta["columns"]] for r in rows],
                      f"{table}.csv")

    @app.get("/db/{table}")
    def db_table(request: Request, table: str):
        if not dbmod.NAME_RE.fullmatch(table):
            raise HTTPException(404)
        return again("/tables/raw", request, t=table)

    def table_ctx(request: Request, table: str, q: str, sort: str, dir: str, p: int, n: int) -> dict:
        n = n if n in PAGE_SIZES else 50
        sch, meta, rows, total, filters, order_col, lv = select(request, table, q, sort, dir, p, n)
        base = {"t": table, **filters, **({"q": q} if q else {})}

        def link(**kw):
            return url("/tables/raw?") + urlencode({**base, "sort": order_col, "dir": dir, "n": n, **kw})
        cells = [[{"col": c, "text": _display(r[c]), "href": fk_href(sch, meta["fks"].get(c), r[c]),
                   "raw": None if r[c] is None else str(r[c])} for c in meta["columns"]] for r in rows]
        pk_links = [urlencode({k: str(r[k]) for k in meta["pk"]}) if meta["pk"] else None for r in rows]
        return dict(table=table, meta=meta, tdesc=TABLE_DESC.get(table, ""), cells=cells, pk_links=pk_links,
                    total=total, p=p, n=n, pages=max(1, -(-total // n)), q=q, filters=filters, sort=order_col,
                    dir=dir, link=link, page_sizes=PAGE_SIZES, live=lv,
                    csv_link=url(f"/db/{table}.csv?") + urlencode({k: v for k, v in base.items() if k != "t"}
                                                                  | {"sort": order_col, "dir": dir}))

    def legacy_ctx() -> dict:
        snap = legacy_db.load(settings.runtime_dir)
        new_types, new_db, conn, err = {}, None, *db_conn()
        if conn is not None:
            try:
                sch = schema(conn)
                new_types = {f"{t}.{c['c']}": c["ct"] for t, meta in sch.items() for c in meta["column_info"]}
                new_db = {"migrations": dbmod.migration_status(conn), "counts": dbmod.table_counts(conn)}
            finally:
                conn.close()
        return dict(snap=snap, v=legacy_db.view(snap, new_types), known=legacy_db.KNOWN,
                    configured=legacy_db.configured(settings.legacy_db), cfg=settings.legacy_db,
                    new_db=new_db, new_db_error=err)

    # ------------------------------------------------------------------ the DB 테이블 page
    @app.get("/tables/raw", response_class=HTMLResponse)
    def tables_page(request: Request, t: str = "", q: str = "", sort: str = "", dir: str = "asc",
                    p: int = Query(1, ge=1), n: int = Query(50)):
        if t and not T_RE.fullmatch(t):
            raise HTTPException(404)
        conn = open_db()
        try:
            tables = all_tables(conn)
            counts, counted_at = row_counts(conn, tables)
            counts = {x: counts[x] for x in tables}
            migrations = dbmod.migration_status(conn)
            sch = schema(conn, tables) if not t else None
            lv = None if t else {"tables": ",".join(tables), "exact": 0, "every": LIVE_SECONDS, "at": now_iso(),
                                 "sig": live_sig({x: str(n_) for x, n_ in counts.items()}, tables)}
        finally:
            conn.close()
        deid = {"tables": dbmod.DEID_TABLES, "counts": {}, "error": None}
        mconn, deid["error"] = map_conn() if map_conn else (None, "가명 대응 DB 설정 없음")
        if mconn is not None:
            try:
                deid["counts"] = dbmod.table_counts(mconn, dbmod.DEID_TABLES)
                deid["migrations"] = dbmod.migration_status(mconn, dbmod.DEIDMAP_MIGRATIONS_DIR)
            except Exception as e:  # noqa: BLE001 - shown on the page
                deid["error"] = str(e)[:300]
            finally:
                mconn.close()
        ctx = dict(t=t, tables=tables, counts=counts, counted_at=counted_at, migrations=migrations, deid=deid, table_desc=TABLE_DESC,
                   views=VIEWS, view_prefix=VIEW_PREFIX, legacy_open=request.query_params.get("legacy") == "1",
                   db_error=None, kind="overview", sch=sch, live=lv)
        if ctx["legacy_open"]:                      # 기존 DB is read when that section is opened (legacy.js)
            ctx.update(legacy_ctx())
        if t.startswith(VIEW_PREFIX) and t[len(VIEW_PREFIX):] in VIEWS and browse_ctx:
            ctx.update(kind="view", **browse_ctx(request, t[len(VIEW_PREFIX):]))
        elif is_map(t):
            ctx.update(kind="hidden", hidden_note=HIDDEN_NOTE)
            return page(request, "raw.html", **ctx, status_code=403)
        elif t in tables:
            ctx.update(kind="table", **table_ctx(request, t, q, sort, dir, p, n))
        elif t:
            raise HTTPException(404)
        return page(request, "raw.html", **ctx)

    @app.get("/db/{table}/row", response_class=HTMLResponse)
    def db_row(request: Request, table: str):
        if is_map(table):
            return hidden(request, table)
        conn = open_db()
        try:
            sch, meta = table_meta(conn, table)
            key = {k: request.query_params.get(k) for k in meta["pk"]}
            if not meta["pk"] or any(v is None for v in key.values()):
                raise HTTPException(404)
            rows = dbmod.query(conn, f"SELECT * FROM `{table}` WHERE " +
                               " AND ".join(f"`{k}`=%s" for k in key), list(key.values()))
            if not rows:
                raise HTTPException(404)
            row = rows[0]
            children = []
            for child, ccol, pcol in meta["children"]:
                cnt = dbmod.query(conn, f"SELECT COUNT(*) AS n FROM `{child}` WHERE `{ccol}`=%s", (row[pcol],))[0]["n"]
                children.append({"table": child, "col": ccol, "n": cnt, "href": table_url(child, **{ccol: str(row[pcol])})})
            lv = live(conn, [table] + sorted({c[0] for c in meta["children"]} - {table}))
        finally:
            conn.close()
        fields = [{"col": c, "type": meta["types"][c], "value": _pretty(row[c]),
                   "href": fk_href(sch, meta["fks"].get(c), row[c]), "fk": meta["fks"].get(c)}
                  for c in meta["columns"]]
        return page(request, "db_row.html", table=table, desc=TABLE_DESC.get(table, ""), key=key, fields=fields,
                    children=children, live=lv)


def _empty() -> dict:
    """The DB 테이블 page's context when the DB cannot be read."""
    return dict(t="", tables=[], counts={}, migrations=None, deid={"tables": [], "counts": {}, "error": None},
                table_desc=TABLE_DESC, views=VIEWS, view_prefix=VIEW_PREFIX, legacy_open=False, kind="overview", sch=None,
                live=None, snap=None, v=None, known=None, configured=False, cfg=None, new_db=None, new_db_error=None)


class _NoDb(Exception):
    def __init__(self, message):
        self.message = message
