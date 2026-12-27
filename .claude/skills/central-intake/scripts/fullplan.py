"""Full-folder plans of the labelled public datasets (owner 2026-12-23): CT / MR images that carry a label, and the label.
build(name, runs_dir) -> run, summary.  Reads only; sends nothing."""
import sys, json, re, time
from pathlib import Path
from collections import Counter
sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
import pydicom
from concurrent.futures import ThreadPoolExecutor
from dataops import spec
from dataops.jobs import dataset_uuid_for
from dataops.rules import RULES_VERSION
from dataops.runs import Run
P = Path("/mnt2/data/Public_dataset"); L = "image", "label"
def src(path, role, pat="", split="none", note=""): return {"path": path, "role": role, "split": split, "pattern": pat, "note": note}
def pats(img, lab, path="."): return [src(path, "image", x) for x in img] + [src(path, "label", x) for x in lab]
G = {1: "necrotic_core", 2: "edema", 4: "enhancing_tumor"}; NET = {**G, 1: "non_enhancing_tumor_core"};      # BraTS-TCGA: label 1 = VOLUME_NET of the provider's table (non-enhancing tumour AND necrosis, Bakas 2017)
PT = {1: "NETC", 2: "SNFH", 3: "ET", 4: "RC"}
SP = {**{i: f"vertebra_{i}" for i in range(1, 26)}, 100: "spinal_canal", **{200 + i: f"disc_{i}" for i in range(1, 26)}}
msd = lambda t: {int(k): v.replace(" ", "_") for k, v in json.load(open(P / "Decathlon" / t / "dataset.json"))["labels"].items() if int(k)}
TCGA = ["*_flair.nii.gz", "*_t1.nii.gz", "*_t1Gd.nii.gz", "*_t2.nii.gz"]; KTS = {1: "kidney", 2: "tumor", 3: "cyst"}
WORD = "liver spleen left_kidney right_kidney stomach gallbladder esophagus pancreas duodenum colon intestine adrenal rectum bladder Head_of_femur_L Head_of_femur_R".split()
MSDS = "Medical Segmentation Decathlon"
tr = lambda: [src("imagesTr", "image", split="train"), src("labelsTr", "label", split="train")]
N = {  # name: root, provider, commercial use, sources, case regex, modality, label names, extra
 "MSD-BrainTumour": ("Decathlon/Task01_BrainTumour", MSDS, "Y", tr, r"^(BRATS_\d+)", "MR", lambda: msd("Task01_BrainTumour"), dict(channel_names=["FLAIR", "T1w", "T1gd", "T2w"], label_reference_regex="#T1gd$")),
 "MSD-Prostate": ("Decathlon/Task05_Prostate", MSDS, "Y", tr, r"^(prostate_\d+)", "MR", lambda: msd("Task05_Prostate"), dict(channel_names=["T2", "ADC"], label_reference_regex="#T2$")),
 "BraTS-TCGA-GBM": ("BraTS-TCGA-GBM/BraTS-TCGA-GBM/Pre-operative_TCGA_GBM_NIfTI_and_Segmentations", "TCIA", "Y", lambda: pats(TCGA, ["*_GlistrBoost_ManuallyCorrected.nii.gz"]), r"^(TCGA-\w\w-\w{4})", "MR", lambda: NET, dict(label_reference_regex=r"_t1Gd\.nii")),
 "BraTS-TCGA-LGG": ("BraTS-TCGA-LGG/BraTS-TCGA-LGG/Pre-operative_TCGA_LGG_NIfTI_and_Segmentations", "TCIA", "Y", lambda: pats(TCGA, ["*_GlistrBoost_ManuallyCorrected.nii.gz"]), r"^(TCGA-\w\w-\w{4})", "MR", lambda: NET, dict(label_reference_regex=r"_t1Gd\.nii")),
 "MU-Glioma-Post": ("MU-Golima-Post/MU-Glioma-Post", "TCIA", "Y", lambda: pats(["*_brain_t1c.nii.gz", "*_brain_t1n.nii.gz", "*_brain_t2f.nii.gz", "*_brain_t2w.nii.gz"], ["*_tumorMask.nii.gz"]), r"^(PatientID_\d+)", "MR", lambda: PT, dict(label_pairing="same_folder", label_reference_regex=r"_t1c\.nii")),
 "PericardialEffusion-USB": ("PericardialEffusion_USB(pleural_pericard_effusion)_totalseg_subtask/PericardialEffusion_USB/pericardeffusion", "Zenodo", "Y", tr, r"^periDown_(\d+)", "CT", lambda: {1: "pericardial_effusion"}, {}),
 "Pretreat-MetsToBrain": ("Pretreat-MetsToBrain-Masks/Pretreat-MetsToBrain-Masks", "TCIA", "Y", lambda: pats(["*-t1c.nii.gz", "*-t1n.nii.gz", "*-t2f.nii.gz", "*-t2w.nii.gz"], ["*-seg.nii.gz"]), r"^(BraTS-MET-\d+-\d+)", "MR", lambda: {1: "NETC", 2: "SNFH", 3: "ET"}, dict(label_reference_regex=r"-t1c\.nii")),
 "UCSD-PTGBM": ("UCSD-PTGBM/UCSD-PTGBM", "TCIA", "Y", lambda: pats(["*_T1post.nii.gz", "*_T1pre.nii.gz", "*_T2.nii.gz", "*_FLAIR.nii.gz"], ["*_BraTS_tumor_seg.nii.gz"]), r"^(UCSD-PTGBM-\d+_\d+)", "MR", lambda: PT, dict(label_reference_regex=r"_T1post\.nii")),
 "UPENN-GBM-NIfTI": ("Multi-parametric magnetic resonance imaging (mpMRI) scans for de novo Glioblastoma (GBM)/UPENN-GBM/NIfTI-files", "TCIA", "Y", lambda: [src("images_structural", "image"), src("images_segm", "label")], r"^(UPENN-GBM-\d+_\d+)", "MR", lambda: G, dict(label_reference_regex=r"_T1GD\.nii")),
 "SPIDER": ("SPIDER", "Grand Challenge", "Y", lambda: [src("images/images", "image", "*_t[12]*.mha"), src("masks/masks", "label")], r"^(\d+)_", "MR", lambda: SP, dict(label_pairing="same_name")),
 "IRCADb-01": ("06 Liver segmentation (3D-IRCADb)/3D-IRCADb_2", "IRCAD", "N", lambda: [src(".", "image", "P*_CT_1st_*.nii.gz"), src(".", "label", "P*_RS_1st_*_*.nii.gz")], r"^(P\d+)_", "CT", dict, dict(label_kind="binary_masks", roi_name_regex=r"_RS_1st_\d+_(.+)\.nii")),
 "HNTSMRG24": ("HNTSMRG24/HNTSMRG24_train", "Grand Challenge", "N", lambda: pats(["*_midRT_T2.nii.gz", "*_preRT_T2.nii.gz"], ["*_midRT_mask.nii.gz", "*_preRT_mask.nii.gz"]), r"^(\d+)_", "MR", lambda: {1: "GTVp", 2: "GTVn"}, dict(label_pairing="same_folder")),
 "KiTS23": ("05 Kidney and Kidney Tumor Segmentation (KiTS)/kits23-v0.1.2/kits23/dataset", "Grand Challenge", "N", lambda: pats(["imaging.nii.gz"], ["segmentation.nii.gz"]), r"^(case_\d+)$", "CT", lambda: KTS, dict(label_pairing="same_folder")),
 "WORD": ("07 WORD A large scale dataset, benchmark and clinical applicable study for abdominal organ segmentation from CT image/WORD-V0.1.0", "GitHub (HiLab)", "N", lambda: [src(a + b, r, split=s) for b, s in (("Tr", "train"), ("Val", "validation"), ("Ts", "test")) for a, r in (("images", "image"), ("labels", "label"))], r"^(word_\d+)", "CT", lambda: dict(enumerate(WORD, 1)), {}),
 "HaN-Seg": ("HaN-Seg The head and neck organ-at-risk CT&MR segmentation dataset/HaN-Seg/set_1", "Grand Challenge", "N", lambda: pats(["*_IMG_CT.nrrd"], ["*_OAR_*.nrrd"]), r"^(case_\d+)", "CT", dict, dict(label_kind="binary_masks", roi_name_regex=r"_OAR_(.+)\.seg"))}
TS = dict(label_kind="binary_masks", label_pairing="subject"); tsd = lambda img: lambda: [src(".", "image", img), src(".", "label", "*.nii.gz")]
N["TotalSegmentator-CT"] = ("Totalsegmentator_dataset_v201", "Zenodo", "Y", tsd("ct.nii.gz"), r"^(s\d{4})$", "CT", dict, TS)
N["TotalSegmentator-MR"] = ("TotalsegmentatorMRI_dataset_v200", "Zenodo", "N", tsd("mri.nii.gz"), r"^(s\d{4})$", "MR", dict, TS)
def waw():      # the tumour masks of a patient are all drawn on ONE of the four phases: only that CT; the organ maps are plain TotalSegmentator output, not used
    T = "tumor_masks_wawtace_v1_08_05_2024"; R = P / "WAW-TACE"; ph = {d.name: {f.name.split("_")[1] for f in d.glob("*.nrrd")} for d in (R / T).iterdir() if d.is_dir()}
    return [src(p, "image", f"{p}_{k}_scan.nii.gz") for p, v in sorted(ph.items()) for k in v] + [src(T, "label", "*.nrrd")]
N["WAW-TACE"] = ("WAW-TACE", "Zenodo", "N", waw, r"^(\d+)_", "CT", dict, dict(label_kind="binary_masks", label_pairing="subject", roi_name_regex=r"^\d+_\d_(\d+)"))      # CC BY 4.0, but the page says "for scientific research purposes only"
N["CT-ORG"] = ("CT-ORG/PKG - CT-ORG/CT-ORG/OrganSegmentations", "TCIA", "Y", lambda: pats(["volume-*.nii.gz"], ["labels-*.nii.gz"]), r"^(?:volume|labels)-(\d+)", "CT", lambda: {1: "liver", 2: "bladder", 3: "lungs", 4: "kidneys", 5: "bone", 6: "brain"}, {})
N["Freeman-Sarcopenia"] = ("Freeman_Sarcopenia/FreemanSarcopeniaDataMasksGeneration/SMIT_data", "Zenodo", "Y", lambda: [src("org", "image"), src("mask", "label")], r"^(\d+)", "CT", lambda: {1: "skeletal_muscle"}, {})
for _n, _t, _m in (("MSD-Heart", "Task02_Heart", "MR"), ("MSD-Hippocampus", "Task04_Hippocampus", "MR"), ("MSD-Spleen", "Task09_Spleen", "CT"), ("MSD-Lung", "Task06_Lung", "CT"), ("MSD-Colon", "Task10_Colon", "CT"),
                  ("MSD-Pancreas", "Task07_Pancreas", "CT"), ("MSD-HepaticVessel", "Task08_HepaticVessel", "CT"), ("MSD-Liver", "Task03_Liver", "CT")):
    N[_n] = ("Decathlon/" + _t, MSDS, "Y", tr, r"^([A-Za-z]+_\d+)\.nii", _m, (lambda t: lambda: msd(t))(_t), {})
D = {  # original DICOM: root, commercial use
 "Soft-tissue-Sarcoma": ("Soft-tissue-Sarcoma", "Y"), "PROSTATEx-Seg-HiRes": ("PROSTATEx-Seg-HiRes", "Y"), "Adrenal-ACC-Ki67-Seg": ("Adrenal-ACC-Ki67-Seg", "Y"), "Colorectal-Liver-Metastases": ("Colorectal-Liver-Metastases", "Y"),
 "Prostate-Anatomical-Edge-Cases": ("Prostate-Anatomical-Edge-Cases", "Y"), "Breast-MRI-NACT-Pilot": ("Breast-MRI-NACT-Pilot", "Y"), "QIBA-VolCT-1B": ("QIBA-VolCT-1B", "Y"), "CC-Tumor-Heterogeneity": ("CC-Tumor-Heterogeneity", "Y"),
 "HCC-TACE-Seg": ("HCC-TACE-Seg", "Y"), "Mediastinal-Lymph-Node-SEG": ("Mediastinal-Lymph-Node-SEG", "Y"), "CT-Lymph-Nodes": ("CT Lymph Nodes", "Y"), "Pediatric-CT-SEG": ("Pediatric-CT-SEG", "Y"),
 "NSCLC-Radiomics": ("NSCLC-Radiomics", "N"), "ISPY1": ("ISPY1", "Y"), "NSCLC-Radiogenomics": ("NSCLC Radiogenomics", "Y"), "TCIA-4D-Lung": ("4D-Lung", "Y"),
 # licence read on the provider's page 2026-12-23
 "LCTSC": ("TCIA/LCTSC", "Y"), "CC-Radiomics-Phantom": ("TCIA/CC-Radiomics-Phantom", "Y"), "CC-Radiomics-Phantom-3": ("TCIA/CC-Radiomics-Phantom-3", "Y"), "Pancreatic-CT-CBCT-SEG": ("TCIA/Pancreatic-CT-CBCT-SEG", "Y"),
 "QIN-PROSTATE-Repeatability": ("TCIA/QIN-PROSTATE-Repeatability", "Y"), "Vestibular-Schwannoma-SEG": ("TCIA/Vestibular-Schwannoma-SEG", "Y"), "NSCLC-Interobserver1": ("TCIA/NSCLC-Radiomics-Interobserver1", "N"),
 "CPTAC-CCRCC": ("CPTAC-CCRCC", "Y"), "CPTAC-PDA": ("CPTAC-PDA-Tumor-Annotations", "Y")}      # labels = the TCIA analysis results CPTAC-*-Tumor-Annotations, 2026-12-27
LIC = {"CPTAC-CCRCC": "CC BY 4.0", "CPTAC-PDA": "CC BY 4.0", "LCTSC": "CC BY 3.0", "CC-Radiomics-Phantom": "CC BY 3.0", "CC-Radiomics-Phantom-3": "CC BY 3.0", "Pancreatic-CT-CBCT-SEG": "CC BY 4.0", "QIN-PROSTATE-Repeatability": "CC BY 4.0", "Vestibular-Schwannoma-SEG": "CC BY 4.0",
       "NSCLC-Interobserver1": "CC BY-NC 3.0", "Mediastinal-Lymph-Node-SEG": "CC BY 4.0", "TotalSegmentator-CT": "CC BY 4.0", "TotalSegmentator-MR": "CC BY-NC-SA 2.0", "CT-ORG": "CC BY 3.0", "WAW-TACE": "CC BY 4.0 (research only)", "Freeman-Sarcopenia": "CC BY 4.0"}
TITLE = {"NSCLC-Interobserver1": "NSCLC-Radiomics-Interobserver1", "IRCADb-01": "3D-IRCADb-01", "TCIA-4D-Lung": "4D-Lung"}
# DICOM images whose labels lie apart from them: name: root, commercial use, image folder, case regex, files(root, series) -> [(label files, how, {value: ROI})]
_num = lambda s: s["subject_key"].split("_")[-1]
def _isbi(root, s):
    f = next(iter(x for d in ("Training", "Leaderboard", "Test") for x in sorted((root / d).glob(s["subject_key"] + "*.nrrd"))), None)
    return [([str(f.relative_to(root))], {"mode": "grid"}, {1: "peripheral_zone", 2: "central_gland"})] if f else []
def _svnvb(d): 
    def files(root, s):
        m = {k: root / d / f"{s['subject_key']}_{k}.mha" for k in ("SV", "NVB")}; m = {k: f for k, f in m.items() if f.exists()}
        return [([str(f.relative_to(root)) for f in m.values()], {"mode": "grid", "masks": True}, dict(enumerate(({"SV": "seminal_vesicles", "NVB": "neurovascular_bundles"}[k] for k in m), 1)))] if m else []
    return files
def _chaos_ct(root, s): return [(sorted(str(p.relative_to(root)) for p in (root / s["subject_key"] / "Ground").glob("*.png")), {"mode": "slices", "match": "number"}, {1: "liver", 255: "liver"})]
def _chaos_mr(root, s):
    k = s["sources"][0].split("/")[1]; return [(sorted(str(p.relative_to(root)) for p in (root / s["subject_key"] / k / "Ground").glob("*.png")), {"mode": "slices", "match": "stem", "subset": True}, {63: "liver", 126: "kidney_right", 189: "kidney_left", 252: "spleen"})]
CH = "03 Combined Healthy Abdominal Organ Segmentation (CHAOS)/CHAOS_Train_Sets/Train_Sets/"
A = {
 "Pancreas-CT": ("02 Pancreas-CT TCIA", "Y", "Pancreas-CT", "(.+)", lambda root, s: [([f"TCIA_pancreas_labels-02-05-2017/label{_num(s)}.nii.gz"], {"mode": "index", "flip": ""}, {1: "pancreas"})] if (root / f"TCIA_pancreas_labels-02-05-2017/label{_num(s)}.nii.gz").exists() else []),
 "ISBI-MR-Prostate-2013": ("ISBI-MR-Prostate-2013", "Y", ".", "(.+)", _isbi),
 "Prostate-3T": ("Prostate-3T", "Y", "manifest-La6DeDkm568029047075601590", "(.+)", _svnvb("Prostate3T_Training_Segmentations")),
 "PROSTATE-DIAGNOSIS": ("PROSTATE-DIAGNOSIS", "Y", "MR_images", "(.+)", _svnvb("ProstateDx_Training_Segmentations")),
 "CHAOS-CT": (CH + "CT", "N", ".", r"^(\d+)$", _chaos_ct), "CHAOS-MR": (CH + "MR", "N", ".", r"^(\d+)$", _chaos_mr)}
LIC.update({"Pancreas-CT": "CC BY 3.0", "ISBI-MR-Prostate-2013": "CC BY 3.0", "Prostate-3T": "CC BY 3.0", "PROSTATE-DIAGNOSIS": "CC BY 3.0", "CHAOS-CT": "CC BY-NC-SA 4.0", "CHAOS-MR": "CC BY-NC-SA 4.0"})
# CTPelvic1K: masks exist only in the provider's tar.gz; runtime/sources/CTPelvic1K holds them unpacked + links to the CTs on the NAS. Values read off
# the images (2 = patient left: opposite the ascending colon in 3 cases) and equal to the order in the paper.
N["CTPelvic1K"] = ("/drive/project/ai-platform-dataops/runtime/sources/CTPelvic1K", "Zenodo", "N", lambda: [src("images", "image"), src("masks", "label")], r"(CLINIC_(?:metal_)?\d{4})", "CT",
                   lambda: {1: "sacrum", 2: "hip_left", 3: "hip_right", 4: "lumbar_spine"}, {})
LIC["CTPelvic1K"] = "CC BY-NC-SA 4.0"
def attach(name, plan, inv, root):
    """Label files of the provider onto the DICOM series they were drawn on: only a series of the same size and place takes them."""
    from dataops import labels_on_dicom as lod; from dataops.inventory import read_dicom_header; from dataops.rtstruct import RtstructError
    if name not in A: return
    by = {}
    for s in [s for s in plan["series"] if s["kind"] == "dicom" and s["modality"] in ("CT", "MR")]:
        for files, how, names in A[name][4](root, s): by.setdefault((tuple(files), json.dumps(how, sort_keys=True)), (names, []))[1].append(s)
    for (files, how), (names, ims) in by.items():
        ok = []; how = json.loads(how); why = ""
        for s in ims:
            with ThreadPoolExecutor(6) as ex: h = list(ex.map(lambda r: read_dicom_header(root / r), s["sources"]))
            try: lod.place([root / f for f in files], lod.image_heads(h, s["sources"]), how); ok.append(s)
            except (RtstructError, KeyError, AttributeError, TypeError) as e: why = str(e)
        if len(ok) == 1: lod.add_series(plan, inv, root, ok[0], list(files), how, names)
        else: plan["analysis"]["findings"].append(f"라벨을 붙이지 못함 {files[0]}: 맞는 시리즈 {len(ok)}개 (후보 {len(ims)}개) {why}"); print("NOT ATTACHED", files[0], len(ok), "of", len(ims), why, flush=True)
def proposal(name):
    if name in N:
        r, prov, cu, s, rx, mod, names, kw = N[name]; root = P / r
        rules = [("IMG_MR", "MR"), (".", "CT")] if mod == "HN" else [(".", mod)]
        p = {"sources": s(), "subject_pattern": {"regex": rx}, "modality_rules": [{"regex": a, "modality": b, "basis": "dataset documentation"} for a, b in rules], "label_pairing": "subject", "label_kind": "label_map",
             "label_names": [{"value": k, "name": v} for k, v in names().items()], **kw}
    elif name in A:
        r, cu, img, rx, _ = A[name]; root, prov = P / r, "Zenodo" if name.startswith("CHAOS") else "TCIA"
        p = {"sources": [src(img, "image", "*.dcm")], "subject_pattern": {"regex": rx}, "modality_rules": [], "label_pairing": "subject", "label_kind": "label_map", "label_names": []}
    else:
        r, cu = D[name]; root, prov = P / r, "TCIA"
        p = {"sources": [src(".", "image")], "subject_pattern": {"regex": "(.+)"}, "modality_rules": [], "label_pairing": "subject", "label_kind": "label_map", "label_names": []}
    p.update(summary_ko=f"{name}: 라벨이 있는 CT / MR 시리즈와 그 라벨 전체", rules_version=RULES_VERSION, pilot_subjects=[], findings=[], excluded=[],
             dataset={"name": name, "dataset_name": name, "title": f"Medical Segmentation Decathlon {N[name][0].split(chr(47))[1]}" if name.startswith("MSD-") else TITLE.get(name, name), "source": prov, **({"license": "CC-BY-SA 4.0"} if name.startswith("MSD-") else {"license": LIC[name]} if name in LIC else {}), "commercial_use": cu})
    return root.resolve(), p
HELD = "같은 검사(Study UID)가 이미 Central에 있음"
def refs(path):
    d = pydicom.dcmread(path, stop_before_pixels=True); out = {str(x.SeriesInstanceUID) for x in d.get("ReferencedSeriesSequence", [])}
    for f in d.get("ReferencedFrameOfReferenceSequence", []):
        for y in f.get("RTReferencedStudySequence", []): out |= {str(x.SeriesInstanceUID) for x in y.get("RTReferencedSeriesSequence", [])}
    return out
def drawn(path):
    """False when a provider RTSTRUCT holds no real contour: a seed point file, "No Findings", or only specks (all closed contours together under 1 mm2).
    CPTAC: some seed point files hold a closed speck beside the points, C3N-01907 has a lesion file with one speck (seen 2026-12-27)."""
    import numpy as np
    d = pydicom.dcmread(path, stop_before_pixels=True); names = [str(x.ROIName) for x in d.get("StructureSetROISequence", [])]; area = 0.0
    if names and all("SEED POINT" in n.upper() for n in names): return False
    for r in d.get("ROIContourSequence", []):
        for c in r.get("ContourSequence", []):
            if str(c.ContourGeometricType) == "POINT": continue
            p = np.array(c.ContourData, float).reshape(-1, 3); q = p - p.mean(0); area += np.linalg.norm(np.cross(q, np.roll(q, -1, 0)).sum(0)) / 2
            if area >= 1: return True
    return False
def has_voxels(path):
    """False when a label file holds nothing but zeros (a case where the structure is absent)."""
    import numpy as np
    from dataops import nfs
    path = nfs.readable(Path(path))
    if str(path).endswith(".dcm"): return bool(pydicom.dcmread(path).pixel_array.any())                # DICOM SEG
    if not str(path).endswith((".nii", ".nii.gz")): return True                                      # MHA, NRRD: the freeze refuses an empty one
    import nibabel as nib
    return bool(np.any(np.asanyarray(nib.load(path).dataobj)))
def any_voxels(paths): return any(has_voxels(p) for p in paths)      # binary masks of one image: stops at the first that is not empty
def empty_labels(plan, root):
    """series_key of every label map without a voxel. The freeze refuses them, and after the approval a plan cannot change."""
    from concurrent.futures import ProcessPoolExecutor
    L = [s for s in plan["series"] if s["kind"] == "rtstruct"]
    if not L: return set()
    with ProcessPoolExecutor(4) as ex: return {s["series_key"] for s, ok in zip(L, ex.map(any_voxels, [[str(root / x) for x in s["sources"]] for s in L], chunksize=4)) if not ok}
SEG_COPIES = {"NSCLC-Interobserver1": "같은 윤곽이 제공처 RTSTRUCT에 이름과 함께 있음 (21명 모두 대조, Dice 1.0, 2026-12-27)"}      # DICOM SEGs that repeat the RTSTRUCT
def labelled_only(plan, root):
    """Exclude every series that is not CT / MR with a label, or the label of one. Returns the reasons."""
    why = Counter(); S = plan["series"]; byuid = {s["source_ids"]["series_uid"] if s.get("source_ids") else s["series_key"]: s for s in S}; keep = set()
    lab = [s for s in S if s["kind"] == "dicom" and s["modality"] in ("RTSTRUCT", "SEG")]
    with ThreadPoolExecutor(12) as ex: R = list(ex.map(lambda s: refs(root / s["sources"][0]), lab)); DR = list(ex.map(lambda s: s["modality"] != "RTSTRUCT" or drawn(root / s["sources"][0]), lab))
    gate = lambda s: next(iter(re.findall(r"([\d.]+)\s*%", s.get("description") or "")), None); other = set(); nodraw = set()      # 4D CT: the breathing phase in the description
    for s, r, dr in zip(lab, R, DR):
        if not dr: nodraw.add(s["series_key"]); continue
        im = [byuid[u] for u in r if u in byuid and byuid[u]["modality"] in ("CT", "MR")]
        if s["modality"] == "RTSTRUCT" and any(gate(s) and gate(x) and gate(s) != gate(x) for x in im): other.add(s["series_key"]); continue
        if im and len(im) == len(r): keep |= {s["series_key"], *(x["series_key"] for x in im)}
    empty = empty_labels(plan, root)
    for s in S:
        if s["kind"] == "rtstruct" and s["series_key"] not in empty: keep |= {s["series_key"], s["reference"]}
    # co-registered channels of one NIfTI case (same folder / 4D file) stay with the labelled one
    folder = lambda s: s["sources"][0].rsplit("/", 1)[0] if s["kind"] == "nifti" and plan["analysis"]["label_reference_regex"] else None
    kf = {(s["subject_key"], folder(s)) for s in S if s["series_key"] in keep and folder(s)}
    copy = SEG_COPIES.get(plan["dataset"].get("dataset_name") or plan["dataset"]["name"])
    for s in S:
        if copy and s in lab and s["modality"] == "SEG": s["excluded"], s["needs_review"], s["exclude_reason"] = True, False, copy; why[copy] += 1; continue
        if s["series_key"] in keep or (folder(s) and (s["subject_key"], folder(s)) in kf): continue
        if s["series_key"] in empty: w = "라벨이 비어 있음 (표시된 구조물이 없는 증례)"
        elif s["modality"] in ("CT", "MR") and s["kind"] in ("dicom", "nifti"): w = "라벨이 없는 영상 시리즈"
        elif s["modality"] == "PT": w = "PET은 이번 범위가 아님"
        elif s["series_key"] in other: w = "제공처 라벨이 다른 호흡 위상의 CT를 가리킴 (라벨 설명의 위상과 CT의 위상이 다름)"
        elif s["series_key"] in nodraw: w = "실제 윤곽이 없는 RTSTRUCT (시작점 표시, No Findings, 1 mm² 미만의 점)"
        elif s in lab: w = "라벨이 가리키는 CT / MR 시리즈가 폴더에 없음 (또는 PET)"
        else: w = f"CT / MR / 라벨이 아님 ({s['modality']})"
        s["excluded"], s["needs_review"] = True, False; s["exclude_reason"] = w; why[w] += 1
    return why
BAD = {"Adrenal-ACC-Ki67-Seg": {"Adrenal_Ki67_Seg_014": "제공처 라벨이 한 단면 밀려 있음 (CT에 0.5 mm 간격의 겹친 단면이 있는데 라벨은 5 mm 간격으로 저장됨, 눈으로 확인 2026-12-24)"},
 "HCC-TACE-Seg": {"HCC_089": "제공처 라벨이 다른 CT를 가리킴 (라벨은 간 위치, 가리키는 시리즈는 골반, 눈으로 확인 2026-12-24)"}}
BAD["MSD-BrainTumour"] = json.loads((Path(__file__).parent / "msd_braintumour_copies.json").read_text())      # 340 of 484: the same images as BraTS-TCGA / UPENN-GBM or repeated inside MSD
BAD["NSCLC-Radiogenomics"] = json.loads((Path(__file__).parent / "nsclc_radiogenomics_copies.json").read_text())      # 63 of 144: the same CT as MSD-Lung, in Central with its label
BAD["TotalSegmentator-MR"] = {k: "라벨 일부(대장, 장골 혈관 등)의 격자가 영상과 달라 장기가 빠진 라벨이 됨 (2026-12-27)" for k in ("s0164", "s0259", "s0298")}
BAD["WAW-TACE"] = {k: "종양 마스크 일부의 격자가 CT와 달라 종양이 빠진 라벨이 됨 (2026-12-27)" for k in ("27", "44", "53", "88")}
CTORG_NEW = {"20", "131", "132", "133", "135", "136", "137", "138", "139"}      # the 9 CTs of PET-CT exams; the other 131 have the grid of an MSD-Liver (LiTS) volume, 12 compared: the same pixels but for the padding outside the scan
BAD["CT-ORG"] = {str(i): "MSD-Liver(LiTS)와 같은 CT: 이미 Central에 있음 (2026-12-27)" for i in range(140) if str(i) not in CTORG_NEW}
def rename_rois(name, plan):
    """ROI names of converted SEGs: a wrong or repeated provider name is replaced; the provider's own words stay in the series description."""
    if name == "WAW-TACE":                               # mask number of the provider (from 0) -> HCC_<number>
        for s in plan["series"]:
            c = s.get("conversion") or {}
            if c.get("masks"): c["label_names"] = {k: "HCC_" + v for k, v in c["label_names"].items()}
    for s in plan["series"]:
        c = s.get("conversion") or {}; old = c.get("label_names") or {}
        if not c.get("seg") or name not in ("NSCLC-Radiogenomics", "ISPY1"): continue
        folder = s["sources"][0].split("/")[-2].split("-", 1)[1].rsplit("-", 1)[0]              # the SEG's series description
        if name == "NSCLC-Radiogenomics": new = {v: "Tumor" for v in old.values()}; s["description"] = f"Tumor (SEG label: {', '.join(old.values())})"[:64]
        else: new = {v: v + " VOI" for v in old.values()} if folder.startswith("VOI") else {}; s["description"] = folder[:64]
        if new: c["rename"] = new; c["label_names"] = {k: new[v] for k, v in old.items()}
def build(name, runs_dir, pilots=(), held=None):
    root, p = proposal(name); p["pilot_subjects"] = list(pilots); uid = dataset_uuid_for(str(root)); run = Run.create(Path(runs_dir), uid, str(root))
    plan, inv = spec.build_spec_plan(root, p, run.id, uid, {"model": "none (hand-written proposal)"}, log=lambda m: None)
    attach(name, plan, inv, root); why = labelled_only(plan, root)
    for s in plan["series"]:                             # cases whose provider data is wrong, seen by the agent
        w = BAD.get(name, {}).get(s["subject_key"])
        if w and not s.get("excluded"): s["excluded"], s["needs_review"], s["exclude_reason"] = True, False, w; why[w] += 1
    if held:                                             # cases whose study Central already has (another PatientID): never twice
        gone = held(plan)
        for s in plan["series"]:
            if s["subject_key"] in gone and not s.get("excluded"): s["excluded"], s["exclude_reason"] = True, HELD; why[HELD] += 1
        plan["analysis"]["findings"] += [f"이미 Central에 있어 제외한 증례 {len(gone)}건: " + ", ".join(f"{k} (Central: {v})" for k, v in sorted(gone.items()))[:500]] if gone else []
    plan["analysis"]["findings"] += [f"제외: {w} {k}개 시리즈 (사용자 지시 2026-12-23: 라벨이 있는 CT/MR만)" for w, k in why.items()]
    rename_rois(name, plan); plan, err = spec.validate_plan(plan, inv)
    act = [s for s in plan["series"] if not s.get("excluded")]; subj = {s["subject_key"] for s in act}; labd = {s["subject_key"] for s in act if s["modality"] in ("RTSTRUCT", "SEG")}
    pil = [x for x in plan["pilot"]["subjects"] if x in labd]; pil += [x for x in sorted(labd) if x not in pil][: max(0, 2 - len(pil))]; plan["pilot"]["subjects"] = pil[:3]
    gone = {s["series_key"] for s in plan["series"] if s.get("excluded")}
    err += [u["message"] for u in plan["unresolved"] if u.get("blocking") and not (u.get("series_keys") and set(u["series_keys"]) <= gone)]
    run.save("inventory.json", inv); run.save("proposal.json", p); run.store_plan(plan, err, "전체 계획 (직접 작성: 라벨 있는 CT/MR)")
    info = {"name": name, "run": run.id, "errors": err[:4], "n_err": len(err), "subjects": len(subj), "no_label": len(subj - labd), "series": dict(Counter(s["kind"] + "/" + str(s["modality"]) for s in act)),
            "instances": sum(s["instance_count"] or 0 for s in act), "excluded": dict(why), "skipped": dict(Counter(re.sub(r"\S*/\S*", "…", s["reason"])[:70] for s in plan["skipped"]).most_common(5)),
            "seg_kept": sum(s["modality"] == "SEG" for s in act), "pilot": plan["pilot"]["subjects"], "ex": next((s["patient_id"] for s in act), None), "gb": round(sum(f.get("size") or 0 for f in inv["files"]) / 1e9, 1)}
    return run, plan, info
if __name__ == "__main__":
    for n in sys.argv[1:]:
        t = time.time()
        try: i = build(n, Path(__file__).resolve().parents[4] / "runtime" / "central" / "plans")[2]
        except Exception as e: i = {"name": n, "error": f"{type(e).__name__}: {e}"[:300]}
        i["s"] = round(time.time() - t); print(json.dumps(i, ensure_ascii=False), flush=True)
