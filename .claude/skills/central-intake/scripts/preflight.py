"""Read-only preflight of one dataset folder before a Central intake. Writes nothing, sends nothing.

Usage (repo root, env loaded): PYTHONPATH=. python .claude/skills/central-intake/scripts/preflight.py <folder> [--seconds 30]
Prints facts, then OK / CHECK / STOP lines. Exit code: 0 = no STOP, 1 = STOP, 2 = usage or folder problem.
"""
import argparse
import collections
import csv
import io
import os
import random
import re
import shutil
import sys
import time
from pathlib import Path

from dataops import db, nfs
from dataops.catalogue import ROOTS
from dataops.config import load_settings
from dataops.inventory import read_dicom_header

DICOM_EXT = {".dcm", ".ima", ""}
NIFTI_EXT = {".nii", ".nii.gz"}
NOT_YET = {".mha", ".mhd", ".nrrd", ".seg.nrrd"}
ARCHIVE = {".zip", ".tar", ".tar.gz", ".tgz", ".7z"}
UID_COLUMNS = ("series uid", "series instance uid", "seriesinstanceuid", "series id")
SAMPLE = 60


def ext(name: str) -> str:
    n = name.lower()
    for e in (".nii.gz", ".seg.nrrd", ".tar.gz"):
        if n.endswith(e):
            return e
    e = os.path.splitext(n)[1]
    return e if 0 < len(e) <= 6 and not e[1:].isdigit() else ""


def walk(root: str, seconds: float):
    """(counts per extension, bytes, sample paths per extension, unreadable dirs, complete?) in random folder order."""
    end, stack = time.time() + seconds, [root]
    count, size, keep, bad = collections.Counter(), 0, collections.defaultdict(list), 0
    while stack:
        if time.time() > end:
            return count, size, keep, bad, False
        d = stack.pop(random.randrange(len(stack)))
        try:
            with os.scandir(d) as it:
                here = collections.Counter()
                for e in it:
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
                        continue
                    x = ext(e.name)
                    count[x] += 1
                    here[x] += 1
                    size += e.stat(follow_symlinks=False).st_size
                    if here[x] <= 2:
                        keep[x].append(e.path)
        except OSError:
            bad += 1
    return count, size, keep, bad, True


def manifest_series(root: str) -> dict:
    """Series UID -> modality from the NBIA metadata.csv files at the top of the folder (or one level down)."""
    out, tops = {}, [root]
    tops += [os.path.join(root, n) for n in nfs.listdir(root)[:50]]
    for d in tops:
        if not os.path.isdir(d):
            continue
        for n in nfs.listdir(d):
            p = os.path.join(d, n)
            if not n.lower().endswith(".csv") or os.path.getsize(p) > 60_000_000:
                continue
            with open(p, encoding="utf-8-sig", errors="replace", newline="") as f:
                r = csv.DictReader(io.StringIO(f.read()))
            cols = {(k or "").strip().lower(): k for k in (r.fieldnames or [])}
            uid = next((cols[c] for c in UID_COLUMNS if c in cols), None)
            if uid:
                for row in r:
                    if (row.get(uid) or "").strip():
                        out[row[uid].strip()] = (row.get(cols.get("modality")) or "?").strip()
    return out


def sample_dicom(paths: list) -> dict:
    out = {}
    for p in random.sample(paths, min(SAMPLE, len(paths))):
        ds = read_dicom_header(Path(p))
        if ds is not None and ds.get("SeriesInstanceUID"):
            out[str(ds.SeriesInstanceUID)] = str(ds.get("Modality", "?"))
    return out


def nifti_dims(paths: list) -> collections.Counter:
    import nibabel
    out = collections.Counter()
    for p in random.sample(paths, min(12, len(paths))):
        try:
            out[f"{len(nibabel.load(p).shape)}D"] += 1
        except Exception:
            out["unreadable"] += 1
    return out


def known(conn, uids: list) -> collections.Counter:
    """Dataset name -> how many of these series our DB already holds."""
    held = collections.defaultdict(set)
    for i in range(0, len(uids), 500):
        part = uids[i:i + 500]
        for r in db.query(conn, "SELECT s.series_uid u, d.name n FROM series s LEFT JOIN dataset_series x ON "
                                "x.series_uid=s.series_uid LEFT JOIN datasets d ON d.dataset_uuid=x.dataset_uuid "
                                f"WHERE s.series_uid IN ({','.join(['%s'] * len(part))})", part):
            held[r["n"] or "(no dataset)"].add(r["u"])
    return collections.Counter({k: len(v) for k, v in held.items()})


def key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--seconds", type=float, default=30)
    a = ap.parse_args()
    root = os.path.abspath(a.folder)
    if not os.path.isdir(root):
        print(f"not a readable folder: {root}")
        return 2
    s = load_settings()
    ok, check, stop = [], [], []

    count, size, keep, bad, full = walk(root, a.seconds)
    part = "" if full else " (PARTIAL scan: time budget reached)"
    print(f"folder   {root}\nfiles    {sum(count.values()):,} · {size / 1e9:.1f} GB{part}")
    print("types    " + ", ".join(f"{k or '(no ext)'} {v:,}" for k, v in count.most_common(8)))
    if bad:
        check.append(f"{bad} folders could not be read")

    listed = manifest_series(root)
    series = listed or sample_dicom([p for e in DICOM_EXT for p in keep[e]])
    mods = collections.Counter(series.values())
    if series:
        print(f"series   {len(series):,} from {'metadata.csv' if listed else 'a DICOM header sample'}: "
              + ", ".join(f"{k} {v:,}" for k, v in mods.most_common()))
        ok.append("DICOM series found")
        if mods["SEG"]:
            check.append(f"{mods['SEG']:,} DICOM SEG series pass through as SEG, not RTSTRUCT")
        other = {k: v for k, v in mods.items() if k not in ("CT", "MR", "RTSTRUCT", "SEG")}
        if other:
            check.append("other modalities, keep or leave out on purpose: " + ", ".join(f"{k} {v}" for k, v in other.items()))
    nii = [p for e in NIFTI_EXT for p in keep[e]]
    if nii:
        dims = nifti_dims(nii)
        print("nifti    sample " + ", ".join(f"{k} {v}" for k, v in dims.items()))
        (check if set(dims) - {"3D"} else ok).append("NIfTI sample: " + ", ".join(sorted(dims)))
        if len({os.path.basename(p) for p in nii}) < len(nii) / 2:
            check.append("NIfTI file names repeat between folders: the case ID may be in the folder name (layouts.md #4)")
    odd = {e: count[e] for e in NOT_YET if count[e]}
    if odd:
        check.append("not convertible today: " + ", ".join(f"{k} {v:,}" for k, v in odd.items()))
    if not series and not nii:
        msg = "no DICOM or NIfTI found"
        if any(count[e] for e in ARCHIVE):
            msg += "; archives present"
        (stop if full else check).append(msg + ("" if full else " in the part scanned"))

    same = []
    for r, role, _ in ROOTS:
        if role != "source":
            continue
        try:
            same += [os.path.join(r, n) for n in nfs.listdir(r) if key(n) == key(os.path.basename(root))
                     and os.path.join(r, n) != root]
        except OSError as e:
            check.append(f"root {r} not readable ({type(e).__name__}): copies there not checked")
    if same:
        check.append("folder(s) with the same name: " + "; ".join(same))

    with db.connection(s.db) as conn:
        held = known(conn, list(series))
        if held:
            stop.append("series already in our DB: " + ", ".join(f"{n} {c:,}/{len(series):,}" for n, c in held.most_common(5)))
        elif series:
            ok.append(f"none of these {len(series):,} series is in our DB" + ("" if listed else " (sample only)"))
        ent = db.query(conn, "SELECT e.name, COALESCE(e.licence_override,e.licence) lic, COALESCE(e.commercial_use_override,"
                             "e.commercial_use) com FROM catalog_folders f JOIN catalog_matches m ON m.folder_id=f.folder_id "
                             "AND m.state='confirmed' JOIN catalog_entries e ON e.entry_id=m.entry_id WHERE f.path=%s", (root,))
    for e in ent:
        print(f"listed   {e['name']} · licence {e['lic']} · commercial use {e['com']}")
        if e["com"] not in ("yes", "no"):
            check.append(f"commercial use unknown for {e['name']!r}: approval will refuse it")
    if not ent:
        check.append("no confirmed catalogue entry for this folder: licence not on record")
    if "Restricted" in root:
        check.append("access-controlled data: does the agreement allow a copy on Central?")

    free = shutil.disk_usage(s.runtime_dir if os.path.isdir(s.runtime_dir) else ".").free
    need = size * (4 if nii and not series else 1)      # .nii.gz grows when written as DICOM; a rough upper guess
    line = f"needs about {need / 1e9:.0f} GB{part}, {free / 1e9:.0f} GB free"
    (stop if need > free * 0.8 else ok if full else check).append(line)

    for tag, lines in (("OK", ok), ("CHECK", check), ("STOP", stop)):
        for x in lines:
            print(f"{tag:<6}{x}")
    return 1 if stop else 0


if __name__ == "__main__":
    sys.exit(main())
