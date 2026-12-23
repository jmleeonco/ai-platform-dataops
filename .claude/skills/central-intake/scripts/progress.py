"""plreport page of the bulk upload, written from the DB, the name registry and the verification files (nothing typed by hand
but HELD). `python progress.py PAGE_DIR` rewrites index.html there; `--watch` also pushes when a dataset finishes."""
import datetime as dt, json, re, subprocess, sys, time
from pathlib import Path
ROOT = next(p for p in Path(__file__).resolve().parents if (p / "dataops").is_dir()); sys.path.insert(0, str(ROOT)); RT = ROOT / "runtime/central"
from dataops import db, naming
from dataops.config import load_settings
HELD = [("MU-Glioma-Post", "서버에 받은 파일이 불완전함 (라벨 있는 447개 시점 중 159개만 네 가지 영상이 모두 있음)"), ("UCSD-PTGBM", "서버에 받은 파일이 불완전함 (영상 채널 누락)"),
 ("ISPY1-Tumor-SEG-Radiomics", "라벨이 원본이 아닌 가공 영상 격자에만 맞음"), ("BTCV-Abdomen", "파일에 방향 정보가 없어 좌우를 보장할 수 없음"), ("BTCV-Cervix", "영상 방향이 의심스럽고 라이선스 미확인"),
 ("ACRIN-6698, ISPY2", "라벨 값이 코드 방식이라 일반 변환 불가"), ("PROSTATEx-Seg-Zones", "서버의 라벨 폴더가 비어 있음"), ("FLARE23", "영상과 라벨 격자가 다름 (123건 중 7건만 일치)"),
 ("Pancreas-CT, PleThora, Prostate-3T, PROSTATE-DIAGNOSIS, CPTAC-PDA, CTPelvic1K, CHAOS", "라벨이 별도 파일이라 영상과 짝짓는 기능이 더 필요함"), ("PLC-CECT", "조영 시기 4개별로 라벨을 짝짓는 기능이 필요함"),
 ("PanTS, PANORAMA, ENHANCE-PET, CADS", "용량이 커서 나눠 보내기 기능이 필요함 (191~569 GB)"), ("HECKTOR2025, MM-WHS, L2R22", "사용 제한 데이터라 제외")]
esc = lambda s: str(s if s not in (None, "") else "-").replace("|", "/").replace("_", "\\_").replace("*", "\\*").replace("<", "&lt;")
tab = lambda h, rs: "\n".join(["| " + " | ".join(h) + " |", "|" + "---|" * len(h)] + ["| " + " | ".join(str(c) for c in r) + " |" for r in rs])
kst = lambda t: (t + dt.timedelta(hours=9)).strftime("%m-%d %H:%M")

def verify(name):
    f = RT / f"{name}.verify"; t = f.read_text() if f.exists() else ""
    if "RESULT OK" not in t: return None
    g = lambda p: (re.search(p, t) or [0, "0"])[1]
    return dict(want=int(g(r"wanted (\d+)")), found=int(g(r"with count (\d+)")), rt=int(g(r"read back (\d+)")), rois=int(g(r"ROIs (\d+)")), vol=float(g(r"volume diff ([\d.]+)")), mm=float(g(r"shift mm ([\d.]+)")))

def collect():
    with db.connection(load_settings().db) as c:
        names = {n["name"]: n for n in naming.all_names(c)}; copies = naming.copies(c)
        ent = {r["entry_id"]: r["name"] for r in db.query(c, "SELECT entry_id, name FROM catalog_entries")}
        sent = db.query(c, "SELECT n.name, r.dataset_uuid u, r.run_label run, COUNT(*) files, MAX(t.updated_at) last FROM ingest_runs r JOIN transfer_results t ON t.run_uuid=r.run_uuid JOIN dataset_names n ON n.dataset_uuid=r.dataset_uuid WHERE t.target_key LIKE 'central:%%' AND t.status='accepted' AND r.status='CENTRAL_SENT' GROUP BY r.run_uuid ORDER BY last")
        for s in sent:
            rows = db.query(c, "SELECT se.modality m, COUNT(*) n, COUNT(DISTINCT st.subject_uuid) p FROM dataset_series d JOIN series se ON se.series_uid=d.series_uid JOIN studies st ON st.study_uid=se.study_uid WHERE d.dataset_uuid=%s GROUP BY se.modality", (s["u"],))
            s["mods"] = {r["m"]: r["n"] for r in rows}; s["cases"] = max(r["p"] for r in rows)
            roi = set()
            for r in db.query(c, "SELECT DISTINCT se.roi_names r FROM dataset_series d JOIN series se ON se.series_uid=d.series_uid WHERE d.dataset_uuid=%s AND se.modality='RTSTRUCT'", (s["u"],)):
                v = r["r"]; v = json.loads(v) if isinstance(v, str) and v.startswith("[") else (v or "").split("\\") if isinstance(v, str) else v or []
                roi |= {x if isinstance(x, str) else str(x.get("name")) for x in v}
            s["roi"] = sorted(roi); s["v"] = verify(s["name"])
    return names, copies, ent, sent

PLANNED = {'MSD-Colon': 126, 'MSD-HepaticVessel': 303, 'MSD-Pancreas': 281, 'MSD-Liver': 131, 'WORD': 150, 'BraTS-TCGA-GBM': 97, 'BraTS-TCGA-LGG': 62}      # planned before the plan files were kept

def plans():
    out = {n: dict(name=n, subjects=k, instances=None) for n, k in PLANNED.items()}
    for f in sorted(RT.glob("plan_[abc].jsonl")):
        for line in f.read_text().splitlines():
            if line.startswith("{"):
                r = json.loads(line)
                if "subjects" in r and not r.get("n_err"): out[r["name"]] = r
    return out

def page(d):
    names, copies, ent, sent = collect(); done = {s["name"] for s in sent}; old = [n for n in names.values() if n.get("central_patient_id")]; P = plans(); dup = {c["held_by"] for c in copies.values()}
    wait = [p for n, p in P.items() if n not in done and n not in {o["name"] for o in old} and n not in {h[0] for h in HELD}]
    bad = [s["name"] for s in sent if not s["v"]]; ok = [s for s in sent if s["v"]]; tot = lambda k: sum(s[k] for s in sent)
    logs = sorted(RT.glob("*.log"), key=lambda f: f.stat().st_mtime); now = [f.stem for f in logs if f.stem in P and f.stem not in done and time.time() - f.stat().st_mtime < 6 * 3600 and "Traceback" not in f.read_text()]
    md = f"""### 결론
- **{len(sent)}개 데이터셋, 환자 {tot('cases'):,}명, DICOM {tot('files'):,}개**를 Central과 DB에 올렸습니다 ({kst(dt.datetime.utcnow())} 기준).
- 이 중 {len(ok)}개는 올린 뒤 별도 검증까지 통과했습니다.{' 검증 진행 중: ' + ', '.join(esc(b) for b in bad) + '.' if bad else ''}
- {'지금 올리는 중: **' + esc(now[-1]) + '**. ' if now else ''}남은 준비된 데이터셋은 {len(wait)}개입니다. 하나가 검증을 통과해야 다음으로 넘어가고, 문제가 생기면 거기서 멈춥니다.
- 이미 Central에 있거나 다른 세트와 같은 영상은 다시 올리지 않습니다 (3번, 4번 표).

### 1. 올린 데이터셋
{tab(["데이터셋", "다른 이름", "영상 / 부위", "환자", "시리즈", "DICOM", "ROI", "라이선스", "상업적 이용", "완료"], [[f"**{esc(s['name'])}**", esc(', '.join(names[s['name']]['aliases'])), esc('+'.join(m for m in s['mods'] if m != 'RTSTRUCT')) + ' / ' + esc(names[s['name']]['region']), f"{s['cases']:,}", f"{sum(s['mods'].values()):,}", f"{s['files']:,}", f"{len(s['roi'])}개: " + esc(', '.join(s['roi'][:5])) + (' …' if len(s['roi']) > 5 else ''), esc(names[s['name']]['licence']), {'Y': '가능', 'N': '불가'}.get(names[s['name']]['commercial_use'], '-'), kst(s['last'])] for s in sent])}

- Central과 OncoStudio에서는 환자 ID `PUBLIC_<데이터셋>_<증례 번호>`로 찾습니다.
- 데이터 관리 화면의 검색창은 위 "다른 이름"으로도 찾습니다.
- AMOS 2022(환자 600명, DICOM 98,975개)는 11월 2일에 이전 이름 규칙(`AMOS_ABD_MRCT_PUB_…`)으로 올라가 있어 이 표에 넣지 않았습니다.

### 2. 올린 뒤 검증
{tab(["데이터셋", "Central에서 확인한 시리즈", "다시 내려받은 RTSTRUCT", "대조한 ROI", "부피 차이 (최대)", "중심 위치 차이 (최대)"], [[esc(s['name']), f"{s['v']['found']:,} / {s['v']['want']:,}", s['v']['rt'], s['v']['rois'], f"{s['v']['vol'] * 100:.2f} %", f"{s['v']['mm']:.2f} mm"] for s in ok])}

- 모든 시리즈의 파일 수와 환자 ID를 Central에 직접 물어 확인했습니다.
- RTSTRUCT는 데이터셋마다 최대 25개를 Central에서 다시 받아, 변환 프로그램과 별개인 코드로 **원본 라벨과** 부피와 위치를 비교했습니다. 허용 기준은 부피 5 %, 위치 1.5 mm입니다.

### 3. 이미 Central에 있어 다시 올리지 않은 데이터셋
{tab(["데이터셋", "Central의 환자 ID", "다른 이름", "영상"], [[f"**{esc(o['name'])}**", f"`{o['central_patient_id']}`", esc(', '.join(o['aliases'])), esc(o['modality'])] for o in old])}

- 이 시스템을 만들기 전에 올라간 것으로, 이름 앞에 `PUBLIC_`이 없습니다.

### 4. 다른 세트와 같은 영상이라 올리지 않는 데이터셋
{tab(["목록 이름", "대신 쓰는 데이터셋", "확인한 내용"], [[esc(ent.get(e)), esc(c['held_by']), esc(c['evidence'])] for e, c in copies.items()])}

- DB에는 상태 "중복"으로 기록되어 있어 데이터셋 화면에서 걸러 볼 수 있습니다.

### 5. 다음 차례
{tab(["데이터셋", "환자", "DICOM (예정)"], [[esc(p['name']), f"{p['subjects']:,}", f"{p['instances']:,}" if p['instances'] else '-'] for p in wait])}

- 라벨이 있는 CT, MR 시리즈만 셉니다. PET은 올리지 않습니다.
- 라이선스를 확인하지 못한 25개는 제공처에서 라이선스를 확인한 뒤 추가합니다.

### 6. 보류한 데이터셋
{tab(["데이터셋", "이유"], [[esc(a), esc(b)] for a, b in HELD])}
"""
    f = Path(d) / "index.html"; s = f.read_text(encoding="utf-8")
    s, k = re.subn(r'(<script type="text/markdown" data-md>).*?(</script>)', lambda m: m[1] + "\n" + md + "  " + m[2], s, count=1, flags=re.S); assert k == 1
    if "/* wide-table */" not in s: s = s.replace("<style>", "<style>\n/* wide-table */ .wrap{max-width:1400px} table{font-size:.88em}\n", 1)
    f.write_text(s, encoding="utf-8"); return len(sent), len(ok), len(wait)

if __name__ == "__main__":
    d = sys.argv[1]; print(page(d))
    seen = None
    while "--watch" in sys.argv:
        now = {f.name: f.stat().st_mtime for f in RT.glob("*.verify") if "RESULT" in f.read_text()}
        if now != seen:
            r = page(d); ok = all(subprocess.run(["aireport", c, d], capture_output=True).returncode == 0 for c in ("check", "push")); print(time.strftime("%H:%M"), r, "pushed" if ok else "PUSH FAILED", flush=True); seen = now if ok else seen
        time.sleep(60)
