"""The DataOps naming policy v1.1 (CONTRACT §136 + §136.1, U317 + U324, D443 + D448; docs/POLICY.md, Notion "04-1"):

    public data:    PatientID = PatientName = PUBLIC_<DatasetName>_<original case ID>
    in-house data:  PatientID = PatientName = <DatasetName>_<original case ID>
                    (<= 64 characters; reading drops a leading "PUBLIC_", then the FIRST "_" splits)

Public / in-house (`origin`) is a field of the dataset, derived from its registered name and never typed by hand:
an in-house name is <institution code>-<content> (§136), every other name is a public dataset's own name (TCIA,
challenges, Zenodo, Decathlon, figshare …; a synthetic set built from public data is public too). The dataset name
itself has no prefix (registry, aliases, search, (0012,0020)). "PUBLIC" is reserved: no dataset name, no
institution code.

The dataset name is registered once per dataset (`dataset_names`, migration 0012) with aliases for the search; all
other dataset facts (source, institution, country, licence, commercial use, disclosure, real / synthetic, role,
region, modality) are database fields, never part of the ID. The DICOM header gets only PatientID / PatientName and
four Clinical Trial tags (header_tags). Plans made before this policy carry `dataset.patient_id_prefix` instead of
`dataset.dataset_name`; they keep the old prefix rule (plan.prefix_problems) and are never renamed, nor is anything
already in Central (AMOS 2022 stays AMOS_ABD_MRCT_PUB_…).
"""
from __future__ import annotations

import json
import re

from . import rules

POLICY_VERSION = "v1.1"
POLICY_DATE = "2026-12-08"
POLICY_NOTION = "https://app.notion.com/p/36839514d38180d3a8d3e2b242549e68"
MAX_PATIENT_ID = 64                     # DICOM LO
NAME_RE = re.compile(r"[A-Za-z][A-Za-z0-9-]{1,30}[A-Za-z0-9]")     # 3-32, letter first, no trailing hyphen
CASE_OK = re.compile(r"[A-Za-z0-9._-]+")
CASE_BAD = re.compile(r"[^A-Za-z0-9._-]")
INSTITUTIONS = tuple(rules.INSTITUTIONS)        # the codes of POLICY.md §6, one copy in the skill's codes.json
PUBLIC = "PUBLIC"                               # §136.1: the reserved word, the first token of a public PatientID
PUBLIC_PREFIX = PUBLIC + "_"
ORIGINS = ("public", "internal")
ORIGIN_KO = {"public": "공개", "internal": "사내"}
assert PUBLIC not in INSTITUTIONS, "PUBLIC is reserved (§136.1) and cannot be an institution code"
# the dataset-level facts that live in the database, never in the ID (§136 "Metadata")
META_FIELDS = ("source", "institution", "country", "licence", "commercial_use", "disclosure", "real_synthetic",
               "role", "region", "modality", "central_patient_id")
TAGS = (("ClinicalTrialProtocolID", "(0012,0020)", "데이터셋명"),
        ("ClinicalTrialProtocolName", "(0012,0021)", "데이터셋 전체 제목"),
        ("ClinicalTrialSponsorName", "(0012,0010)", "출처"),
        ("ClinicalTrialSubjectID", "(0012,0040)", "원래 케이스 ID"))
TAG_KEYWORDS = tuple(t[0] for t in TAGS)


def key(name: str) -> str:
    """What uniqueness compares: case-insensitive."""
    return (name or "").strip().lower()


def name_problems(name: str | None, taken: dict | None = None) -> list[str]:
    """Why `name` cannot be a dataset name (empty when it can). `taken` maps key(name) -> what already holds it
    (registered names, their aliases' owners, earlier PatientID prefixes)."""
    if not name:
        return ["데이터셋명이 없습니다 (dataset.dataset_name)"]
    out = []
    if not NAME_RE.fullmatch(name):
        why = []
        if not 3 <= len(name) <= 32:
            why.append(f"길이 {len(name)}자 (3~32자)")
        if not name[:1].isascii() or not name[:1].isalpha():
            why.append("영문자로 시작")
        bad = sorted(set(re.sub(r"[A-Za-z0-9-]", "", name)))
        if bad:
            why.append("영문·숫자·하이픈(-)만 — 쓸 수 없는 문자 " + " ".join(repr(c) for c in bad))
        if name.endswith("-"):
            why.append("하이픈(-)으로 끝나지 않음")
        out.append(f"데이터셋명 {name!r}: " + ", ".join(why or ["형식 오류"]))
    if re.search(r"(?i)task-?\d+", name):
        out.append(f"데이터셋명 {name!r}: Task 번호로는 내용을 알 수 없습니다 — 묶음 약칭 + 장기 이름 (예: MSD-Liver)")
    if key(name) == key(PUBLIC) or key(name).startswith(key(PUBLIC) + "-"):
        out.append(f"데이터셋명 {name!r}: PUBLIC 은 예약어입니다 (공개 데이터 PatientID 앞머리, 정책 v1.1) — 데이터셋명·기관 코드로 쓸 수 없음")
    if taken and key(name) in taken:
        out.append(f"데이터셋명 {name!r}: 이미 쓰는 이름 또는 접두어와 겹칩니다 ({taken[key(name)]}) — 대소문자 구분 없이 유일해야 함")
    return out


def public_name(publisher_name: str) -> str:
    """The publisher's own name with spaces as hyphens ('Pancreas CT' -> 'Pancreas-CT'); other characters the rule
    does not allow are dropped. A proposal only: a person checks it before registration."""
    s = re.sub(r"\s+", "-", (publisher_name or "").strip())
    s = re.sub(r"[^A-Za-z0-9-]", "", s)
    return re.sub(r"-{2,}", "-", s).strip("-")


def case_id(raw: str) -> str:
    """The provider's case ID unchanged, except characters outside letters, digits, - _ . become '-'."""
    return CASE_BAD.sub("-", str(raw or "").strip())


def institution_of(name: str | None) -> str | None:
    """The institution code an in-house name starts with (`SMC-Liver` -> 'SMC'), else None."""
    head, dash, _ = (name or "").partition("-")
    return head.upper() if dash and head.upper() in INSTITUTIONS else None


def origin_of(name: str | None) -> str:
    """'internal' for an in-house name (<institution code>-<content>), 'public' for every other dataset name."""
    return "internal" if institution_of(name) else "public"


def patient_id(name: str, case: str, origin: str | None = None) -> str:
    """PUBLIC_<name>_<case> for public data, <name>_<case> in-house (origin None: derived from the name)."""
    return f"{PUBLIC_PREFIX if (origin or origin_of(name)) == 'public' else ''}{name}_{case}"


def id_prefix(name: str, origin: str | None = None) -> str:
    """What every PatientID of the dataset starts with, without the joining underscore."""
    return patient_id(name, "", origin)[:-1]


def is_public_id(pid: str | None) -> bool:
    return (pid or "")[:len(PUBLIC_PREFIX)].upper() == PUBLIC_PREFIX


def split_patient_id(pid: str) -> tuple[str, str]:
    """(dataset name, case ID): a leading 'PUBLIC_' is dropped first (§136.1), then the FIRST underscore separates
    them (a case ID may itself contain '_')."""
    pid = pid or ""
    if is_public_id(pid):
        pid = pid[len(PUBLIC_PREFIX):]
    name, _, case = pid.partition("_")
    return name, case


def id_problems(name: str, case: str, origin: str | None = None) -> list[str]:
    pid = patient_id(name, case, origin)
    out = []
    if not case:
        out.append(f"{pid!r}: 케이스 ID가 비어 있습니다 (제공자 ID가 없으면 0001부터 번호)")
    elif not CASE_OK.fullmatch(case):
        out.append(f"케이스 ID {case!r}: 영문·숫자·- _ . 만")
    if len(pid) > MAX_PATIENT_ID:
        out.append(f"PatientID {pid!r}: {len(pid)}자 — {MAX_PATIENT_ID}자 이하 (데이터셋명을 줄이세요)")
    return out


def header_tags(dataset: dict, case_original: str) -> dict:
    """The four Clinical Trial tags §136 writes (LO, at most 64 characters each)."""
    return {"ClinicalTrialProtocolID": dataset["dataset_name"][:64],
            "ClinicalTrialProtocolName": str(dataset.get("title") or dataset.get("name") or dataset["dataset_name"])[:64],
            "ClinicalTrialSponsorName": str(dataset.get("source") or "")[:64],
            "ClinicalTrialSubjectID": str(case_original or "")[:64]}


def is_v1(plan: dict) -> bool:
    return bool((plan.get("dataset") or {}).get("dataset_name"))


# --------------------------------------------------------------------------- the registry (migration 0012)
def taken_names(conn, except_name: str | None = None) -> dict:
    """key -> what holds it: every registered name and alias, every earlier PatientID prefix in the management DB."""
    from . import db as dbmod
    out = {}
    out[key(PUBLIC)] = "예약어 PUBLIC (정책 v1.1)"
    for r in dbmod.query(conn, "SELECT name, aliases FROM dataset_names"):
        if except_name and key(r["name"]) == key(except_name):
            continue
        out[key(r["name"])] = f"등록된 데이터셋명 {r['name']}"
        for a in json.loads(r["aliases"] or "[]"):
            out.setdefault(key(a), f"{r['name']}의 별칭")
    for r in dbmod.query(conn, "SELECT DISTINCT patient_id_prefix AS p FROM datasets WHERE patient_id_prefix IS NOT NULL"):
        if r["p"] and not (except_name and key(r["p"]) == key(except_name)):
            out.setdefault(key(r["p"]), f"기존 접두어 {r['p']}")
    return out


def register(conn, name: str, *, title: str, source: str, aliases=(), catalog_entry_id: int | None = None,
             dataset_uuid: str | None = None, input_root: str | None = None, by: str = "", note: str = "",
             **meta) -> dict:
    """Register (or update the facts of) one dataset name. The name itself never changes once anything went to
    Central (§136); that is checked by the caller, which knows the runs. Its public / in-house field (§136.1) is
    derived from the name (origin_of), never given."""
    from . import db as dbmod
    unknown = set(meta) - set(META_FIELDS)
    if unknown:
        raise ValueError(f"모르는 메타데이터 필드: {sorted(unknown)}")
    existing = dbmod.query(conn, "SELECT name FROM dataset_names WHERE name_key=%s", (key(name),))
    problems = name_problems(name, None if existing else taken_names(conn))
    if problems:
        raise ValueError("; ".join(problems))
    aliases = sorted({a.strip() for a in aliases if a and a.strip() and key(a) != key(name)}, key=str.lower)
    row = {"name": name, "name_key": key(name), "title": title[:256], "aliases": json.dumps(aliases, ensure_ascii=False),
           "catalog_entry_id": catalog_entry_id, "dataset_uuid": dataset_uuid, "input_root": input_root,
           "registered_by": by[:128], "note": note[:2000], **{f: meta.get(f) for f in META_FIELDS},
           "source": source[:256], "origin": origin_of(name)}
    cols = list(row)
    with conn.cursor() as cur:
        cur.execute(f"INSERT INTO dataset_names ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})"
                    f" ON DUPLICATE KEY UPDATE {', '.join(f'{c}=VALUES({c})' for c in cols if c not in ('name', 'name_key'))}",
                    [row[c] for c in cols])
    conn.commit()
    return get(conn, name)


def get(conn, name: str) -> dict | None:
    from . import db as dbmod
    rows = dbmod.query(conn, "SELECT * FROM dataset_names WHERE name_key=%s", (key(name),))
    return _row(rows[0]) if rows else None


def all_names(conn) -> list[dict]:
    from . import db as dbmod
    return [_row(r) for r in dbmod.query(conn, "SELECT * FROM dataset_names ORDER BY name")]


def record_copy(conn, catalog_entry_id: int, held_by: str, evidence: str, by: str) -> None:
    """This catalogue entry has the same images as the dataset `held_by`: it is not uploaded."""
    if not evidence.strip() or not by.strip():
        raise ValueError("근거와 결정한 사람을 적어 주세요")
    with conn.cursor() as cur:
        cur.execute("INSERT INTO dataset_copies (catalog_entry_id, held_by, evidence, decided_by) VALUES (%s,%s,%s,%s)"
                    " ON DUPLICATE KEY UPDATE held_by=VALUES(held_by), evidence=VALUES(evidence),"
                    " decided_by=VALUES(decided_by), decided_at=CURRENT_TIMESTAMP",
                    (catalog_entry_id, held_by, evidence[:1024], by[:128]))
    conn.commit()


def copies(conn) -> dict[int, dict]:
    from . import db as dbmod
    return {r["catalog_entry_id"]: r for r in dbmod.query(conn, "SELECT * FROM dataset_copies")}


def _row(r: dict) -> dict:
    r = dict(r)
    r["aliases"] = json.loads(r.get("aliases") or "[]")
    r["origin"] = r.get("origin") or origin_of(r["name"])
    r["patient_id_form"] = patient_id(r["name"], "<원래 케이스 ID>", r["origin"])
    return r


def record_case_ids(conn, name: str, mapping: dict, run_id: str | None = None, reason: str = "chars") -> int:
    """Keep the original of every case ID that changed (§136 "바꾼 대응표를 DB에 남긴다")."""
    n = 0
    with conn.cursor() as cur:
        for original, case in sorted(mapping.items()):
            cur.execute("INSERT INTO case_id_map (name_key, original, case_id, reason, run_id) VALUES (%s,%s,%s,%s,%s)"
                        " ON DUPLICATE KEY UPDATE case_id=VALUES(case_id), reason=VALUES(reason), run_id=VALUES(run_id)",
                        (key(name), str(original)[:256], case[:64], reason, run_id))
            n += 1
    conn.commit()
    return n
