"""De-identification on synthetic DICOM, BIDS and image data."""

# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false

from __future__ import annotations

import json
from pathlib import Path

import nibabel as nib
import numpy as np
import pydicom
import pytest
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, MRImageStorage, generate_uid

from medmcp_anonymize.engine.deface import deface_image
from medmcp_anonymize.tools.anonymize import (
    deidentify_dicom,
    deidentify_files,
    scan_identifiers,
)

NAME = "Mustermann^Erika"
PID = "KIS4711000"


def _dicom(
    path: Path, *, patient: str = NAME, pid: str = PID, n: int = 1, modality: str = "MR"
) -> None:
    meta = FileMetaDataset()
    meta.MediaStorageSOPClassUID = MRImageStorage
    meta.MediaStorageSOPInstanceUID = generate_uid()
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    ds = FileDataset(str(path), {}, file_meta=meta, preamble=b"\0" * 128)
    ds.SOPClassUID = MRImageStorage
    ds.SOPInstanceUID = meta.MediaStorageSOPInstanceUID
    ds.StudyInstanceUID = "1.2.3.4"
    ds.SeriesInstanceUID = "1.2.3.4.5"
    ds.PatientName = patient
    ds.PatientID = pid
    ds.PatientBirthDate = "19610412"
    ds.PatientAge = "063Y"
    ds.PatientSex = "F"
    ds.StudyDate = "20240301"
    ds.InstitutionName = "Klinikum Musterstadt"
    ds.ReferringPhysicianName = "Dr^Hausarzt"
    ds.DeviceSerialNumber = "SN12345"
    ds.Modality = modality
    ds.SeriesDescription = "t1_mprage_sag 01.03.2024"
    ds.SeriesNumber = 3
    ds.InstanceNumber = n
    ds.ImageComments = "Patient Mustermann, Station 4"
    ds.Rows = ds.Columns = 4
    ds.BitsAllocated = ds.BitsStored = 16
    ds.HighBit = 15
    ds.SamplesPerPixel = 1
    ds.PhotometricInterpretation = "MONOCHROME2"
    ds.PixelRepresentation = 0
    ds.PixelData = np.zeros((4, 4), np.uint16).tobytes()
    ds.add_new(0x00091010, "LO", "private vendor note")
    path.parent.mkdir(parents=True, exist_ok=True)
    ds.save_as(path, enforce_file_format=True)


@pytest.fixture
def dicom_dir(tmp_path: Path) -> Path:
    """Three MR slices in a folder named after the patient, plus a screenshot."""
    root = tmp_path / "in" / f"{PID}_Mustermann" / "20240301"
    for i in range(3):
        _dicom(root / f"IM{i}.dcm", n=i + 1)
    _dicom(tmp_path / "in" / "screens" / "sc.dcm", modality="SC")
    return tmp_path / "in"


def test_scan_finds_names_dates_paths_and_burned_in(dicom_dir: Path, tmp_path: Path) -> None:
    """Every kind of identifier is found, and no value appears in the result."""
    res = scan_identifiers(dicom_dir, tmp_path / "report")
    kinds = res["findings_by_kind"]
    for kind in ("dicom_header", "dicom_free_text", "dicom_private", "burned_in", "path"):
        assert kinds.get(kind), kind
    fields = {f["field"] for f in res["findings"]}
    assert {"PatientName", "PatientID", "PatientBirthDate", "InstitutionName"} <= fields
    text = json.dumps(res) + Path(res["findings_csv"]).read_text()
    assert NAME not in text and "Mustermann" not in text and PID not in text


def test_deidentify_dicom_leaves_nothing_and_keeps_links(dicom_dir: Path, tmp_path: Path) -> None:
    """Output scans clean; one pseudonym per patient; burned-in left out; mapping apart."""
    out, mapping = tmp_path / "out", tmp_path / "keys" / "mapping.csv"
    res = deidentify_dicom(dicom_dir, out, mapping_csv=mapping, seed="s")
    assert res["files_written"] == 3 and res["skipped_burned_in"] == 1
    assert res["patients"] == 1 and res["series"] == 1
    assert res["remaining_findings"] == [], res["remaining_findings"]
    files = sorted(out.rglob("*.dcm"))
    ds = pydicom.dcmread(files[0])
    assert str(ds.PatientName) == str(ds.PatientID) != PID
    assert ds.PatientAge == "063Y" and not ds.get("PatientBirthDate")
    assert "ImageComments" not in ds and "2024" not in str(ds.SeriesDescription)
    assert not any(e.tag.is_private for e in ds)
    assert all("Mustermann" not in str(p) and PID not in str(p) for p in files)
    assert PID in mapping.read_text()


def test_mapping_may_not_travel_with_the_data(dicom_dir: Path, tmp_path: Path) -> None:
    """A mapping file inside the output is refused."""
    with pytest.raises(ValueError, match="mapping_csv"):
        deidentify_dicom(dicom_dir, tmp_path / "out", mapping_csv=tmp_path / "out" / "m.csv")


def test_deidentify_files_bids(tmp_path: Path) -> None:
    """Sidecar keys, table columns, dates in names and renamed IDs."""
    src = tmp_path / "bids"
    anat = src / "sub-MUELLER" / "ses-20240301" / "anat"
    anat.mkdir(parents=True)
    img = nib.Nifti1Image(np.zeros((4, 4, 4), np.float32), np.eye(4))
    img.header["descrip"] = b"Mueller 2024-03-01"
    nib.save(img, anat / "sub-MUELLER_ses-20240301_T1w.nii.gz")
    (anat / "sub-MUELLER_ses-20240301_T1w.json").write_text(
        json.dumps(
            {
                "PatientName": "Mueller^Hans",
                "AcquisitionDateTime": "2024-03-01T10:00:00",
                "EchoTime": 0.003,
            }
        )
    )
    (src / "participants.tsv").write_text(
        "participant_id\tname\tdate_of_birth\tage\nsub-MUELLER\tHans Mueller\t1960-01-01\t64\n"
    )
    out = tmp_path / "out"
    res = deidentify_files(src, out, rename={"MUELLER": "001"})
    assert res["json_keys_removed"] == {"PatientName": 1, "AcquisitionDateTime": 1}
    assert res["table_columns_removed"]["participants.tsv"] == ["name", "date_of_birth"]
    sidecar = next(out.rglob("*.json"))
    assert json.loads(sidecar.read_text()) == {"EchoTime": 0.003}
    assert "MUELLER" not in str(sidecar) and "20240301" not in str(sidecar)
    assert (out / "participants.tsv").read_text().splitlines() == [
        "participant_id\tage",
        "sub-001\t64",
    ]
    nii = next(out.rglob("*.nii.gz"))
    header = nib.load(nii).header
    assert bytes(header["descrip"]).strip(b"\0") == b""  # pyright: ignore[reportIndexIssue]
    assert res["remaining_findings"] == []


def test_deidentify_files_flags_names_left_in_paths(tmp_path: Path) -> None:
    """Without ``rename`` a name in a folder name survives, and the check says so."""
    src = tmp_path / "export"
    folder = src / "Mueller_Hans" / "anat"
    folder.mkdir(parents=True)
    nib.save(nib.Nifti1Image(np.zeros((4, 4, 4), np.float32), np.eye(4)), folder / "t1.nii.gz")
    (folder / "t1.json").write_text(json.dumps({"PatientName": "Mueller^Hans", "EchoTime": 0.003}))
    (src / "clinical.csv").write_text("patient_name,folder,edss\nHans Mueller,Mueller_Hans,2.0\n")
    res = deidentify_files(src, tmp_path / "out")
    assert res["json_keys_removed"] == {"PatientName": 1}
    kinds = {(f["kind"], f["field"]) for f in res["remaining_findings"]}
    assert ("path", "name or ID from the headers in the path") in kinds
    assert ("table", "names or IDs from the headers") in kinds  # the 'folder' column
    # The finding names where, never the name itself.
    assert all("mueller" not in str(f).lower() for f in res["remaining_findings"])
    assert all("hans" not in str(f).lower() for f in res["remaining_findings"])
    assert "NOT de-identified" in res["_render"]


def test_deface_with_given_mask_keeps_the_brain(tmp_path: Path) -> None:
    """With a brain mask, the face side is cut and the brain is unchanged."""
    shape = (40, 48, 40)
    grid = np.indices(shape)
    head = (
        (grid[0] - 20) ** 2 / 18**2 + (grid[1] - 24) ** 2 / 22**2 + (grid[2] - 20) ** 2 / 18**2
    ) < 1
    brain = (
        (grid[0] - 20) ** 2 / 12**2 + (grid[1] - 20) ** 2 / 14**2 + (grid[2] - 24) ** 2 / 10**2
    ) < 1
    data = np.where(head, 100.0, 0.0).astype(np.float32)
    affine = np.eye(4)
    nib.save(nib.Nifti1Image(data, affine), tmp_path / "head.nii.gz")
    nib.save(nib.Nifti1Image(brain.astype(np.uint8), affine), tmp_path / "mask.nii.gz")
    res = deface_image(
        tmp_path / "head.nii.gz",
        tmp_path / "defaced.nii.gz",
        mask_path=tmp_path / "mask.nii.gz",
        buffer_voxels=2,
        qc_png=tmp_path / "qc.png",
    )
    assert res["brain_voxels_unchanged"] == 1.0
    assert 0 < res["removed_fraction"] < 0.6
    assert (tmp_path / "qc.png").is_file()
