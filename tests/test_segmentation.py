"""DICOM SEG -> RTSTRUCT on the original DICOM series, and the subject key read from a folder name."""
import numpy as np
import pydicom
import pytest
from pydicom.dataset import Dataset, FileMetaDataset
from pydicom.sequence import Sequence
from pydicom.uid import ExplicitVRLittleEndian, generate_uid

from dataops import segmentation
from dataops.prepare import prepare
from dataops.rtstruct import RtstructError
from dataops.runs import Run
from dataops.spec import build_spec_plan
from dataops.synthetic import write_ct_series, write_nifti

UUID = "11111111-2222-4333-8444-555555555555"


def _ds(**kw):
    d = Dataset()
    for k, v in kw.items():
        setattr(d, k, v)
    return d


def write_seg(path, ct_files, segments, *, z=None, ref=True, fractional=None, size=32):
    """segments: [(label, description, {frame z: mask}[, ...])]"""
    ct = pydicom.dcmread(ct_files[0])
    ds = _ds(SOPClassUID=segmentation.SEG_SOP_CLASS, SOPInstanceUID=generate_uid(), PatientID=ct.PatientID,
             PatientName=str(ct.PatientName), StudyInstanceUID=ct.StudyInstanceUID, SeriesInstanceUID=generate_uid(),
             FrameOfReferenceUID=ct.FrameOfReferenceUID, Modality="SEG", SeriesNumber=9, SeriesDescription="seg",
             Rows=size, Columns=size, SamplesPerPixel=1, PhotometricInterpretation="MONOCHROME2", PixelRepresentation=0,
             SegmentationType="FRACTIONAL" if fractional else "BINARY", InstanceNumber=1)
    ds.file_meta = FileMetaDataset()
    ds.file_meta.MediaStorageSOPClassUID, ds.file_meta.MediaStorageSOPInstanceUID = ds.SOPClassUID, ds.SOPInstanceUID
    ds.file_meta.TransferSyntaxUID = ExplicitVRLittleEndian
    ds.SharedFunctionalGroupsSequence = Sequence([_ds(
        PlaneOrientationSequence=Sequence([_ds(ImageOrientationPatient=[1, 0, 0, 0, 1, 0])]),
        PixelMeasuresSequence=Sequence([_ds(PixelSpacing=[0.8, 0.8], SliceThickness=2.5)]))])
    ds.SegmentSequence, frames, px = Sequence(), [], []
    for n, (label, desc, masks) in enumerate(segments, start=1):
        ds.SegmentSequence.append(_ds(SegmentNumber=n, SegmentLabel=label, SegmentDescription=desc))
        for zz, m in masks.items():
            frames.append(_ds(SegmentIdentificationSequence=Sequence([_ds(ReferencedSegmentNumber=n)]),
                              PlanePositionSequence=Sequence([_ds(ImagePositionPatient=[0.0, 0.0, float(zz)])])))
            px.append(m)
    ds.PerFrameFunctionalGroupsSequence, ds.NumberOfFrames = Sequence(frames), len(frames)
    a = np.stack(px)
    if fractional:
        ds.BitsAllocated, ds.BitsStored, ds.HighBit, ds.MaximumFractionalValue = 8, 8, 7, 255
        ds.PixelData = a.astype(np.uint8).tobytes()
    else:
        ds.BitsAllocated, ds.BitsStored, ds.HighBit = 1, 1, 0
        ds.PixelData = np.packbits((a != 0).astype(np.uint8).reshape(-1), bitorder="little").tobytes()
    if len(ds.PixelData) % 2:
        ds.PixelData += b"\0"
    if ref:
        ds.ReferencedSeriesSequence = Sequence([_ds(SeriesInstanceUID=ct.SeriesInstanceUID)])
    path.parent.mkdir(parents=True, exist_ok=True)
    ds.save_as(path, enforce_file_format=True)
    return ds


def box(r0, r1, c0, c1, v=1, size=32):
    m = np.zeros((size, size), np.uint8)
    m[r0:r1, c0:c1] = v
    return m


def plan_of(root, run, **kw):
    p = {"rules_version": "x", "dataset": {"name": "Syn", "dataset_name": "Syn-SEG", "source": "test"},
         "sources": [{"path": ".", "role": "image", "split": "none"}], "subject_pattern": {"regex": "(.+)"},
         "modality_rules": [], "label_pairing": "subject", **kw}
    return build_spec_plan(root, p, run.id, UUID, log=lambda m: None)


@pytest.fixture
def run(tmp_path):
    return Run.create(tmp_path / "runs", UUID, str(tmp_path / "in"))


def store(run, plan, inv):
    from dataops.plan import validate_plan
    plan, errors = validate_plan(plan, inv)
    assert errors == []
    run.save("inventory.json", inv)
    run.store_plan(plan, errors, "t")


@pytest.mark.parametrize("ref", [True, False])
def test_seg_becomes_rtstruct_on_its_image(tmp_path, run, ref):
    root = tmp_path / "in"
    ct = write_ct_series(root / "p1/ct", "P1")
    write_seg(root / "p1/seg/s.dcm", ct, [("Lung", "Lung-Left", {z: box(4, 12, 6, 20) for z in (2.5, 5.0)}),
                                          ("Lung", "Lung-Right", {5.0: box(20, 28, 6, 20)})], ref=ref)
    plan, inv = plan_of(root, run)
    assert [s["modality"] for s in plan["series"]].count("SEG") == 0
    store(run, plan, inv)
    m = prepare(run, "pilot")
    row = next(i for i in m["instances"] if i["source"]["kind"] == "rtstruct")
    ds, src = pydicom.dcmread(run.dir / row["path"]), pydicom.dcmread(ct[0])
    assert [r.ROIName for r in ds.StructureSetROISequence] == ["Lung-Left", "Lung-Right"]
    assert ds.PatientID == "PUBLIC_Syn-SEG_P1" and ds.StudyInstanceUID == src.StudyInstanceUID
    assert ds.StudyDate == src.StudyDate
    assert ds.ReferencedFrameOfReferenceSequence[0].FrameOfReferenceUID == src.FrameOfReferenceUID
    by_sop = {pydicom.dcmread(f).SOPInstanceUID: pydicom.dcmread(f).ImagePositionPatient[2] for f in ct}
    left = ds.ROIContourSequence[0].ContourSequence
    assert len(left) == 2
    for c in left:                                # rows 4..11 / columns 6..19, pixel edges at +-0.5, 0.8 mm pixels
        xyz = np.asarray(c.ContourData, float).reshape(-1, 3)
        assert np.allclose(xyz[:, 2], by_sop[c.ContourImageSequence[0].ReferencedSOPInstanceUID])
        assert np.allclose([xyz[:, 0].min(), xyz[:, 0].max()], [5.5 * 0.8, 19.5 * 0.8], atol=1e-3)
        assert np.allclose([xyz[:, 1].min(), xyz[:, 1].max()], [3.5 * 0.8, 11.5 * 0.8], atol=1e-3)
    rep = next(s["conversion_report"] for s in m["series"] if s["kind"] == "rtstruct")
    assert rep["frames_between_slices"] == 0 and rep["min_dice_roundtrip"] > 0.95


def test_wrong_provider_name_is_replaced_and_kept_in_the_description(tmp_path, run):
    root = tmp_path / "in"
    ct = write_ct_series(root / "ct", "P1")
    write_seg(root / "seg/s.dcm", ct, [("Heart", "", {2.5: box(4, 12, 6, 20)})])
    plan, inv = plan_of(root, run)
    s = next(s for s in plan["series"] if s["kind"] == "rtstruct")
    s["conversion"]["rename"], s["description"] = {"Heart": "Tumor"}, "Tumor (SEG label: Heart)"
    store(run, plan, inv)
    row = next(i for i in prepare(run, "pilot")["instances"] if i["source"]["kind"] == "rtstruct")
    ds = pydicom.dcmread(run.dir / row["path"])
    assert [r.ROIName for r in ds.StructureSetROISequence] == ["Tumor"]
    assert ds.SeriesDescription == "Tumor (SEG label: Heart)"


def test_a_contour_over_64_kb_stays_a_readable_ds(tmp_path):
    import warnings
    from dataops.dicom_tags import apply
    from dataops.rtstruct import write_rtstruct
    a = np.linspace(0, 2 * np.pi, 5000, endpoint=False)
    for n, ts in ((len(a), "1.2.840.10008.1.2"), (50, "1.2.840.10008.1.2.1")):
        xyz = np.c_[100 * np.cos(a[:n]), 100 * np.sin(a[:n]), np.full(n, -100.0)]
        image = {"patient_id": "P", "patient_name": "P", "study_uid": "1.2.3", "study_description": "", "series_uid": "1.2.3.4",
                 "sop_class_uid": "1.2.840.10008.5.1.4.1.1.4", "frame_of_reference_uid": "1.2.3.5", "sop_uids": ["1.2.3.6"]}
        report = [{"dice_roundtrip": 1.0, "named": True, "value": 1, "contours": 1}]
        out = tmp_path / f"{n}.dcm"
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            write_rtstruct([(1, "Breast", 1, [(0, xyz)])], report, [], image, "1.2.3.7", "1.2.3.8", 1, "d", out)
            apply(out, {"ClinicalTrialProtocolID": "X"})
        ds = pydicom.dcmread(out)
        c = ds.ROIContourSequence[0].ContourSequence[0]
        assert ds.file_meta.TransferSyntaxUID == ts and c["ContourData"].VR == "DS"
        assert np.allclose(np.array(c.ContourData, float).reshape(-1, 3), xyz, atol=6e-4)


def test_frames_between_slices_are_counted_not_merged(tmp_path, run):
    root = tmp_path / "in"
    ct = write_ct_series(root / "ct", "P1")
    fine = {round(z * 0.5, 2): box(4, 12, 6, 20) for z in range(0, 21)}          # 0 .. 10 mm every 0.5, slices every 2.5
    write_seg(root / "seg/s.dcm", ct, [("Prostate", "", fine)])
    plan, inv = plan_of(root, run)
    store(run, plan, inv)
    rep = next(s["conversion_report"] for s in prepare(run, "pilot")["series"] if s["kind"] == "rtstruct")
    assert rep["rois"][0]["contours"] == 5 and rep["frames_between_slices"] == 16 and rep["max_offset_mm"] == 0


def test_coded_mask_and_seg_beside_rtstruct_stay_seg(tmp_path, run):
    root = tmp_path / "in"
    ct = write_ct_series(root / "ct", "P1")
    coded = box(4, 12, 6, 20, 17)
    coded[0, :5] = 33
    write_seg(root / "seg/s.dcm", ct, [("VOLSER Analysis Mask", "", {2.5: coded})], fractional=True, ref=False)
    plan, _ = plan_of(root, run)
    assert sorted(s["modality"] for s in plan["series"]) == ["CT", "SEG"]
    assert any("0/1 마스크가 아닌 SEG" in f for f in plan["analysis"]["findings"])


def test_two_valued_fractional_seg_is_converted(tmp_path, run):
    root = tmp_path / "in"
    ct = write_ct_series(root / "ct", "P1")
    write_seg(root / "seg/s.dcm", ct, [("Breast", "", {2.5: box(4, 12, 6, 20, 255)})], fractional=True, ref=False)
    plan, _ = plan_of(root, run)
    assert sorted(s["modality"] for s in plan["series"]) == ["CT", "RTSTRUCT"]


def test_other_orientation_is_refused():
    f = [{"segment": 1, "ipp": [0, 0, 0], "iop": [0, 1, 0, 0, 0, 1], "ps": [1, 1]}]
    h = [{"ipp": [0, 0, float(k)], "iop": [1, 0, 0, 0, 1, 0], "number": k} for k in range(3)]
    with pytest.raises(RtstructError, match="방향"):
        segmentation.match(f, h)


def test_subject_key_from_the_folder_name(tmp_path, run):
    root = tmp_path / "in"
    for case in ("case_00000", "case_00001"):
        write_nifti(root / case / "imaging.nii.gz", "ct")
        write_nifti(root / case / "segmentation.nii.gz", "mask")
    plan, _ = plan_of(root, run, sources=[{"path": ".", "role": "image", "split": "none", "pattern": "imaging.nii.gz"},
                                          {"path": ".", "role": "label", "split": "none", "pattern": "segmentation.nii.gz"}],
                      subject_pattern={"regex": r"(case_\d+)"}, modality_rules=[{"regex": ".", "modality": "CT"}])
    assert [s["patient_id"] for s in plan["subjects"]] == ["PUBLIC_Syn-SEG_case_00000", "PUBLIC_Syn-SEG_case_00001"]
    assert sum(s["kind"] == "rtstruct" for s in plan["series"]) == 2


def _nii(path, data, mm, order=(0, 1, 2)):
    """An LPS-identity volume of spacing mm (x, y, z) stored with its axes in `order`."""
    import nibabel as nib
    aff = np.zeros((4, 4))
    for col, ax in enumerate(order):
        aff[ax, col] = mm[ax] * (1 if ax == 2 else -1)
    aff[3, 3] = 1
    path.parent.mkdir(parents=True, exist_ok=True)
    img = nib.Nifti1Image(np.transpose(data, order), aff)
    img.header.set_xyzt_units("mm")
    nib.save(img, path)


@pytest.mark.parametrize("mm,order,axis", [((0.9, 0.9, 0.5), (2, 1, 0), 2), ((4.4, 0.6, 0.4), (0, 1, 2), 0),
                                           ((1.0, 1.0, 1.0), (2, 1, 0), 0), ((0.8, 0.8, 3.0), (0, 1, 2), 2)])
def test_slices_follow_the_acquisition(tmp_path, mm, order, axis):
    """Slice-first axial CT (KiTS), sagittal MR stored x-first (SPIDER); an isotropic volume stays as stored."""
    from dataops.spec import header_geometry
    from dataops.legacy import n2d
    data = np.random.default_rng(0).integers(0, 500, (10, 12, 14)).astype(np.int16)
    _nii(tmp_path / "a.nii.gz", data, mm, order)
    g = header_geometry(tmp_path / "a.nii.gz", "standard")
    k = np.asarray(g["affine"])[:3, 2]
    assert int(np.argmax(np.abs(k))) == axis and g["shape"][2] == data.shape[axis]
    vol, _ = n2d.load_volume(tmp_path / "a.nii.gz")
    out, aff, _ = n2d.canonicalize(vol.data, vol.affine_lps)
    assert np.allclose(aff, g["affine"], atol=1e-5)
    for ijk in [(0, 0, 0), (3, 5, 7), tuple(n - 1 for n in out.shape)]:          # every voxel stays where it was
        x, y, z = (aff @ [*ijk, 1])[:3] / np.asarray(mm)
        assert out[ijk] == data[round(x), round(y), round(z)]


def test_mha_and_nrrd_convert_like_nifti(tmp_path, run):
    import SimpleITK as sitk
    root = tmp_path / "in"
    root.mkdir()
    img = sitk.GetImageFromArray(np.random.default_rng(1).integers(-1000, 900, (6, 20, 24)).astype(np.int16))
    lab = np.zeros((6, 20, 24), np.uint8)
    lab[2:4, 5:12, 6:16] = 1
    lab = sitk.GetImageFromArray(lab)
    for i in (img, lab):
        i.SetSpacing((1.0, 1.0, 3.0))
        i.SetOrigin((-5.0, 7.0, 11.0))
    sitk.WriteImage(img, str(root / "c1_CT.mha"))
    sitk.WriteImage(lab, str(root / "c1_Heart.seg.nrrd"))
    plan, inv = plan_of(root, run, sources=[{"path": ".", "role": "image", "split": "none", "pattern": "*.mha"},
                                            {"path": ".", "role": "label", "split": "none", "pattern": "*.seg.nrrd"}],
                        subject_pattern={"regex": r"(c\d)_"}, modality_rules=[{"regex": ".", "modality": "CT"}],
                        label_kind="binary_masks", roi_name_regex=r"c\d_(.+)\.seg")
    store(run, plan, inv)
    m = prepare(run, "pilot")
    first = next(pydicom.dcmread(run.dir / i["path"]) for i in m["instances"] if i["instance_number"] == 1)
    assert [float(v) for v in first.ImagePositionPatient] == [-5.0, 7.0, 11.0] and first.Modality == "CT"
    hu = first.pixel_array * float(first.RescaleSlope) + float(first.RescaleIntercept)
    assert np.array_equal(hu, sitk.GetArrayFromImage(img)[0])
    rep = next(s["conversion_report"] for s in m["series"] if s["kind"] == "rtstruct")
    assert rep["rois"][0]["name"] == "Heart" and rep["rois"][0]["contours"] == 2


def test_four_d_file_gives_one_series_per_channel(tmp_path, run):
    import nibabel as nib
    root = tmp_path / "in"
    data = np.random.default_rng(2).integers(0, 900, (16, 18, 5, 2)).astype(np.int16)
    (root / "im").mkdir(parents=True)
    (root / "lb").mkdir()
    nib.save(nib.Nifti1Image(data, np.diag([1, 1, 3, 1])), root / "im/p_01.nii.gz")
    lab = np.zeros((16, 18, 5), np.uint8)
    lab[4:9, 4:9, 2] = 1
    nib.save(nib.Nifti1Image(lab, np.diag([1, 1, 3, 1])), root / "lb/p_01.nii.gz")
    kw = dict(sources=[{"path": "im", "role": "image", "split": "none"}, {"path": "lb", "role": "label", "split": "none"}],
              subject_pattern={"regex": r"(p_\d+)"}, modality_rules=[{"regex": ".", "modality": "MR"}])
    plan, _ = plan_of(root, run, **kw)
    assert any("4D" in s["reason"] for s in plan["skipped"])                  # not named: refused as before
    plan, inv = plan_of(root, run, channel_names=["T2", "ADC"], label_reference_regex="#T2$", **kw)
    store(run, plan, inv)
    m = prepare(run, "pilot")
    ims = [s for s in plan["series"] if s["kind"] == "nifti"]
    assert [s["description"] for s in ims] == ["p_01 T2", "p_01 ADC"] and len({s["series_uid"] for s in ims}) == 2
    assert next(s for s in plan["series"] if s["kind"] == "rtstruct")["reference"] == "nifti:im/p_01.nii.gz#T2"
    for ch, s in enumerate(ims):
        px = [pydicom.dcmread(run.dir / i["path"]) for i in m["instances"] if i["series_uid"] == s["series_uid"]]
        total = sum(float((d.pixel_array * float(d.get("RescaleSlope", 1)) + float(d.get("RescaleIntercept", 0))).sum()) for d in px)
        assert len(px) == 5 and total == data[..., ch].sum()


def test_blank_patient_id_takes_the_folder_name(tmp_path, run):
    root = tmp_path / "in"
    for f in write_ct_series(root / "CT/7/DICOM_anon", "X"):
        d = pydicom.dcmread(f)
        d.PatientID = ""
        d.save_as(f)
    plan, inv = plan_of(root, run, subject_pattern={"regex": r"^(\d+)$"})
    store(run, plan, inv)
    ds = pydicom.dcmread(run.dir / prepare(run, "pilot")["instances"][0]["path"])
    assert ds.PatientID == "PUBLIC_Syn-SEG_7"
