"""Other names and facts of every labelled public dataset, for the registry (dataset_names): the search finds a dataset by
any alias. DUP = a copy that is NOT uploaded: its names point at the dataset that holds the same images.
`python names.py --write` registers what is in Central (own uploads and the older ones); publish_set.py uses META too."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
M = lambda n, organ, e, reg, mod, *x: dict(aliases=[f"Task{n:02d}_{organ}", f"Decathlon {organ}", f"MSD Task{n:02d}", *x], entry=e, region=reg, modality=mod)
A = lambda *a, e=None, reg=None, mod="CT", **k: dict(aliases=list(a), entry=e, region=reg, modality=mod, **k)
META = {
 "MSD-BrainTumour": M(1, "BrainTumour", 13, "HNN", "MR", "BRATS (MSD)"), "MSD-Heart": M(2, "Heart", 14, "THX", "MR", "Left Atrium (MSD)"),
 "MSD-Liver": dict(M(3, "Liver", 15, "ABD", "CT", "LiTS", "LiTS17", "Liver Tumor Segmentation Challenge"), note="[중복 정리] LiTS(서버 사본 28건)는 같은 영상이라 따로 올리지 않음 (표본 4건 대조 2026-12-23)"),
 "MSD-Hippocampus": M(4, "Hippocampus", 16, "HNN", "MR"), "MSD-Prostate": M(5, "Prostate", 17, "PEL", "MR"), "MSD-Pancreas": M(7, "Pancreas", 19, "ABD", "CT"),
 "MSD-HepaticVessel": M(8, "HepaticVessel", 20, "ABD", "CT"), "MSD-Spleen": M(9, "Spleen", 21, "ABD", "CT"), "MSD-Colon": M(10, "Colon", 22, "ABD", "CT"),
 "CT-ORG": A("CTORG", "CT Organ Segmentation", e=23, reg="HN, THX, ABD, PEL"),
 "WAW-TACE": A("WAWTACE", "Warsaw TACE HCC", reg="ABD"), "CPTAC-CCRCC": A("CPTAC-CCRCC-Tumor-Annotations", "Clear Cell Renal Cell Carcinoma", reg="THX, ABD", mod="CT, MR"), "CPTAC-PDA": A("CPTAC-PDA-Tumor-Annotations", "Pancreatic Ductal Adenocarcinoma", reg="ABD", mod="CT, MR"),
 "CTPelvic1K": A("CT Pelvic 1K", "CTPelvic1K CLINIC", "CLINIC-metal", reg="PEL"), "Pancreas-CT": A("NIH Pancreas-CT", "TCIA Pancreas-CT", "NIH-82", reg="ABD"), "ISBI-MR-Prostate-2013": A("NCI-ISBI 2013", "ISBI 2013 Prostate", "Prostate3T", "ProstateDx", reg="PEL", mod="MR"),
 "Prostate-3T": A("Prostate3T", "Prostate 3T SV NVB", reg="PEL", mod="MR"), "PROSTATE-DIAGNOSIS": A("ProstateDx", reg="PEL", mod="MR"),
 "CHAOS-CT": A("CHAOS", "Combined Healthy Abdominal Organ Segmentation", reg="ABD"), "CHAOS-MR": A("CHAOS", "Combined Healthy Abdominal Organ Segmentation", "CHAOS T1-DUAL T2-SPIR", reg="ABD", mod="MR"),
 "Freeman-Sarcopenia": A("Freeman Sarcopenia Detection Dataset", "SMIT_data", "L3 skeletal muscle", reg="ABD"),
 "TotalSegmentator-MR": A("TotalSegmentator MRI", "TotalsegmentatorMRI_dataset_v200", reg="HN, THX, ABD, PEL", mod="MR"),
 "IRCADb-01": A("3D-IRCADb-01", "3D-IRCADb", "3Dircadb", e=8, reg="ABD"), "WORD": A("WORD-V0.1.0", "Whole abdominal ORgan Dataset", e=9, reg="ABD"),
 "KiTS23": A("KiTS 2023", "KiTS19", "KiTS 2019", "C4KC-KiTS", "Kidney Tumor Segmentation", e=7, reg="ABD", note="[중복 정리] KiTS19는 같은 영상이라 따로 올리지 않음 (증례 번호 동일, 표본 4건 대조 2026-12-23)"),
 "PericardialEffusion-USB": A("PericardialEffusion_USB", "pleural_pericard_effusion", "periDown", e=33, reg="THX"), "HNTSMRG24": A("HNTS-MRG", "HNTS-MRG 2024", e=112, reg="HNN", mod="MR"),
 "SPIDER": A("SPIDER lumbar spine", "Lumbar spine MRI", e=273, reg="SPN", mod="MR"), "BraTS-TCGA-GBM": A("TCGA-GBM segmentations", "Pre-operative_TCGA_GBM", e=205, reg="HNN", mod="MR"),
 "BraTS-TCGA-LGG": A("TCGA-LGG segmentations", "Pre-operative_TCGA_LGG", e=206, reg="HNN", mod="MR"), "UPENN-GBM-NIfTI": A("UPENN-GBM", "UPenn GBM", reg="HNN", mod="MR"),
 "Pretreat-MetsToBrain": A("Pretreat-MetsToBrain-Masks", "BraTS-MET", e=104, reg="HNN", mod="MR"), "Colorectal-Liver-Metastases": A("CRLM", "CRLM-CT", "Colorectal_Liver_Metastases", e=324, reg="ABD"),
 "Adrenal-ACC-Ki67-Seg": A("Adrenal_Ki67_Seg", "Adrenocortical carcinoma Ki67", e=86, reg="ABD"), "Prostate-Anatomical-Edge-Cases": A("Prostate-AEC", e=254, reg="PEL"),
 "Soft-tissue-Sarcoma": A("STS", "Soft tissue sarcoma McGill", e=225, reg="EXT", mod="CT, MR"), "CC-Tumor-Heterogeneity": A("CCTH", "Cervical Cancer Tumor Heterogeneity", e=228, reg="PEL", mod="MR"),
 "HCC-TACE-Seg": A("HCC-TACE", e=191, reg="ABD"), "Mediastinal-Lymph-Node-SEG": A("Mediastinal Lymph Node", e=247, reg="THX"), "CT-Lymph-Nodes": A("CT Lymph Nodes", "MED_LYMPH", "ABD_LYMPH", e=253, reg="THX, ABD"),
 "Breast-MRI-NACT-Pilot": A("UCSF-BR", "NACT Pilot", e=94, reg="THX", mod="MR"), "QIBA-VolCT-1B": A("QIBA VolCT", e=115, reg="THX"), "Pediatric-CT-SEG": A("Pediatric CT", e=248, reg="THX, ABD, PEL"),
 "ISPY1": A("I-SPY 1", "ACRIN 6657", e=232, reg="THX", mod="MR"), "NSCLC-Radiogenomics": A("NSCLC Radiogenomics", "R01 Stanford", e=251, reg="THX"), "TCIA-4D-Lung": A("4D-Lung", "HM10395", e=85, reg="THX"),
 "NSCLC-Radiomics": A("Lung1", "MAASTRO Lung1", "NSCLC Radiomics", e=117, reg="THX"), "NSCLC-Interobserver1": A("NSCLC-Radiomics-Interobserver1", "interobs05", reg="THX"), "LCTSC": A("Lung CT Segmentation Challenge 2017", "AAPM Thoracic Auto-segmentation Challenge", reg="THX"),
 "CC-Radiomics-Phantom": A("Credence Cartridge Radiomics Phantom", "CCR1", reg="PHANTOM"), "CC-Radiomics-Phantom-3": A("Credence Cartridge Radiomics Phantom 3", "CCR-3", reg="PHANTOM"), "Pancreatic-CT-CBCT-SEG": A("Pancreas CT-CBCT", "Pancreas-CT-CB", e=173, reg="ABD"),
 "QIN-PROSTATE-Repeatability": A("PCAMPMRI", "QIN Prostate", reg="PEL", mod="MR"), "Vestibular-Schwannoma-SEG": A("VS-SEG", "Vestibular Schwannoma", reg="HNN", mod="MR")}
# in Central since before this system, under the bare case ID; not sent again
OLD = {
 "TotalSegmentator-CT": A("TotalSegmentator v2", "Totalsegmentator_dataset_v201", "TotalSegmentator dataset", "s0001", reg="HN, THX, ABD, PEL", title="TotalSegmentator CT dataset v2.0.1", source="Zenodo", licence="CC BY 4.0", commercial_use="Y", root="Totalsegmentator_dataset_v201", form="sNNNN", note="[ROI] 장기 117종 중 그 CT에 있는 것만. RTSTRUCT 5개: 시리즈 설명 4_total = 전부, bones / vessels / muscles / soft_tissue = 나눈 것 (같은 윤곽이 두 번 나오므로 하나만 쓸 것). [영상] 1.5 mm 등방으로 다시 표본화된 CT, 일부는 몸의 일부만 있음"),      # 1,228 of 1,228 case IDs in Central, 60 of 60 with the same slice count, s1366 with all 79 non-empty ROIs, 2026-12-27
 "MSD-Lung": dict(M(6, "Lung", 18, "THX", "CT", "lung_001"), title="Medical Segmentation Decathlon Task06_Lung", source="Medical Segmentation Decathlon", licence="CC-BY-SA 4.0", commercial_use="Y", root="Decathlon/Task06_Lung", form="lung_NNN"),
 "HaN-Seg": A("HaN-Seg 2023", "HaN-Seg2023", "case_01 (HaN-Seg)", e=28, reg="HNN", mod="CT, MR", title="HaN-Seg: head and neck organ-at-risk CT & MR", source="Grand Challenge", commercial_use="N", root="HaN-Seg The head and neck organ-at-risk CT&MR segmentation dataset/HaN-Seg", form="case_NN"),
 "PROSTATEx-Seg-HiRes": A("PROSTATEx HiRes", "ProstateX-0004", e=211, reg="PEL", mod="MR", title="PROSTATEx-Seg-HiRes", source="TCIA", commercial_use="Y", root="PROSTATEx-Seg-HiRes", form="ProstateX-NNNN"),
 "NSCLC-Radiomics": A("Lung1", "MAASTRO Lung1", "NSCLC Radiomics", "LUNG1-001", e=117, reg="THX", title="NSCLC-Radiomics (Lung1)", source="TCIA", commercial_use="N", root="NSCLC-Radiomics", form="LUNG1-NNN"),      # 422 of 422 studies found in Central with CT + RTSTRUCT, 2026-12-24
 "Prostate-Anatomical-Edge-Cases": A("Prostate-AEC", "Prostate-AEC-001", e=254, reg="PEL", title="Prostate-Anatomical-Edge-Cases", source="TCIA", commercial_use="Y", root="Prostate-Anatomical-Edge-Cases", form="Prostate-AEC-NNN")}      # 131 of 131
# catalogue entry -> (the dataset that holds the same images, what was compared): not uploaded
COPIES = {
 6: ("MSD-Liver", "LiTS: 서버의 Training Batch 1 (28건) 중 4건을 MSD-Liver와 대조 (2026-12-23): 3건은 픽셀까지 같고 volume-0은 크기만 같고 픽셀이 다름"),
 275: ("KiTS23", "KiTS19: 4건을 KiTS23의 같은 번호 증례와 대조, 4건 모두 픽셀까지 같음 (2026-12-23)"),
 95: ("KiTS23", "C4KC-KiTS: 목록에 'KiTS 2019와 동일'로 적혀 있음. 우리가 픽셀을 대조하지는 않음")}
META["MSD-Heart"]["note"] = "[방향 주의] 원본 NIfTI 헤더에 방향 정보가 없음(기본값 RAS). 헤더는 축상면이라 하지만 실제 단면은 시상면. 영상과 윤곽은 서로 일치함. 좌우·앞뒤를 쓰는 작업 전에는 방향 보정 필요."
META["CC-Tumor-Heterogeneity"]["note"] = "[ROI 이름 주의] 제공처 RTSTRUCT의 두 ROI 이름이 같음 (예: Ut-MRT2-Sag-1). ROI 번호로 구분: 1 = 자궁, 2 = 종양 (눈으로 보고 30개 파일 전체에서 크기·포함 관계로 확인 2026-12-24). 23명 중 CCTH-A01~A12, B01은 이전에 다른 이름으로 이미 Central에 있어 B02~B11만 올림."
META["UPENN-GBM-NIfTI"]["note"] = "[ROI 뜻] necrotic_core = 제공처의 NCR (necrotic tumor core). 논문(Bakas 2022, doi 10.1038/s41597-022-01560-7) 정의: 괴사뿐 아니라 조영되지 않거나 약하게 조영되는 종양 부분도 포함. 사람이 고친 라벨(images_segm)이 있는 증례만 올림, 자동 분할(automated_segm)은 제외."
META["Soft-tissue-Sarcoma"]["note"] = "[ROI 뜻] GTV_Edema (CT에서는 GTV_Res+edema) = 종양 + 부종, GTV_Mass (CT에서는 GTV_Research) = 종양 (STS_046에서 눈으로 확인 2026-12-26). STS_008은 이 시스템 이전에 이미 Central에 있어 제외."
META["MSD-Liver"]["note"] = "[ROI 뜻] liver에는 종양 자리가 빠져 있음. 간 전체 = liver + cancer."
META["HCC-TACE-Seg"]["note"] = "[주의] Portal vein 라벨은 제공처 원본부터 거칠고 작은 조각이 많음. HCC_089는 라벨이 다른 CT를 가리켜 제외 (눈으로 확인 2026-12-24)."
META["Pancreatic-CT-CBCT-SEG"]["note"] = "[주의] CBCT의 폐 윤곽은 CBCT가 찍히지 않은 빈 영역까지 이어짐. CBCT 밝기 값은 HU와 다름 (제공처 원본, 눈으로 확인 2026-12-24)."
META["Vestibular-Schwannoma-SEG"]["note"] = "[ROI 뜻] TV = 종양, *Skull = 머리 둘레를 두른 선 (머리뼈 분할 아님)."
META["KiTS23"]["note"] = "[ROI 뜻] kidney에는 종양과 낭종 자리가 빠져 있음. 신장 전체 = kidney + tumor + cyst."
META["CT-Lymph-Nodes"]["note"] = "[ROI 이름] 림프절이 여러 개인 증례는 림프절마다 'Lymph node segmentation ID : N', 하나뿐인 증례는 'abdominal lymph node' 또는 'mediastinal lymph node'. 림프절 전체 = 한 환자의 ROI를 모두 합침."
META["NSCLC-Interobserver1"]["note"] = "[ROI] 같은 종양을 관찰자 5명이 각각 그림: GTV-1vis-1~5 = 손으로 그림, GTV-1auto-1~5 = 반자동. GTV-2… 등은 다른 병변 (림프절 등). treshold / suv는 역치로 만든 윤곽. 학습에 쓸 때는 한 벌만 고르거나 합의 윤곽을 만들 것. 제공처의 SEG는 같은 윤곽이라 올리지 않음"
META["NSCLC-Radiogenomics"]["note"] = "[ROI] Tumor = 폐종양 (TCIA: segmentation maps of tumors). 제공처 파일의 이름은 Heart / Tissue / Segmentation으로 잘못되어 있어 바꿈, 원래 이름은 시리즈 설명에 있음. [중복] 144명 중 63명은 Central의 MSD-Lung(lung_NNN)과 같은 CT라 올리지 않음. MSD-Lung 시험용 32건(라벨 없음)과 같은 CT는 여기에 라벨과 함께 있음"
META["QIN-PROSTATE-Repeatability"]["note"] = "[ROI] Lesion = 의심 병변, Normal = 말초대 안의 정상 조직 표본 (정상 장기 전체가 아님), Prostate = 전립선 전체. 같은 환자를 두 번 촬영한 재현성 자료: T2, ADC, DCE subtraction 각각에 따로 그린 윤곽"
META["TotalSegmentator-MR"]["note"] = "[ROI] 장기 50종, 제공처가 모델과 사람 수정을 되풀이해 만든 라벨. MR에 없는 장기는 ROI가 없음 (빈 마스크). [영상] 여러 시퀀스와 촬영 방향이 섞여 있음; 616개 중 127개는 IDC(미국 NCI 공개 자료)의 영상 (제공처 meta.csv의 source)"
META["CT-ORG"]["note"] = "[중복] 140건 중 131건은 MSD-Liver(LiTS)와 같은 CT라 올리지 않음. 그 CT의 CT-ORG 라벨(폐, 뼈, 콩팥, 방광, 간)도 아직 Central에 없음. 올린 것은 PET-CT의 CT 9건뿐. [ROI] 증례 20은 시험용으로 모든 장기를 사람이 확인; 나머지 8건의 폐와 뼈는 자동 분할이라 평가용으로 쓰지 말 것 (제공처 설명)"
META["WAW-TACE"]["note"] = "[ROI] HCC_<번호> = 간세포암 하나씩, 영상의학과 의사가 그림 (번호는 제공처 번호, 0부터). [영상] 환자마다 종양을 그린 한 시점의 CT만 올림 (시리즈 출처 파일명의 숫자: 0 비조영, 1 동맥기, 2 문맥기, 3 지연기). 라벨이 없는 나머지 시점과, 사람이 고치지 않은 TotalSegmentator 자동 장기 라벨은 올리지 않음. [사용 조건] CC BY 4.0이지만 제공처 페이지에 '과학 연구 목적으로만'이라 적혀 있어 상업적 이용 N"
META["CPTAC-CCRCC"]["note"] = "[ROI 주의] ROI 이름은 병변이 있는 장기: 'RT KIDNEY - 1'은 신장이 아니라 오른쪽 신장의 1번 병변 (장기 전체 윤곽은 없음). RECIST 1.1에 따라 검사마다 최대 5개, 장기마다 2개까지만 그렸으므로 병변이 모두 표시된 것은 아님. 영상의학과 의사가 그리고 다른 전문의가 검토 (TCIA CPTAC-CCRCC-Tumor-Annotations). RTSTRUCT 하나에 병변 하나. [제외] 시작점(SEED POINT) 파일, No Findings 파일, 라벨이 없는 시리즈"
META["CPTAC-PDA"]["note"] = "[ROI 주의] ROI 이름은 병변이 있는 장기: 'RT KIDNEY - 1'은 신장이 아니라 오른쪽 신장의 1번 병변 (장기 전체 윤곽은 없음). RECIST 1.1에 따라 검사마다 최대 5개, 장기마다 2개까지만 그렸으므로 병변이 모두 표시된 것은 아님. 영상의학과 의사가 그리고 다른 전문의가 검토 (TCIA CPTAC-PDA-Tumor-Annotations). RTSTRUCT 하나에 병변 하나. [제외] 시작점(SEED POINT) 파일, No Findings 파일, 라벨이 없는 시리즈, PET에 그린 라벨"
META["Pancreas-CT"]["note"] = "[라벨] 제공처의 별도 파일을 화소 순서대로 원본 DICOM 시리즈에 RTSTRUCT로 붙임. 의대생이 그리고 영상의학과 의사가 확인. 라벨 파일의 방향 정보가 틀려 있어 80명 모두 화소로 대조해 맞춤. 췌장만 있음"
META["ISBI-MR-Prostate-2013"]["note"] = "[라벨] 제공처의 별도 파일을 화소 순서대로 원본 DICOM 시리즈에 RTSTRUCT로 붙임. peripheral_zone / central_gland. Prostate-3T와 PROSTATE-DIAGNOSIS 두 컬렉션에서 온 80명 (증례 이름 Prostate3T-, ProstateDx-). Prostate3T-01-0019는 제공처 라벨에 central_gland만 있고 전립선 거의 전체를 덮음. ProstateDx-01-0055는 라벨과 영상의 장수가 달라 제외"
META["Prostate-3T"]["note"] = "[라벨] 제공처의 별도 파일을 화소 순서대로 원본 DICOM 시리즈에 RTSTRUCT로 붙임. seminal_vesicles / neurovascular_bundles 라벨이 있는 15명만. 전립선(PZ / CG) 라벨이 있는 다른 환자는 ISBI-MR-Prostate-2013에 있음"
META["PROSTATE-DIAGNOSIS"]["note"] = "[라벨] 제공처의 별도 파일을 화소 순서대로 원본 DICOM 시리즈에 RTSTRUCT로 붙임. seminal_vesicles / neurovascular_bundles 라벨. ISBI-MR-Prostate-2013과 같은 환자는 다시 올리지 않음"
META["CTPelvic1K"]["note"] = "새로 모은 CLINIC 103명과 CLINIC-metal 중 라벨이 있는 14명만. sacrum / hip_left / hip_right / lumbar_spine. AI가 먼저 그리고 사람이 고친 라벨. 다른 공개 CT에 붙인 라벨(dataset1~5)은 올리지 않음. 논문은 CC BY-NC-SA 4.0, Zenodo는 CC BY 4.0으로 적혀 있어 비상업으로 기록. 마스크는 제공처 tar.gz에서 풀어 씀"
META["CHAOS-CT"]["note"] = "[라벨] 제공처의 별도 파일을 화소 순서대로 원본 DICOM 시리즈에 RTSTRUCT로 붙임. 간만 있음 (간 기증자, 건강한 간). CHAOS-MR과는 다른 환자이므로 번호가 같아도 같은 사람이 아님"
META["CHAOS-MR"]["note"] = "[라벨] 제공처의 별도 파일을 화소 순서대로 원본 DICOM 시리즈에 RTSTRUCT로 붙임. liver / kidney_right / kidney_left / spleen. T1-DUAL 시리즈에는 In-phase와 Out-phase 영상이 함께 들어 있고 라벨은 In-phase 영상에 붙음 (위치는 같음). CHAOS-CT와는 다른 환자"
META["Freeman-Sarcopenia"]["note"] = "[ROI] skeletal_muscle = 요추 3번 높이의 골격근 단면 (임상의가 그림). [영상] 증례마다 CT 5단면뿐, 2건은 10단면 (전체 CT가 아님)"
META["ISPY1"]["note"] = "[ROI] 역치로 자동 생성한 라벨 (사람이 그린 윤곽이 아님). 종양은 'PE Tumor VOI'를 쓸 것 (207명 중 161명에 있음): 관심영역 상자 안에서 조영 증가가 역치 이상인 부분 (역치 70~140 %는 시리즈 설명의 thresh). 'PE Tumor' = 같은 역치를 영상 전체에 적용한 것이라 심장, 혈관, 간 등 종양이 아닌 조영 부위도 들어 있음. 'Breast' = 배경 역치보다 밝은 부분 (유선 조직용, 유방 윤곽이 아님): 피부가 들어가고, 신호가 약한 MR에서는 몸 밖 잡음까지 덮음 (708개 중 234개가 영상의 20 % 이상을 덮음). 'Breast VOI' = 그 상자 안만, 잡음이 있을 수 있음. 제공처 원본이 그러함. 비어 있는 PE Tumor 라벨 66개는 올리지 않음. [영상] 시리즈의 약 절반은 조영 전후 3 또는 6 시점이 함께 있음 (같은 위치의 영상이 시점 수만큼 반복, 40개 표본 중 19개): 3D로 읽을 때 시점을 나눌 것"
META["TCIA-4D-Lung"]["note"] = "[ROI] 이름 끝의 _cNN = 호흡 위상 NN %. 같은 위상의 CT에 연결됨. 118_HM10395는 제공처 라벨 60개 중 54개가 다른 위상의 CT를 가리켜 제외. 114, 106번에 다른 위상의 이름이 섞인 ROI가 일부 있음"
META["Breast-MRI-NACT-Pilot"]["note"] = "[ROI] 역치로 자동 생성한 라벨 (사람이 그린 윤곽이 아님): PE Tumor = 조영 증가 70 % 이상인 부분, Breast = 유선 조직. 환자마다 치료 전후 여러 날짜의 MR. [영상] MR 189개 중 178개는 한 시리즈에 조영 전후 3~7 시점이 함께 있음 (같은 위치의 영상이 시점 수만큼 반복): 3D로 읽을 때 InstanceNumber 순서로 시점을 나눌 것. 윤곽은 첫 시점에 연결됨"
META["MSD-BrainTumour"]["note"] = "[중복 제외] 484건 중 144건만 올림. 229건은 BraTS-TCGA-GBM/LGG와 같은 영상, 86건은 UPENN-GBM-NIfTI와 같은 촬영, 25건은 같은 데이터셋 안의 반복 (픽셀·라벨 비교 2026-12-26, 짝 목록은 skill central-intake의 msd_braintumour_copies.json). 남은 증례에는 같은 환자를 다른 날 찍은 추적 영상이 섞여 있으니 학습/검증을 나눌 때 주의."
def fields(name):
    m = dict(META.get(name) or {}); return dict(aliases=m.get("aliases", ()), catalog_entry_id=m.get("entry"), region=m.get("region"), modality=", ".join(filter(None, [m.get("modality"), "RTSTRUCT"])) if m else None), m.get("note", "")
def main(write):
    from dataops import db, naming
    from dataops.config import load_settings
    with db.connection(load_settings().db) as c:
        have = {r["name"]: r for r in naming.all_names(c)}
        for n, r in have.items():
            if n not in META or n in OLD or not r["dataset_uuid"]: continue      # OLD = in Central before this system: its record must not become "sent by us"
            f, note = fields(n); note = " ".join(x for x in (note, "Central 전송 2026-12-23 이후, PatientID PUBLIC_" + n + "_<증례>") if x)
            print("own", n, f, note)
            if write: naming.register(c, n, title=r["title"], source=r["source"], dataset_uuid=r["dataset_uuid"], input_root=r["input_root"], by="ai-platform-dataops", note=note, licence=r["licence"], commercial_use=r["commercial_use"], real_synthetic="real", **f)
        for n, m in OLD.items():
            if (have.get(n) or {}).get("central_patient_id"): continue      # recorded already; keep what a person entered
            note = f"[Central에 이미 있음] 이 시스템 이전에 PatientID '{m['form']}' 로 올라감. 중복을 피해 PUBLIC_ 이름으로 다시 올리지 않음 (사용자 결정 2026-12-23)" + (" " + m["note"] if m.get("note") else "")
            print("old", n, m["aliases"], note)
            if write: naming.register(c, n, title=m["title"], source=m["source"], aliases=m["aliases"], catalog_entry_id=m["entry"], input_root="/mnt2/data/Public_dataset/" + m["root"], by="ai-platform-dataops", note=note, licence=m.get("licence"), commercial_use=m["commercial_use"], region=m["region"], modality=m["modality"] + ", RTSTRUCT", real_synthetic="real", central_patient_id=m["form"])
        for e, (held, ev) in COPIES.items():
            print("copy", e, held, ev)
            if write: naming.record_copy(c, e, held, ev, "ai-platform-dataops")
if __name__ == "__main__": main("--write" in sys.argv)
