"""The few fields the list pages need from a run's large files, without parsing the files again (2026-12-28).

A published run's plan, manifest and journal are tens of MB each; with 50 of them the dashboard parsed 2.7 GB of JSON
per load. A summary is kept in memory and in `<runtime>/summaries/<run>/` (derived data: safe to delete, not backed
up) and is used only while the source file has the same mtime and size. Small files are read directly.
"""
from __future__ import annotations

import copy
import json
import os
import threading
from collections import Counter
from pathlib import Path

from .util import read_json

SMALL = 256 * 1024
VERSION = 1                 # raise it when a summary's fields change
_mem: dict[tuple[str, str], tuple[list, object]] = {}


def _kept(store: Path, mark: list):
    """The stored value if it was made under the same mark, else None."""
    try:
        kept = json.loads(store.read_text(encoding="utf-8"))
        return kept["value"] if kept["mark"] == mark else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _keep(store: Path, mark: list, value) -> None:
    try:                                # the web and the worker may both write it: own temp name, atomic rename
        store.parent.mkdir(parents=True, exist_ok=True)
        tmp = store.with_name(f"{store.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps({"mark": mark, "value": value}, ensure_ascii=False), encoding="utf-8")
        tmp.replace(store)
    except OSError:
        pass                            # only a head start


def _cached(path: Path, kind: str, fn):
    """fn(content of `path`), or None when the file does not exist. The caller gets its own copy."""
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    if st.st_size <= SMALL:
        return fn(read_json(path) or {})
    mark = [VERSION, st.st_mtime_ns, st.st_size]        # taken before reading: a later change is seen next time
    key = (str(path), kind)
    hit = _mem.get(key)
    if hit is None or hit[0] != mark:
        run_dir = path.parent if path.parent.name != "transfers" else path.parent.parent
        store = run_dir.parent.parent / "summaries" / run_dir.name / f"{path.stem}.{kind}.json"
        kept = _kept(store, mark)
        if kept is not None:
            hit = (mark, kept)
        else:
            hit = (mark, fn(read_json(path) or {}))
            _keep(store, mark, hit[1])
        _mem[key] = hit
    return copy.deepcopy(hit[1])


def plan_head(run_dir: Path) -> dict:
    """{dataset, pilot_subjects, subjects_active} of plan.json; {} without a plan."""
    return _cached(Path(run_dir) / "plan.json", "head", lambda p: {
        "dataset": p.get("dataset") or {},
        "pilot_subjects": (p.get("pilot") or {}).get("subjects") or [],
        "subjects_active": len({s.get("subject_key") for s in p.get("series") or []
                                if not s.get("excluded") and s.get("kind") != "rtstruct"})}) or {}


def plan_size(run_dir: Path) -> dict | None:
    """{cases, series}: what the plan takes in (excluded series left out); None without a plan."""
    def size(p: dict) -> dict:
        series = [s for s in p.get("series") or [] if not s.get("excluded")]
        return {"cases": len({s.get("subject_key") for s in series}), "series": len(series)}
    return _cached(Path(run_dir) / "plan.json", "size", size)


def manifest_instances(run_dir: Path) -> int | None:
    """Number of frozen instances; None without a manifest."""
    return _cached(Path(run_dir) / "manifest.json", "n", lambda m: len(m.get("instances") or []))


def journal_head(path: Path) -> dict | None:
    """A transfer journal without its per-instance records: target, scope, answers per status, sessions."""
    def head(j: dict) -> dict:
        sessions, inst = j.get("sessions") or [], j.get("instances") or {}
        return {"target_key": j.get("target_key"), "scope": j.get("scope", "full"), "files": len(inst),
                "counts": dict(Counter(r.get("status") for r in inst.values())), "sessions": len(sessions),
                "started_at": sessions[0].get("started_at") if sessions else None,
                "finished_at": sessions[-1].get("finished_at") if sessions else None} if j else {}
    return _cached(Path(path), "head", head) or None


def journal_heads(run_dir: Path) -> list[dict]:
    return [h for h in (journal_head(p) for p in sorted((Path(run_dir) / "transfers").glob("*.json"))) if h]


def central_db(conn, runs_dir: Path, files: dict) -> dict[str, list[dict]]:
    """{run label: [{target_key, n_files, n_ok, bytes, n_series, n_studies, mods: [{modality, n}]}]}: what the
    management DB holds of each run's Central publication. Kept per run while the run's files (`files`: {run label:
    marks of its journal, run.json, registration.json}) and its number of transfer rows are the same: the join over
    all 1.8 million transfers took minutes, a finished run's part never changes."""
    from .db import query
    base = (" FROM transfer_results t JOIN instances i ON i.sop_uid=t.sop_uid"
            " JOIN series se ON se.series_uid=i.series_uid WHERE t.run_uuid=%s AND t.target_key=%s")
    n_rows: dict[tuple, dict] = {}
    for r in query(conn, "SELECT t.run_uuid, t.target_key, COUNT(*) AS n FROM transfer_results t"
                         " GROUP BY t.run_uuid, t.target_key"):
        if r["target_key"].startswith("central:"):
            n_rows.setdefault(r["run_uuid"], {})[r["target_key"]] = int(r["n"])
    out = {}
    for run in query(conn, "SELECT run_uuid, run_label FROM ingest_runs"):
        uuid, label = run["run_uuid"], run["run_label"]
        if uuid not in n_rows:
            continue
        mark = [VERSION, uuid, n_rows[uuid], files.get(label)]
        store = Path(runs_dir).parent / "summaries" / Path(label).name / "central_db.json"
        parts = _kept(store, mark)
        if parts is None:
            parts = []
            for target in sorted(n_rows[uuid]):
                t = query(conn, "SELECT COUNT(*) AS n_files, SUM(t.status IN ('accepted','warning')) AS n_ok,"
                                " SUM(i.size_bytes) AS bytes, COUNT(DISTINCT se.series_uid) AS n_series,"
                                " COUNT(DISTINCT se.study_uid) AS n_studies" + base, (uuid, target))[0]
                mods = query(conn, "SELECT se.modality, COUNT(DISTINCT se.series_uid) AS n" + base +
                                   " GROUP BY se.modality ORDER BY n DESC", (uuid, target))
                parts.append({"target_key": target, **{k: int(v or 0) for k, v in t.items()},
                              "mods": [{"modality": m["modality"], "n": int(m["n"])} for m in mods]})
            _keep(store, mark, parts)
        out[label] = parts
    return out
