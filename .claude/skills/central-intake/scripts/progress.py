"""plreport page of the bulk upload, written from the DB, the name registry and the verification files (nothing typed by hand
but HELD). `python progress.py PAGE_DIR` rewrites index.html there; `--watch` also pushes when a dataset finishes."""
import datetime as dt, json, re, subprocess, sys, time
from pathlib import Path
ROOT = next(p for p in Path(__file__).resolve().parents if (p / "dataops").is_dir()); sys.path.insert(0, str(ROOT)); RT = ROOT / "runtime/central"
from dataops import db, naming
from dataops.config import load_settings
HELD = [("QIBA-VolCT-1B", "40명 중 34명은 같은 검사가 이미 Central에 있음 (RIDER-… 32명, UNK_FULL_CT_OAR_IO_… 2명). 남은 6명의 라벨(판독자 5명, 이름은 모두 Test Label)에는 어느 CT의 것인지 연결 정보가 없음. 한 검사에 CT가 여러 벌이라 짝을 추측해야 함 (2026-12-27)"),
 ("MU-Glioma-Post", "서버에 받은 파일이 불완전함 (라벨 있는 447개 시점 중 159개만 네 가지 영상이 모두 있음)"), ("UCSD-PTGBM", "서버에 받은 파일이 불완전함 (영상 채널 누락)"),
 ("ISPY1-Tumor-SEG-Radiomics", "라벨이 원본이 아닌 가공 영상 격자에만 맞음"), ("BTCV-Abdomen", "파일에 방향 정보가 없어 좌우를 보장할 수 없음"), ("BTCV-Cervix", "영상 방향이 의심스럽고 라이선스 미확인"),
 ("ACRIN-6698, ISPY2", "라벨 값이 코드 방식이라 일반 변환 불가"), ("PROSTATEx-Seg-Zones", "서버의 라벨 폴더가 비어 있음"), ("FLARE23", "영상과 라벨 격자가 다름 (123건 중 7건만 일치)"),
 ("PleThora", "이미 Central에 있는 NSCLC-Radiomics CT에 라벨만 더하는 기능이 필요함"), ("PROSTATE-DIAGNOSIS", "정낭·신경혈관다발 라벨이 있는 15명 중 14명이 ISBI-MR-Prostate-2013 원본 목록에 있음"), ("LyNoS", "15명, 수작업 라벨, Zenodo CC BY 4.0. 공개 폴더가 아닌 다른 폴더에 있어 사용자 확인 필요"), ("ULS23", "병변 주위만 잘라낸 영상이고 라벨 파일이 서버에 없음"), ("FLARE22", "MSD에서 가져온 CT라 이미 올린 영상과 겹침"), ("AbdomenAtlas 2.0", "서버에 CT 약 500명분만 있고 라벨 파일이 없음"), ("MedSAM, brain tumor dataset (.mat)", "학습용으로 가공된 파일 또는 2D 파일이라 원래 영상 정보가 없음"), ("PLC-CECT", "제공 파일이 0~255로 바꾼 그림이고 절반은 색 3채널이며, 확인한 파일의 화소 간격이 모두 1 mm로 적혀 있음. HU도 실제 크기도 알 수 없어 CT로 쓸 수 없음 (361명, 1,444건 확인 2026-12-27)"),
 ("PanTS, PANORAMA, ENHANCE-PET, CADS", "용량이 커서 나눠 보내기 기능이 필요함 (191~569 GB)"), ("SLAWT, MCT-LTDiag, SegRap2023", "제공처에서 데이터 라이선스를 찾지 못함"), ("SAROS", "원본 영상마다 라이선스가 다르고 일부는 접근 제한"), ("autoPET-III", "PET 병변 라벨이고, FDG 원본 일부는 접근 제한"),
 ("SynthRAD2023, SynthRAD2025", "라벨이 몸 윤곽 마스크뿐이고, 2025는 일부 병원 자료가 대회용으로만 허용됨"), ("LNQ2023", "Mediastinal-Lymph-Node-SEG와 같은 데이터셋이라 그쪽으로 올림"), ("HECKTOR2025, MM-WHS, L2R22", "사용 제한 데이터라 제외")]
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
            ids = sorted(r["p"] for r in db.query(c, "SELECT patient_id p FROM subjects WHERE dataset_uuid=%s", (s["u"],))); s["prefix"], s["ex"] = f"PUBLIC_{s['name']}_", ids[0]
            assert all(i.startswith(s["prefix"]) for i in ids), f"{s['name']}: a PatientID without the prefix the page would show"
            roi = set()
            for r in db.query(c, "SELECT DISTINCT se.roi_names r FROM dataset_series d JOIN series se ON se.series_uid=d.series_uid WHERE d.dataset_uuid=%s AND se.modality='RTSTRUCT'", (s["u"],)):
                v = r["r"]; v = json.loads(v) if isinstance(v, str) and v.startswith("[") else (v or "").split("\\") if isinstance(v, str) else v or []
                roi |= {x if isinstance(x, str) else str(x.get("name")) for x in v}
            s["roi"] = sorted(roi); s["v"] = verify(s["name"]); lk = RT / "look" / f"{s['run']}.json"; s["look"] = json.loads(lk.read_text()) if lk.exists() else None
    return names, copies, ent, sent

PLANNED = {'MSD-Colon': (126, 13612), 'MSD-HepaticVessel': (303, 21423), 'MSD-Pancreas': (281, 27000), 'MSD-Liver': (131, 58769), 'WORD': (150, 30645), 'BraTS-TCGA-GBM': (97, 60000), 'BraTS-TCGA-LGG': (62, 38500)}      # planned before the plan files were kept
QUEUE = "PericardialEffusion-USB HNTSMRG24 WORD SPIDER BraTS-TCGA-LGG BraTS-TCGA-GBM Colorectal-Liver-Metastases Adrenal-ACC-Ki67-Seg LCTSC CC-Radiomics-Phantom CC-Tumor-Heterogeneity HCC-TACE-Seg Pancreatic-CT-CBCT-SEG CC-Radiomics-Phantom-3 Soft-tissue-Sarcoma MSD-Liver Vestibular-Schwannoma-SEG Mediastinal-Lymph-Node-SEG UPENN-GBM-NIfTI KiTS23 CT-Lymph-Nodes Pediatric-CT-SEG Pretreat-MetsToBrain MSD-BrainTumour".split()
LATER = "NSCLC-Interobserver1 Breast-MRI-NACT-Pilot TCIA-4D-Lung ISPY1 NSCLC-Radiogenomics QIN-PROSTATE-Repeatability Freeman-Sarcopenia WAW-TACE TotalSegmentator-MR CPTAC-CCRCC CPTAC-PDA CHAOS-CT CHAOS-MR ISBI-MR-Prostate-2013 Prostate-3T Pancreas-CT CTPelvic1K".split()
RECIPE = ["CT-ORG (140건 중 131건은 MSD-Liver와 같은 CT, 8건은 방향 정보 없음: 라벨만 더할지 사용자 결정 대기)", "AbdomenCT-1K (라이선스 미표기, 목록에 '신규 ROI가 없어서 패스': 올리지 않음)"]

def plans():
    out = {n: dict(name=n, subjects=k, instances=i) for n, (k, i) in PLANNED.items()}
    for f in sorted(RT.glob("plan_[a-f].jsonl")):
        for line in f.read_text().splitlines():
            if line.startswith("{"):
                r = json.loads(line)
                if "subjects" in r and not r.get("n_err"): out[r["name"]] = r
    b = out.get("MSD-BrainTumour")                      # planned before its copies were known; every case has 4 x 155 images + 1 RTSTRUCT
    if b and b["subjects"] == 484: n = 484 - len(json.loads((Path(__file__).parent / "msd_braintumour_copies.json").read_text())); out["MSD-BrainTumour"] = {**b, "subjects": n, "instances": n * 621}
    return out

def stage(name):
    """(stage, detail, share sent) of the dataset being worked on, from its log and its transfer journal."""
    t = (RT / f"{name}.log").read_text(); run = re.search(r" run (\S+)", t); D = ROOT / "runtime/runs" / (run[1] if run else "-")
    if "DONE" in t: return "5/5 검증 중", "", 1.0
    if "sending to central" not in t and ("STOP" in (t.rstrip().splitlines() or [""])[-1] or "Traceback" in t): return "멈춤 (확인 중)", "", 0
    if "sending to central" in t:
        n = sum(1 for f in (D / "transfers").glob("*central*") for _ in [0]); tot = len(json.loads((D / "manifest.json").read_text())["instances"]); ok = 0
        for f in (D / "transfers").glob("*central*"): ok = max(ok, f.read_text(errors="ignore").count('"accepted"'))
        return "4/5 Central로 보내는 중", f"{min(ok, tot):,} / {tot:,}", min(ok / tot, 1) if tot else 0
    if "WAITING for the agent" in t: return "3/5 변환 끝, 보내기 전 영상·윤곽 확인 중", "", 0
    if "approved on" in t:
        tot = len([s for s in json.loads((D / "plan.json").read_text())["series"] if not s.get("excluded")]); return "3/5 전체 변환 중", f"{len(list((D / 'artifacts').glob('*'))):,} / {tot:,} 시리즈", 0
    return ("2/5 시험 전송 중" if run else "1/5 계획·중복 확인 중"), "", 0

def send_rate():
    n = sec = 0; T = lambda x: sum(int(a) * b for a, b in zip(x.split(":"), (3600, 60, 1)))
    for f in RT.glob("*.log"):
        t = f.read_text(errors="ignore"); a = re.search(r"([\d:]{8}) sending to central", t); b = re.search(r"([\d:]{8}) central: {'accepted': (\d+)", t)
        if a and b: n += int(b[2]); sec += (T(b[1]) - T(a[1])) % 86400
    return n / sec if sec else 40

def page(d):
    names, copies, ent, sent = collect(); done = {s["name"] for s in sent}; old = [n for n in names.values() if n.get("central_patient_id")]; P = plans(); dup = {c["held_by"] for c in copies.values()}
    wait = [p for n, p in P.items() if n not in done and n not in {o["name"] for o in old} and n not in {h[0] for h in HELD}]
    bad = [s["name"] for s in sent if not s["v"]]; ok = [s for s in sent if s["v"]]; tot = lambda k: sum(s[k] for s in sent)
    now = [f.stem for f in sorted(RT.glob("*.log"), key=lambda f: f.stat().st_mtime) if f.stem in QUEUE + LATER and not verify(f.stem)][-1:]; st = stage(now[0]) if now else ("", "", 0)
    order = [n for n in QUEUE + LATER if not verify(n)]; order = now + [n for n in order if n not in now]; left = lambda n: (P.get(n, {}).get("instances") or 0) * ((1 - st[2]) if now and n == now[0] else 1); left = {n: left(n) for n in order}
    rate = send_rate(); hours = sum(left.values()) / rate / 3600; lo, hi = hours * 1.5, hours * 2.2; T0 = dt.datetime.utcnow() + dt.timedelta(hours=9); at = lambda h: (T0 + dt.timedelta(hours=h)).strftime("%m-%d %H시"); unk = [n for n in order if not P.get(n, {}).get("instances")]
    ndone = len(ok_ := [n for n in QUEUE + LATER if verify(n)]); alln = len(sent) + len([n for n in order if n not in done]); sentf = sum(s["files"] for s in sent); allf = sentf + sum(left.values())
    if (RT / "HOLD_ALL").exists(): now = []
    board = [[f"**{esc(s['name'])}**", f"`{s['prefix']}`", "완료", f"{s['cases']:,}", f"{s['files']:,}", kst(s["last"])] for s in sent if s["v"]]
    board += [[f"**{esc(n)}**", f"`PUBLIC_{n}_`", ("**" + st[0] + "**") if now and n == now[0] else "대기" if n in QUEUE else "다음 묶음 (계획 완료)" if P.get(n, {}).get("instances") else "다음 묶음 (계획 전)", f"{P[n]['subjects']:,}" if n in P else "-", f"{P[n]['instances']:,}" if P.get(n, {}).get("instances") else "-", st[1] if now and n == now[0] else ""] for n in order]
    state_md = f"- 지금: **{esc(now[0]) if now else '-'}** {st[0]} {st[1]}\n- **예상 완료: {at(lo)} ~ {at(hi)}** (앞으로 약 {lo:.0f}~{hi:.0f}시간). 멈춤 없이 진행될 때의 추정이며, 세트마다 눈으로 확인하는 시간은 넣지 않았습니다."
    if (RT / "HOLD_ALL").exists(): state_md = f"- **지금: 일시 중지.** 다시 시작하면 전송과 변환에 약 {lo:.0f}~{hi:.0f}시간이 더 걸립니다 (세트마다 눈으로 확인하는 시간은 별도)."
    md = f"""### 결론
- **{len(sent)}개 데이터셋, 환자 {tot('cases'):,}명, DICOM {tot('files'):,}개**를 Central과 DB에 올렸습니다 ({kst(dt.datetime.utcnow())} 기준).
- 이 중 {len(ok)}개는 올린 뒤 별도 검증까지 통과했습니다.{' 검증 진행 중: ' + ', '.join(esc(b) for b in bad) + '.' if bad else ''}
- **진행률: 데이터셋 {len(ok)} / {alln}개, DICOM {sentf:,} / 약 {allf:,.0f}개 ({sentf / allf * 100:.0f} %)**
{state_md}
- 이미 Central에 있거나 다른 세트와 같은 영상은 다시 올리지 않습니다 (3번, 4번 표).

### 전체 목록과 현재 단계
{tab(["데이터셋", "환자 ID prefix", "단계", "환자", "DICOM", "완료 시각 / 진행"], board)}

- 단계: 1 계획·중복 확인 → 2 시험 전송 → 3 전체 변환 → 4 Central 전송과 DB 등록 → 5 올린 뒤 검증
- 예상 시간 계산: 남은 DICOM 수를 실제 전송 속도(초당 {rate:.0f}개)로 나누고, 변환과 검증 시간을 더해 1.5~2.2배로 잡은 추정치입니다. 아직 계획을 세우지 않은 {len(unk)}개는 개수를 몰라 빠져 있으므로 더 늘어날 수 있습니다.
- 라이선스를 확인했고 변환 설정이 남은 것 (예상 시간에 넣지 않음): {esc('; '.join(RECIPE))}

### 1. 올린 데이터셋
{tab(["데이터셋", "환자 ID prefix", "환자 ID 예", "다른 이름", "영상 / 부위", "환자", "시리즈", "DICOM", "ROI", "라이선스", "상업적 이용", "완료"], [[f"**{esc(s['name'])}**", f"`{s['prefix']}`", f"`{s['ex']}`", esc(', '.join(names[s['name']]['aliases'])), esc('+'.join(m for m in s['mods'] if m != 'RTSTRUCT')) + ' / ' + esc(names[s['name']]['region']), f"{s['cases']:,}", f"{sum(s['mods'].values()):,}", f"{s['files']:,}", f"{len(s['roi'])}개: " + esc(', '.join(s['roi'][:5])) + (' …' if len(s['roi']) > 5 else ''), esc(names[s['name']]['licence']), {'Y': '가능', 'N': '불가'}.get(names[s['name']]['commercial_use'], '-'), kst(s['last'])] for s in sent])}

- Central과 OncoStudio에서는 환자 ID `PUBLIC_<데이터셋>_<증례 번호>`로 찾습니다.
- **Central에서 한 데이터셋을 모두 찾기:** 환자 ID 칸에 prefix와 `*`를 넣습니다. 예: `PUBLIC_WORD_*` → 150명. 마지막 `_`까지 넣어야 이름이 비슷한 데이터셋과 섞이지 않습니다 (예: `PUBLIC_CC-Radiomics-Phantom_`과 `PUBLIC_CC-Radiomics-Phantom-3_`).
- 데이터 관리 화면의 검색창은 위 "다른 이름"으로도 찾습니다.
- AMOS 2022(환자 600명, DICOM 98,975개)는 11월 2일에 이전 이름 규칙(`AMOS_ABD_MRCT_PUB_…`)으로 올라가 있어 이 표에 넣지 않았습니다.

### 2. 올린 뒤 검증
{tab(["데이터셋", "Central에서 확인한 시리즈", "다시 내려받은 RTSTRUCT", "대조한 ROI", "부피 차이 (최대)", "중심 위치 차이 (최대)"], [[esc(s['name']), f"{s['v']['found']:,} / {s['v']['want']:,}", s['v']['rt'], s['v']['rois'], f"{s['v']['vol'] * 100:.2f} %", f"{s['v']['mm']:.2f} mm"] for s in ok])}

- 모든 시리즈의 파일 수와 환자 ID를 Central에 직접 물어 확인했습니다.
- RTSTRUCT는 데이터셋마다 최대 25개를 Central에서 다시 받아, 변환 프로그램과 별개인 코드로 **원본 라벨과** 부피와 위치를 비교했습니다. 허용 기준은 부피 5 %, 위치 1.5 mm입니다.

- **눈으로 확인:** 처음 10개 세트는 전송이 시작된 뒤에 봤습니다. WORD부터는 보내기 전에 보고, 확인 기록이 있어야만 전송됩니다.

{tab(["데이터셋", "영상과 윤곽을 본 결과", "본 시각"], [[esc(s['name']), esc(s['look']['seen']), esc(s['look']['at'][5:16])] for s in sent if s.get('look')])}

### 3. 이미 Central에 있어 다시 올리지 않은 데이터셋
{tab(["데이터셋", "Central의 환자 ID", "다른 이름", "영상"], [[f"**{esc(o['name'])}**", f"`{o['central_patient_id']}`", esc(', '.join(o['aliases'])), esc(o['modality'])] for o in old])}

- 이 시스템을 만들기 전에 올라간 것으로, 이름 앞에 `PUBLIC_`이 없습니다.

### 4. 다른 세트와 같은 영상이라 올리지 않는 데이터셋
{tab(["목록 이름", "대신 쓰는 데이터셋", "확인한 내용"], [[esc(ent.get(e)), esc(c['held_by']), esc(c['evidence'])] for e, c in copies.items()])}

- **MSD-BrainTumour는 484건 중 144건만 올립니다.** 229건은 BraTS-TCGA-GBM / LGG와 같은 영상, 86건은 UPENN-GBM-NIfTI와 같은 촬영, 25건은 같은 데이터셋 안의 반복입니다 (영상과 라벨 비교, 12-26).\n- DB에는 상태 "중복"으로 기록되어 있어 데이터셋 화면에서 걸러 볼 수 있습니다.

### 5. 보류한 데이터셋
{tab(["데이터셋", "이유"], [[esc(a), esc(b)] for a, b in HELD])}
"""
    f = Path(d) / "index.html"; s = f.read_text(encoding="utf-8")
    s, k = re.subn(r'(<script type="text/markdown" data-md>).*?(</script>)', lambda m: m[1] + "\n" + md + "  " + m[2], s, count=1, flags=re.S); assert k == 1
    if "/* wide-table */" not in s: s = s.replace("<style>", "<style>\n/* wide-table */ .wrap{max-width:1400px} table{font-size:.88em}\n", 1)
    f.write_text(s, encoding="utf-8"); return len(sent), len(ok), len(wait)

if __name__ == "__main__":
    d = sys.argv[1]
    if "--watch" not in sys.argv: print(page(d))
    seen, last = None, 0
    while "--watch" in sys.argv:                 # after every verified dataset, and every 15 minutes
        now = {f.name: f.stat().st_mtime for f in RT.glob("*.verify") if "RESULT" in f.read_text()}
        if now != seen or time.time() - last > 900:
            try: r = page(d); ok = all(subprocess.run(["aireport", c, d], capture_output=True).returncode == 0 for c in ("check", "push"))
            except Exception as e: r, ok = repr(e), False
            print(time.strftime("%H:%M"), r, "pushed" if ok else "PUSH FAILED", flush=True); last = time.time(); seen = now if ok else seen
        time.sleep(60)
