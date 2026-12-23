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
