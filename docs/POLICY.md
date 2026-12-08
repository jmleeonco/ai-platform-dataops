# 데이터셋 이름 · 환자 ID 규칙

버전 v1.1 · 2026-12-08 발효 (v1.0: 2026-12-07) · 결정: 이종민 · 정본: Notion "04-1. Data prefix 규칙" (https://app.notion.com/p/36839514d38180d3a8d3e2b242549e68)

환자 ID는 공개 데이터 `PUBLIC_<데이터셋명>_<원본 케이스 ID>`, 사내 데이터 `<데이터셋명>_<원본 케이스 ID>` 입니다. 출처·부위·modality·라이선스 코드는 ID에 넣지 않고 데이터 DB에 기록합니다.

**v1.1 (2026-12-08) 변경점:** 공개 데이터의 환자 ID 앞에 `PUBLIC_` 을 붙인다. 이유: PACS나 OncoStudio의 환자 목록은 PatientID로만 검색되고, DB의 "출처" 필드는 거기서 보이지 않는다. `PUBLIC_*` 로 검색하면 공개 데이터 전체가 나오고, 나머지는 사내 데이터다. 데이터셋명 자체(등록부, 별칭, 검색, (0012,0020))에는 붙이지 않는다. 이미 Central에 있는 데이터(AMOS 2022)는 바꾸지 않는다.

## 1. 목적과 적용 범위

- 사내에 들이는 모든 데이터셋의 **데이터셋명**과 **환자 ID(PatientID)**를 정하는 규칙이다. NAS, Central SCP, 로컬 SCP, 플랫폼 DataOps에서 같은 이름을 쓴다.
- **2026-12-07 이후 새로 들이는 데이터셋**에 적용한다.
- 그 전에 부여된 prefix(v0.x 규칙과 그 이전 legacy)는 **그대로 둔다**. 이미 Central SCP에 있는 데이터의 ID는 바꾸지 않는다. 예: AMOS 2022는 `AMOS_ABD_MRCT_PUB_…` 그대로.

## 2. 환자 ID 형식

```
공개 데이터:  PUBLIC_<데이터셋명>_<원본 케이스 ID>
사내 데이터:  <데이터셋명>_<원본 케이스 ID>
```

- 예: `PUBLIC_NSCLC-Radiomics_LUNG1-233` (공개), `SMC-Esophagus_0001` (사내)
- **공개 데이터** = 공개된 곳(TCIA, 챌린지, Zenodo, figshare, Decathlon 등)에서 받은 데이터. 라이선스와 상관없다. 공개 데이터로 만든 합성 데이터도 공개 데이터다.
- **사내 데이터** = 병원·회사 데이터. 데이터셋명이 `<기관 코드>-<내용>` 이다 (§6).
- 공개 / 사내는 DB의 데이터셋 필드다. 플랫폼이 데이터셋명으로 정하고(앞에 기관 코드가 있으면 사내) `PUBLIC_` 을 붙인다. **손으로 입력하지 않는다.**
- `PUBLIC` 은 예약어다 (대소문자 무관). 데이터셋명이나 기관 코드로 쓸 수 없다.
- ID를 읽을 때: `PUBLIC_` 으로 시작하면 그것을 먼저 떼고, 그다음 **첫 번째 언더스코어**가 구분자다. 그 앞이 데이터셋명, 뒤가 제공처의 케이스 ID다. 그래서 데이터셋명에는 언더스코어를 쓰지 않는다.
- PatientName에도 같은 문자열을 넣는다.
- 전체 길이는 `PUBLIC_` 을 포함해 64자 이하 (DICOM 한계).

## 3. 데이터셋명 규칙

| 규칙 | 내용 |
| --- | --- |
| 한 데이터셋 = 이름 하나 | 들일 때 한 번 정하고 바꾸지 않는다. 다른 이름(별칭)은 검색용으로만 DB에 적는다. |
| 공개 데이터 | **제공처가 쓰는 공식 이름** 그대로. 공백은 하이픈으로. 예: `NSCLC-Radiomics`, `RIDER-Lung-CT`, `Pancreas-CT` |
| 묶음 데이터 | 묶음 약칭 + 내용. Medical Segmentation Decathlon은 Task 번호가 아니라 장기 이름: `MSD-Liver`, `MSD-Lung`, `MSD-Pancreas` |
| 사내·병원 데이터 | `<기관 코드>-<내용>`. 기관 코드는 §6 표. 예: `SMC-Esophagus`, `YCC-HNN`, `NCC-Cervix-MR` |
| 합성 데이터 | 생성기 이름을 이름에 남긴다. 예: `TumorSynth-Esophagus`. 실제 환자 데이터와 섞이지 않게 하기 위함이다. |
| 허용 문자 | 영문 대소문자, 숫자, 하이픈(`-`). 언더스코어·공백·한글·괄호 불가 |
| 길이 | 3~32자, 영문자로 시작, 하이픈으로 끝나지 않음 |
| 중복 | 기존 데이터셋명, 기존 prefix(legacy 포함)와 대소문자 무시하고 겹치지 않음 |

## 4. 케이스 ID 규칙

- **제공처의 원래 케이스 ID를 그대로** 쓴다. 논문, 제공처 표, 라벨 파일과 바로 맞춰 볼 수 있어야 한다.
- 허용 문자는 영문, 숫자, `-` `_` `.` 이다. 그 밖의 문자가 있으면 하이픈으로 바꾸고, 바꾼 대응표를 DB에 남긴다.
- **환자 한 명 = ID 하나.** 같은 환자의 여러 시퀀스(T1, T2 등)나 여러 시점은 같은 환자 ID 아래의 시리즈 / 검사로 둔다. 환자를 나눠 세지 않는다.
- 제공처 ID가 없으면 `0001`부터 네 자리 순번을 붙이고 대응표를 DB에 남긴다.

## 5. 메타데이터는 어디에 두나

| 정보 | 위치 | 이유 |
| --- | --- | --- |
| 출처, 기관, 국가 | **DB** | 데이터셋에 대한 사실이다. 나중에 고쳐질 수 있고, 검색·집계해야 한다. |
| 라이선스, 상업적 이용 가능 여부(NC), 외부 반출 금지(Internal Only) | **DB** | 사용 시점에 확인하고 막아야 한다. 헤더는 파일마다 굳은 사본이라 그 일을 못 한다. |
| 실제 / 합성, 학습·검증 역할 | **DB** (합성 여부는 이름에도) | 위와 같다. |
| 부위, modality | 따로 적지 않음 | 영상의 원래 헤더에 이미 있다. DB에는 집계용으로 기록한다. |
| 데이터셋명 | **환자 ID + 헤더** | PACS에서 파일만 봐도 어느 데이터셋인지 알 수 있어야 한다. |

헤더에 쓰는 값은 아래뿐이다. 나머지 원본 태그는 건드리지 않는다 (비식별화는 사용자가 켤 때만 한다).

| DICOM 태그 | 값 |
| --- | --- |
| (0010,0020) PatientID, (0010,0010) PatientName | 공개 `PUBLIC_<데이터셋명>_<원본 케이스 ID>`, 사내 `<데이터셋명>_<원본 케이스 ID>` |
| (0012,0020) Clinical Trial Protocol ID | 데이터셋명 (`PUBLIC_` 없이) |
| (0012,0021) Clinical Trial Protocol Name | 데이터셋의 전체 제목 |
| (0012,0010) Clinical Trial Sponsor Name | 출처 (제공 기관 또는 저장소, 예: TCIA) |
| (0012,0040) Clinical Trial Subject ID | 원본 케이스 ID |

원본에 이 태그 값이 이미 있으면 원래 값을 DB의 반입 기록에 남기고 위 값으로 쓴다.

## 6. 기관 코드 (사내·병원 데이터의 데이터셋명에 사용)

| 기관 | 코드 |
| --- | --- |
| 사내데이터 / Internal Dataset | `INT` |
| 연세암병원 | `YCC` |
| 강남세브란스 | `SVG` |
| 용인세브란스 | `SVY` |
| 신촌세브란스 | `SVS` |
| 신촌세브란스 영상의학과 | `SVR` |
| 삼성서울병원 | `SMC` |
| 성모병원 | `STMARY` |
| 영남대학교병원 | `YUMC` |
| 국립암센터 | `NCC` |
| 서울대병원 | `SNUH` |
| OneMedNet | `OMN` |
| Helix 수의 | `HELIX` |
| 출처 미상 (확인할 길이 없을 때만) | `UNK` |

새 기관은 Curator가 확인한 뒤 이 표에 추가한다.

## 7. 예시

| 데이터셋 | 공개 / 사내 | 데이터셋명 | 환자 ID 예 |
| --- | --- | --- | --- |
| NSCLC-Radiomics (TCIA) | 공개 | `NSCLC-Radiomics` | `PUBLIC_NSCLC-Radiomics_LUNG1-233` |
| RIDER Lung CT (TCIA) | 공개 | `RIDER-Lung-CT` | `PUBLIC_RIDER-Lung-CT_<id>` |
| Colorectal-Liver-Metastases (TCIA) | 공개 | `CRLM` | `PUBLIC_CRLM_<id>` |
| Decathlon Task03 Liver | 공개 | `MSD-Liver` | `PUBLIC_MSD-Liver_liver_12` |
| Decathlon Task02 Heart | 공개 | `MSD-Heart` | `PUBLIC_MSD-Heart_la_003` |
| UPENN-GBM | 공개 | `UPENN-GBM` | `PUBLIC_UPENN-GBM_<id>` |
| 삼성서울 식도암 | 사내 | `SMC-Esophagus` | `SMC-Esophagus_<id>` |
| 국립암센터 자궁경부 MR | 사내 | `NCC-Cervix-MR` | `NCC-Cervix-MR_<id>` |
| TumorSynth 식도 (합성, 공개 데이터로 생성) | 공개 | `TumorSynth-Esophagus` | `PUBLIC_TumorSynth-Esophagus_<id>` |

| 나쁜 예 | 이유 |
| --- | --- |
| `TCIA_THX_CT_LUNG1_NC_LUNG1-233` | 데이터셋명이 없어 무엇인지 알 수 없음 (이전 규칙) |
| `NSCLC_Radiomics_LUNG1-233` | 데이터셋명에 언더스코어 |
| `Decathlon-Task03_liver_12` | Task 번호로는 내용을 알 수 없음 |
| `NSCLC-Radiomics_LUNG1-233` (v1.1 이후 새 반입) | 공개 데이터인데 `PUBLIC_` 이 없음 |
| 데이터셋명 `PUBLIC-Lung` 또는 기관 코드 `PUBLIC` | `PUBLIC` 은 예약어 |

## 8. 절차와 변경 금지

1. 수집자가 데이터셋명을 제안한다.
2. Curator가 확인해 확정하고, 플랫폼 DataOps에 이름과 별칭을 등록한다.
3. 플랫폼이 이 규칙으로 ID를 검사한다. 규칙에 맞지 않으면 반입이 시작되지 않는다.
4. 먼저 한 케이스를 로컬 SCP로 보내 확인한 뒤, 승인하면 Central로 보낸다.

- **Central로 보낸 뒤에는 데이터셋명과 환자 ID를 바꾸지 않는다.** 로컬 SCP 시험 전송 단계에서는 바꿀 수 있다. v1.1도 Central에 있는 데이터는 바꾸지 않는다 (AMOS 2022는 `AMOS_ABD_MRCT_PUB_…` 그대로). 로컬 SCP로만 시험 전송한 공개 데이터셋은 `PUBLIC_` ID로 다시 보낸다.
- 폐기·통합·분할할 때도 이름은 기록에 그대로 남긴다.

이전 규칙(v0.1~v0.6, `<출처코드>_<부위>[_<modality>][_<하위종별>]`)은 2026-12-07에 폐기되었고, 기존 prefix를 해석할 때만 Notion 페이지 맨 아래 토글에서 참고한다.
