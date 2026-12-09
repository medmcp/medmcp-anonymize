"""Where the tools write and what they call it (MedMCP file convention)."""

# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false

from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import nibabel as nib
import numpy as np
import pytest

from medmcp_anonymize import _outputs
from medmcp_anonymize.engine import deface as deface_engine
from medmcp_anonymize.tools.anonymize import (
    deface,
    deidentify_dicom,
    deidentify_files,
    scan_identifiers,
)
from tests.test_anonymize import NAME, PID, _dicom  # pyright: ignore[reportPrivateUsage]


@pytest.fixture
def ws(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A workspace."""
    root = tmp_path / "ws"
    root.mkdir()
    monkeypatch.setenv("MEDMCP_WORKSPACE", str(root))
    return root.resolve()


def _series(parent: Path, name: str) -> Path:
    folder = parent / name
    for i in range(2):
        _dicom(folder / f"IM{i}.dcm", n=i + 1)
    return folder


def _head(path: Path) -> Path:
    shape = (40, 48, 40)
    grid = np.indices(shape)
    head = (
        (grid[0] - 20) ** 2 / 18**2 + (grid[1] - 24) ** 2 / 22**2 + (grid[2] - 20) ** 2 / 18**2
    ) < 1
    nib.save(nib.Nifti1Image(np.where(head, 100.0, 0.0).astype(np.float32), np.eye(4)), path)
    return path


def _fake_brain_mask(image_path: Path, mask_path: Path, device: str) -> Path:
    shape = cast("nib.Nifti1Image", nib.load(image_path)).shape
    grid = np.indices(shape)
    brain = (
        (grid[0] - 20) ** 2 / 12**2 + (grid[1] - 20) ** 2 / 14**2 + (grid[2] - 24) ** 2 / 10**2
    ) < 1
    nib.save(nib.Nifti1Image(brain.astype(np.uint8), np.eye(4)), mask_path)
    return mask_path


# ── scan_identifiers ──────────────────────────────────────────────────────────


def test_scan_default_place_name_and_sidecar(ws: Path) -> None:
    """The table lands in results/medmcp/anonymize, named after the folder, with a sidecar."""
    src = _series(ws, "export")
    res = scan_identifiers(src)
    csv = Path(res["findings_csv"])
    assert csv == ws / "results" / "medmcp" / "anonymize" / "export_identifiers-found.csv"
    side = json.loads(Path(res["findings_sidecar"]).read_text())
    assert Path(res["findings_sidecar"]) == csv.with_suffix(".json")
    assert side["GeneratedBy"][0]["Tool"] == "scan_identifiers"
    assert side["Sources"] == [str(src)]


def test_scan_folder_named_after_a_patient_gets_a_neutral_name(ws: Path) -> None:
    """A folder name that holds an identifier does not reach the table's name or sidecar."""
    src = _series(ws, f"{PID}_Mustermann")
    res = scan_identifiers(src)
    assert Path(res["findings_csv"]).name == "identifiers-found.csv"
    assert "Mustermann" not in Path(res["findings_sidecar"]).read_text()


def test_scan_named_output_dir(ws: Path, tmp_path: Path) -> None:
    """A folder the user gives is used as is."""
    res = scan_identifiers(_series(ws, "export"), tmp_path / "mine")
    assert Path(res["findings_csv"]).parent == tmp_path / "mine"
    assert Path(res["findings_sidecar"]).is_file()


# ── deidentify_dicom ──────────────────────────────────────────────────────────


def test_dicom_default_is_a_desc_anon_folder_beside_the_input(ws: Path) -> None:
    """``<folder>_desc-anon/`` beside the input, one sidecar beside it, layout inside."""
    src = _series(ws, "export")
    res = deidentify_dicom(src, seed="s3cr3tseed")
    out = ws / "export_desc-anon"
    assert Path(res["output_dir"]) == out and out.is_dir()
    assert len(list(out.rglob("*.dcm"))) == 2
    assert Path(res["sidecar_path"]) == ws / "export_desc-anon.json"
    assert not list(out.rglob("*.json"))  # nothing extra travels inside the folder
    side = json.loads((ws / "export_desc-anon.json").read_text())
    assert side["Sources"] == []
    assert side["Parameters"]["seeded"] is True and "s3cr3tseed" not in json.dumps(side)
    assert side["ReidentificationKeyWritten"] is False
    assert res["mapping_csv"] is None and res["mapping_sidecar"] is None


def test_dicom_input_named_after_the_patient_gets_a_neutral_output_name(ws: Path) -> None:
    """The copy's name and sidecar carry no identifier from the original's folder name."""
    src = _series(ws, f"{PID}_Mustermann")
    res = deidentify_dicom(src)
    out = Path(res["output_dir"])
    assert out == ws / "dataset_desc-anon"
    assert res["remaining_findings"] == []
    blob = Path(res["sidecar_path"]).read_text() + str(out)
    assert PID not in blob and "Mustermann" not in blob


def test_dicom_named_output_dir_and_mapping_kept_apart(ws: Path, tmp_path: Path) -> None:
    """A given folder is the copy itself; the key goes where asked, with a sidecar free of IDs."""
    src = _series(ws, "export")
    out, key = tmp_path / "share" / "copy", tmp_path / "keys" / "key.csv"
    res = deidentify_dicom(src, out, mapping_csv=key)
    assert Path(res["output_dir"]) == out
    assert Path(res["sidecar_path"]) == tmp_path / "share" / "copy.json"
    assert PID in key.read_text()
    side = key.with_suffix(".json")
    assert Path(res["mapping_sidecar"] or "") == side
    assert PID not in side.read_text() and NAME not in side.read_text()
    assert json.loads(Path(res["sidecar_path"]).read_text())["ReidentificationKeyWritten"] is True


def test_dicom_refuses_the_input_as_output_and_a_key_inside_the_copy(ws: Path) -> None:
    """Guard rails of the default and given places."""
    src = _series(ws, "export")
    with pytest.raises(ValueError, match="input"):
        deidentify_dicom(src, src)
    with pytest.raises(ValueError, match="mapping_csv"):
        deidentify_dicom(src, mapping_csv=ws / "export_desc-anon" / "key.csv")


def test_dicom_rerun_does_not_overwrite_a_copy(ws: Path) -> None:
    """A second run into the same default folder is refused, not merged."""
    src = _series(ws, "export")
    deidentify_dicom(src)
    with pytest.raises(FileExistsError):
        deidentify_dicom(src)


# ── deidentify_files ──────────────────────────────────────────────────────────


def test_files_default_and_given_folder(ws: Path, tmp_path: Path) -> None:
    """Same convention for the BIDS/NIfTI copy; ``rename`` never reaches the sidecar."""
    src = ws / "bids"
    anat = src / "sub-MUELLER" / "anat"
    anat.mkdir(parents=True)
    nib.save(
        nib.Nifti1Image(np.zeros((4, 4, 4), np.float32), np.eye(4)),
        anat / "sub-MUELLER_T1w.nii.gz",
    )
    (anat / "sub-MUELLER_T1w.json").write_text(json.dumps({"PatientName": "Mueller^Hans"}))
    res = deidentify_files(src, rename={"MUELLER": "001"})
    out = ws / "bids_desc-anon"
    assert Path(res["output_dir"]) == out
    assert (out / "sub-001" / "anat" / "sub-001_T1w.nii.gz").is_file()
    side_text = (ws / "bids_desc-anon.json").read_text()
    assert "MUELLER" not in side_text and json.loads(side_text)["Parameters"]["rename_entries"] == 1
    res2 = deidentify_files(src, tmp_path / "elsewhere", rename={"MUELLER": "001"})
    assert Path(res2["output_dir"]) == tmp_path / "elsewhere"
    assert Path(res2["sidecar_path"]) == tmp_path / "elsewhere.json"


# ── deface ────────────────────────────────────────────────────────────────────


@pytest.fixture
def _no_hdbet(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(deface_engine, "brain_mask", _fake_brain_mask)


@pytest.mark.usefixtures("_no_hdbet")
def test_deface_default_place_names_and_sidecars(ws: Path) -> None:
    """Defaced image beside the source; QC picture in results; both with sidecars."""
    img = _head(ws / "T1w.nii.gz")
    res = deface(img, buffer_voxels=2)
    out = ws / "T1w_desc-quickshear.nii.gz"
    assert Path(res["output_path"]) == out and out.is_file()
    assert Path(res["sidecar_path"]) == ws / "T1w_desc-quickshear.json"
    qc = ws / "results" / "medmcp" / "anonymize" / "T1w_deface-qc.png"
    assert Path(res["qc_png"] or "") == qc and qc.is_file()
    assert Path(res["qc_sidecar"] or "").is_file()
    side = json.loads(Path(res["sidecar_path"]).read_text())
    assert side["Sources"] == ["T1w.nii.gz"] and side["Parameters"]["buffer_voxels"] == 2
    assert res["brain_voxels_unchanged"] == 1.0


@pytest.mark.usefixtures("_no_hdbet")
def test_deface_named_files_are_used_exactly(ws: Path, tmp_path: Path) -> None:
    """A given output_path and qc_png are used as given."""
    img = _head(ws / "T1w.nii.gz")
    out, png = tmp_path / "x" / "face_gone.nii.gz", tmp_path / "y" / "look.png"
    res = deface(img, out, qc_png=png, buffer_voxels=2)
    assert Path(res["output_path"]) == out and out.is_file()
    assert Path(res["qc_png"] or "") == png and png.is_file()
    assert Path(res["sidecar_path"]) == tmp_path / "x" / "face_gone.json"
    assert not (ws / "T1w_desc-quickshear.nii.gz").exists()


@pytest.mark.usefixtures("_no_hdbet")
def test_deface_refuses_to_overwrite_the_input(ws: Path) -> None:
    """The input is never the output."""
    img = _head(ws / "T1w.nii.gz")
    with pytest.raises(ValueError, match="new file"):
        deface(img, img)


def test_convention_module_is_the_templates_copy() -> None:
    """The convention module is present and versioned."""
    assert _outputs.CONVENTION_VERSION == "1"


@pytest.mark.usefixtures("_no_hdbet")
def test_deface_qc_of_a_nested_case_goes_under_its_folders(ws: Path) -> None:
    """Cases that share a file name do not collide in results."""
    res = deface(_head(_mk(ws / "BraTS" / "p01") / "T1w.nii.gz"), buffer_voxels=2)
    qc = ws / "results" / "medmcp" / "anonymize" / "BraTS" / "p01" / "T1w_deface-qc.png"
    assert Path(res["qc_png"] or "") == qc and qc.is_file()
    assert (ws / "BraTS" / "p01" / "T1w_desc-quickshear.nii.gz").is_file()


def _mk(folder: Path) -> Path:
    folder.mkdir(parents=True)
    return folder
