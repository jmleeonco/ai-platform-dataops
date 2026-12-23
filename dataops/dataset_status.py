"""D-FIND (U291, D430): one clear status per dataset on 데이터셋, what is needed next, and the search text.

User 2026-12-04: "Current DATAOPS tab needs some ui change. I should be able to easily search for dataset and see
their status etc." A row's status comes from what the system knows about it, furthest first:

  central    images on Central (n cases, last send)            — nothing more to do
  running    an intake step is running (n / total)              — wait
  failed     the last run failed, or the download failed        — the run page says why; analyse again
  pilot      pilot sent (or approved)                           — check it in OncoStudio, approve; then send to Central
  analysed   analysed, plan ready, pilot not sent               — send the pilot
  registered in the management DB from the old DB / a bundle    — link the source folder to take it in
  duplicate  the same images as another dataset (dataset_copies) — nothing: that one is used
  nas_only   on the NAS, never taken in                         — start the analysis
  not_on_nas not on the NAS (not downloaded, downloading, blocked, unknown)

A run belongs to a row when it registered one of the row's datasets, or when its input folder is one of the row's
folders (or inside one). Read only: nothing here writes, downloads or sends.
"""
from __future__ import annotations

import re
from urllib.parse import quote, urlparse

STATUSES = ("nas_only", "analysed", "pilot", "running", "central", "failed", "registered", "duplicate",
            "not_on_nas")
STATUS_KO = {"nas_only": "NAS에만 있음 (not taken in)", "analysed": "분석됨 (analysed)",
             "pilot": "파일럿 보냄 (pilot sent)", "running": "인테이크 중 (intake running)",
             "central": "Central에 있음 (on Central)", "failed": "실패 (failed)",
             "registered": "DB 등록 · 기존 (registered)", "duplicate": "중복 · 올리지 않음 (duplicate)",
             "not_on_nas": "NAS에 없음 (not on the NAS)"}
STATUS_CLASS = {"central": "b-ok", "running": "b-warn", "pilot": "b-info", "analysed": "b-info", "failed": "b-bad",
                "registered": "b-ok", "nas_only": "", "duplicate": "b-mute", "not_on_nas": "b-mute"}
RUNNING = {"ANALYZING", "CENTRAL_PARTIAL"}
FAILED = {"ANALYSIS_FAILED", "PILOT_FAILED", "CENTRAL_FAILED", "LOCAL_FAILED"}
PILOT = {"PILOT_SENT", "PILOT_PARTIAL", "APPROVED", "LOCAL_SENT", "LOCAL_PARTIAL"}
ANALYSED = {"PLANNED", "NEEDS_INPUT", "PILOT_READY", "PREPARED"}
AVAIL_KO = {"not_downloaded": "받지 않음", "downloading": "받는 중", "blocked": "차단·동의 필요", "failed": "받기 실패",
            "unknown": "모름", "none": "목록 밖"}


def _under(path: str, folder: str) -> bool:
    path, folder = (path or "").rstrip("/"), (folder or "").rstrip("/")
    return bool(path and folder) and (path == folder or path.startswith(folder + "/"))


def runs_of(row: dict, runs: list[dict], claimed: dict | None = None) -> list[dict]:
    """The runs of this system that belong to the row, newest first. claimed: {dataset_uuid: entry_id} of the name
    registry — a run of a dataset registered to another entry is not this row's, though the folder holds both
    (Decathlon/ holds ten datasets)."""
    uuids = {d["dataset_uuid"] for d in row["datasets"]}
    paths = [m["folder"].get("path") for m in row["folders"] if m.get("state") != "rejected" and m.get("folder")]
    entry_ids = {e["entry_id"] for e in row["entries"]}
    claimed = claimed or {}
    mine = [r for r in runs if r.get("dataset_uuid") in uuids
            or (claimed.get(r.get("dataset_uuid"), next(iter(entry_ids), None)) in entry_ids or not entry_ids)
            and any(_under(r.get("input_root"), p) for p in paths)]
    return sorted(mine, key=lambda r: r["run_id"], reverse=True)


def _central_progress(run: dict) -> tuple[int, int] | None:
    j = run.get("_central_journal")
    if not j:
        return None
    inst = j.get("instances") or {}
    return sum(1 for v in inst.values() if v.get("status") == "accepted"), int(j.get("total") or len(inst))


def status(row: dict, runs: list[dict], active: set[str] | None = None, input_roots=()) -> dict:
    """{key, label, detail, next, next_url, run_id} for one row."""
    active = active or set()
    latest = runs[0] if runs else None
    st = latest["status"] if latest else None
    out = {"key": None, "detail": "", "next": "", "next_url": None, "run_id": latest["run_id"] if latest else None}
    central = [d for d in row["datasets"] if d.get("n_central")]
    if central or any(r["status"] == "CENTRAL_SENT" for r in runs):
        last = max((str(d.get("last_central") or "")[:10] for d in central), default="") or \
            max((r.get("updated_at", "")[:10] for r in runs if r["status"] == "CENTRAL_SENT"), default="")
        n = sum(int(d.get("n_subjects") or 0) for d in central)
        out.update(key="central", detail=f"{n:,} cases · {last}" if n else last, next="")
    elif (row.get("reg") or {}).get("central_patient_id"):
        out.update(key="central", detail=f"이전 ID {row['reg']['central_patient_id']}", next="")
    elif row.get("copy_of"):
        out.update(key="duplicate", detail=f"{row['copy_of']['held_by']}와 같은 영상", next="")
    elif latest and (st in RUNNING or latest["run_id"] in active or (st == "PREPARED" and latest.get("approval"))):
        prog = _central_progress(latest)
        out.update(key="running", detail=(f"{prog[0]:,} / {prog[1]:,}" if prog else
                                          "분석 중" if st == "ANALYZING" else st.lower()),
                   next="진행 중 — 기다리기 (run 페이지에서 진행 확인)", next_url=f"/runs/{latest['run_id']}")
    elif latest and st in FAILED:
        out.update(key="failed", detail=st, next="run 페이지에서 오류를 보고 다시 분석",
                   next_url=f"/runs/{latest['run_id']}")
    elif latest and st in PILOT:
        approved = st == "APPROVED"
        out.update(key="pilot", detail="승인됨 (approved)" if approved else st.lower().replace("_", " "),
                   next="Central로 보내기 (소유자만)" if approved else "OncoStudio에서 확인 → run 페이지에서 승인 (소유자)",
                   next_url=f"/runs/{latest['run_id']}")
    elif latest and st in ANALYSED:
        out.update(key="analysed", detail=st.lower().replace("_", " "),
                   next="질문에 답하기" if st == "NEEDS_INPUT" else "파일럿 보내기",
                   next_url=f"/runs/{latest['run_id']}")
    elif row["datasets"]:
        out.update(key="registered", detail=", ".join(sorted({d["origin"] for d in row["datasets"]})),
                   next="원본 폴더를 연결하면 인테이크할 수 있음" if not row["folders"] else "")
    else:
        avail = row["eff"]["availability"]
        on_nas = row["kind"] == "nas" or avail == "downloaded"
        if on_nas:
            folder = next((m["folder"]["path"] for m in row["folders"]
                           if m.get("state") == "confirmed" and m.get("folder")
                           and any(_under(m["folder"]["path"], r) for r in input_roots)), None)
            out.update(key="nas_only", detail="",
                       next="분석 시작" if folder else "분석 시작 (이 폴더는 입력 허용 위치 밖 — 관리자)",
                       next_url=f"/new?dir={quote(folder)}" if folder else None)
        elif avail == "failed":
            out.update(key="failed", detail="받기 실패 (download failed)", next="다시 내려받기 (목록의 링크)")
        else:
            out.update(key="not_on_nas", detail=AVAIL_KO.get(avail, avail),
                       next="동의·권한 받기" if avail == "blocked" else "" if avail == "downloading"
                       else "내려받기 (목록의 링크)")
    out["label"] = STATUS_KO[out["key"]]
    out["cls"] = STATUS_CLASS[out["key"]]
    return out


# --------------------------------------------------------------------------- search
def acronym(name: str) -> str:
    """CC-Tumor-Heterogeneity -> CCTH; words in capitals are kept whole."""
    toks = [t for t in re.split(r"[\s\-_()/.,:]+", name or "") if t]
    return "".join(t if t.isupper() or t.isdigit() else t[0] for t in toks)


def collapse(s: str) -> str:
    return re.sub(r"[^0-9a-z가-힣]", "", (s or "").lower())


def aliases(row: dict) -> list[str]:
    """Other names a person may type: the folder names, the collection name in the link, subject-ID prefixes, the
    acronym of the name."""
    names = {row["name"]}
    if row.get("reg"):                      # policy v1.0: the registered dataset name and its aliases (dataset_names)
        names.add(row["reg"]["name"])
        names.update(row["reg"].get("aliases") or [])
    for m in row["folders"]:
        if m.get("state") != "rejected" and m.get("folder"):
            names.add(m["folder"].get("name") or str(m["folder"].get("path") or "").rstrip("/").rsplit("/", 1)[-1])
            if m["folder"].get("subject_prefix"):
                names.add(m["folder"]["subject_prefix"])
    for e in row["entries"]:
        names.add(e["name"])
        link = str(e.get("link") or "")
        m = re.search(r"/collection/([^/?#]+)", link)
        if m:
            names.add(m.group(1))
    names |= {d["name"] for d in row["datasets"]}
    out = set()
    for n in names:
        out.add(n)
        a = acronym(n)
        if len(a) >= 2:
            out.add(a)
    return sorted(out, key=str.lower)


# where a dataset comes from, by the host of its list link or by its NAS folder
SOURCE_HOSTS = (("cancerimagingarchive.net", "TCIA"), ("grand-challenge.org", "Grand Challenge"),
                ("medicaldecathlon.com", "Medical Segmentation Decathlon"), ("kaggle.com", "Kaggle"),
                ("zenodo.org", "Zenodo"), ("synapse.org", "Synapse"), ("figshare.com", "figshare"),
                ("huggingface.co", "Hugging Face"), ("github.com", "GitHub"), ("github.io", "GitHub"),
                ("nature.com", "Nature (paper)"), ("codabench.org", "Codabench"), ("physionet.org", "PhysioNet"),
                ("osf.io", "OSF"), ("mendeley.com", "Mendeley Data"))
# the catalogue columns a person may search by disease / keyword, provider (institution, country) and region
KEYWORD_FIELDS = ("데이터셋_구축목적", "포함 영상 요약", "RT 객체 범위", "데이터 수집 나라", "조영/시퀀스 정보")


def source_of(row: dict) -> str:
    """'TCIA', 'Grand Challenge', … from the list links; 'TCIA' for a folder under a TCIA download root; the
    registered origin otherwise ('internal', 'legacy DB', …)."""
    for e in row["entries"]:
        for u in re.findall(r"https?://[^\s\]\)]+", f"{e.get('link') or ''} {(e.get('fields') or {}).get('정보 근거 링크') or ''}"):
            host = urlparse(u).netloc.lower()
            for h, name in SOURCE_HOSTS:
                if host == h or host.endswith("." + h):
                    return name
    for m in row["folders"]:
        if m.get("state") != "rejected" and m.get("folder") and "/TCIA/" in str(m["folder"].get("path") or ""):
            return "TCIA"
    if row["datasets"]:
        return ", ".join(sorted({d["origin"] for d in row["datasets"]}))
    if row["eff"].get("origin") == "internal":
        return "internal"
    return "NAS" if row["kind"] == "nas" else "list"


# how far a dataset has come, in the four words of A-DO-SEARCH (U313)
# (an intake step still running or failed says so instead of claiming the step it has not finished)
STAGE = {"central": "in Central", "pilot": "pilot done", "analysed": "analysed", "running": "running",
         "failed": "failed", "registered": "registered", "nas_only": "catalogued", "duplicate": "duplicate",
         "not_on_nas": "catalogued"}
STAGE_KO = {"in Central": "Central에 있음", "pilot done": "파일럿 완료", "analysed": "분석됨", "running": "진행 중",
            "failed": "실패", "registered": "DB 등록", "catalogued": "목록·NAS", "duplicate": "중복"}


def stage(row: dict) -> str:
    st = row["status"]["key"]
    if st == "failed" and not row["runs"]:
        return "catalogued"            # a failed download: never analysed
    return STAGE[st]


FURTHEST = ("central", "pilot", "running", "analysed", "failed", "registered", "nas_only", "duplicate", "not_on_nas")


def rank(row: dict, q: str) -> tuple:
    """Name hits first (equal, starts with, contains), then alias hits, then the rest; then the dataset that has
    come further; then the shorter name."""
    cq, name = collapse(q), collapse(row["name"])
    reg = collapse((row.get("reg") or {}).get("name") or "")
    al = [collapse(a) for a in aliases(row)]
    if not cq:
        pos = 5
    elif name == cq or reg == cq:
        pos = 0
    elif name.startswith(cq):
        pos = 1
    elif cq in name:
        pos = 2
    elif cq in al:
        pos = 3
    elif any(cq in a for a in al):
        pos = 4
    else:
        pos = 5
    return pos, FURTHEST.index(row["status"]["key"]), len(row["name"]), row["name"].lower()


def search_text(row: dict) -> str:
    """Lower-case text plus each part with spaces and punctuation removed ('lnctv' finds 'LN CTV' and
    'LNCTVSeg-DataSet'; 'ccth' finds CC-Tumor-Heterogeneity)."""
    f = row.get("fields") or {}
    parts = [*aliases(row), *row["prefixes"], *row["tags"].get("modality", []), *row["tags"].get("body", []),
             *row["tags"].get("country", []), source_of(row), *(str(f.get(k) or "") for k in KEYWORD_FIELDS),
             *row["licences"], str(f.get("전체 ROI 리스트") or ""), str(f.get("신규 ROI 리스트") or ""),
             str(f.get("ROI category") or ""), str(f.get("Modality") or ""), str(f.get("촬영 신체 범위") or ""),
             *(str(e.get("link") or "") for e in row["entries"]),
             *(str(m["folder"].get("path") or "") for m in row["folders"] if m.get("folder")),
             *(str(m["folder"].get("data_format") or "") for m in row["folders"] if m.get("folder"))]
    text = " ".join(p for p in parts if p).lower()
    return text + " " + " ".join(collapse(p) for p in parts if p)


def matches(row: dict, q: str) -> bool:
    """Case, hyphen, underscore and space do not matter, parts of words do: 'nsclc', 'NSCLC-Radiomics',
    'nsclc radiomics', 'nsclc_radio' and 'nsclcradiomics' all find NSCLC-Radiomics. Every word must be found;
    the whole query without separators may also match as one ('nsclc radiomics' -> 'nsclcradiomics')."""
    words = [w for w in re.split(r"[\s_]+", (q or "").lower()) if w]
    if not words:
        return True
    t = row["_text"]
    if all(w in t or (collapse(w) and collapse(w) in t) for w in words):
        return True
    whole = collapse(q)
    return bool(whole) and whole in t
