"""Clear the converted copies of a bulk-upload run that stopped BEFORE anything went to Central, so the dataset can be planned again.
The user allowed this on 2026-12-24 for the public bulk upload only ("지우고, 앞으로도 허용"). retention.py refuses an approved run; this is
the one exception, and it checks for itself: a PUBLIC_ run approved by the bulk order, no Central journal, no instance row for Central.
The record (plan, approval, journals, first headers) stays. `python discard.py RUN`"""
import sys
from pathlib import Path
ROOT = next(p for p in Path(__file__).resolve().parents if (p / "dataops").is_dir()); sys.path.insert(0, str(ROOT))
from dataops import retention
from dataops.config import load_settings
from dataops.local_send import journals
from dataops.runs import Run

def refusal(run):
    m = run.meta; plan = run.load("plan.json") or {}
    if m.get("status") not in ("PLANNED", "PILOT_READY", "PILOT_SENT", "PILOT_PARTIAL", "PILOT_FAILED", "APPROVED", "PREPARED"): return f"status {m.get('status')}"
    if plan.get("dataset", {}).get("origin") != "public": return "not a public dataset"
    if m.get("approval") and "사용자 지시 2026-12-23" not in str(m["approval"]): return "not approved by the bulk order"
    if any((j.get("target") or {}).get("kind") == "central" or str(j.get("target_key", "")).startswith("central") for j in journals(run)) or list((run.dir / "transfers").glob("central*")): return "something was sent to Central"
    return None

def main(rid):
    run = Run(load_settings().runs_dir, rid); why = refusal(run)
    if why: sys.exit(f"NOT cleared: {why}")
    keep = retention.purge_refusal; retention.purge_refusal = lambda meta: None if meta.get("run_id", rid) == rid else keep(meta)
    try: r = retention.purge_images(run, "Central 전송 전에 멈춘 run, 새로 만들기 위해 정리 (사용자 허용 2026-12-24)", by="ai-platform-dataops")
    finally: retention.purge_refusal = keep
    print("cleared", rid, r["files"], "files", retention.mb(r["bytes"]))
if __name__ == "__main__": main(sys.argv[1])
