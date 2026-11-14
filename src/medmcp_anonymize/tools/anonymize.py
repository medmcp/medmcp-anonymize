"""MCP tools: find and remove identifying information, and deface head images."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Literal, TypedDict

from medmcp_anonymize.engine.scan import Finding, ScanReport, scan_folder

_PRIVACY = (
    "Never print an identifying value; the results show masked examples only "
    "(first character and length), and so must you."
)


class ScanResult(TypedDict):
    """Identifying information found in a folder."""

    summary: str
    n_files: int
    n_dicom: int
    n_json: int
    n_tables: int
    n_nifti: int
    findings_by_kind: dict[str, int]
    findings: list[dict[str, str]]
    findings_csv: str
    face_candidates: list[str]
    deidentified_by_medmcp: int
    _render: str


def _rows(findings: list[Finding], limit: int = 40) -> list[dict[str, str]]:
    return [
        {
            "severity": f.severity,
            "kind": f.kind,
            "field": f.field,
            "where": f.where,
            "example": f.example,
        }
        for f in findings[:limit]
    ]


def _write_findings(findings: list[Finding], path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["severity", "kind", "field", "where", "masked_example"])
        for f in findings:
            writer.writerow([f.severity, f.kind, f.field, f.where, f.example])
    return str(path)


def _summary(report: ScanReport) -> str:
    high = sum(1 for f in report.findings if f.severity == "high")
    if not report.findings:
        return f"Checked {report.n_files} files: nothing identifying found."
    return (
        f"Checked {report.n_files} files ({report.n_dicom} DICOM, {report.n_json} JSON, "
        f"{report.n_tables} tables, {report.n_nifti} NIfTI): {len(report.findings)} findings, "
        f"{high} of them high (names, IDs, birth dates, institutions, burned-in text)."
    )


def scan_identifiers(input_dir: Path, output_dir: Path) -> ScanResult:
    """Find identifying information in a dataset folder, without showing it.

    Reads every DICOM header (sequences and private tags included), JSON sidecar,
    CSV/TSV table and file or folder name under ``input_dir``. Reports names, IDs,
    birth dates, addresses, institutions, physicians, device serial numbers,
    calendar dates, free-text comments, private tags, files that may show text in
    their pixels (burned-in annotation, screenshots), and names or IDs from the
    headers that reappear in file names or table cells. Head scans that may show a
    face are listed for ``deface``. Values are masked in the result and in the CSV.

    Use it first when someone wants to share, upload or publish data, or asks
    "is this anonymised?", and again on the output of ``deidentify_dicom`` /
    ``deidentify_files`` to check it.

    Args:
        input_dir: Absolute path of the folder to check.
        output_dir: Workspace folder for ``identifiers_found.csv``.
    """
    report = scan_folder(Path(input_dir))
    csv_path = _write_findings(report.findings, Path(output_dir) / "identifiers_found.csv")
    return ScanResult(
        summary=_summary(report),
        n_files=report.n_files,
        n_dicom=report.n_dicom,
        n_json=report.n_json,
        n_tables=report.n_tables,
        n_nifti=report.n_nifti,
        findings_by_kind=report.summary(),
        findings=_rows(report.findings),
        findings_csv=csv_path,
        face_candidates=report.face_candidates[:50],
        deidentified_by_medmcp=report.already_deidentified,
        _render=(
            "DISPLAY RULES — follow exactly:\n"
            "Say the summary sentence. Then a table of findings (severity, kind, field, where, "
            "masked example), high first; point to findings_csv for the rest. If "
            "face_candidates is not empty, say that those head scans may show a face and can "
            "be defaced with `deface`. " + _PRIVACY + "\n"
            "NEXT ACTION: offer `deidentify_dicom` for DICOM folders and `deidentify_files` "
            "for BIDS/NIfTI folders, writing to a new folder; the originals stay untouched."
        ),
    )


class DicomDeidResultDict(TypedDict):
    """Result of de-identifying a DICOM folder."""

    output_dir: str
    files_in: int
    files_written: int
    not_dicom: int
    skipped_burned_in: int
    skipped_examples: list[str]
    patients: int
    studies: int
    series: int
    free_text_removed: dict[str, int]
    descriptions_scrubbed: int
    mapping_csv: str | None
    remaining_findings: list[dict[str, str]]
    remaining_summary: str
    _render: str


def deidentify_dicom(
    input_dir: Path,
    output_dir: Path,
    mapping_csv: Path | None = None,
    seed: str | None = None,
    id_prefix: str = "",
    keep_private_tags: bool = False,
    include_burned_in: bool = False,
) -> DicomDeidResultDict:
    """De-identify a folder of DICOM files into a new folder (originals untouched).

    DICOM PS3.15 Annex E via dicognito: names, IDs, addresses and UIDs are replaced
    consistently across the whole folder (one patient keeps one pseudonym, series
    stay linked), dates are shifted by one offset per patient so intervals between
    scans survive, physicians, institutions, stations, device serial numbers and
    birth dates are emptied (age is kept). Free-text comments are removed, dates
    are scrubbed from descriptions, private tags are dropped. Files that may show
    text in their pixels are left out unless ``include_burned_in``. The output is
    laid out as ``<pseudonym>/<study>/<series>/`` so no source folder name
    survives. The result ends with a scan of the output.

    Args:
        input_dir: Folder with the original DICOM files (any layout).
        output_dir: New, empty folder for the de-identified copies.
        mapping_csv: Where to write original PatientID → pseudonym. Re-identifying:
            keep it apart from the data (it may not be inside ``output_dir``).
        seed: Makes pseudonyms and date shifts reproducible across deliveries;
            treat it like a key.
        id_prefix: Prefix for the pseudonyms, e.g. ``"STUDY01-"``.
        keep_private_tags: Keep vendor private tags (they can hold identifiers).
        include_burned_in: Also copy files that may show text in their pixels.
    """
    from medmcp_anonymize.engine.dicom_deid import deidentify_dicom_folder, write_mapping

    out = Path(output_dir)
    if mapping_csv is not None and out.resolve() in Path(mapping_csv).resolve().parents:
        raise ValueError("mapping_csv must not be inside output_dir: it would travel with the data")
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"{out} is not empty; choose a new folder")
    res = deidentify_dicom_folder(
        Path(input_dir),
        out,
        seed=seed,
        keep_private_tags=keep_private_tags,
        include_burned_in=include_burned_in,
        id_prefix=id_prefix,
    )
    if mapping_csv is not None:
        write_mapping(res.mapping_rows, Path(mapping_csv))
    check = scan_folder(out)
    return DicomDeidResultDict(
        output_dir=str(out),
        files_in=res.n_in,
        files_written=res.n_written,
        not_dicom=res.n_not_dicom,
        skipped_burned_in=len(res.skipped_burned_in),
        skipped_examples=res.skipped_burned_in[:10],
        patients=res.n_patients,
        studies=res.n_studies,
        series=res.n_series,
        free_text_removed=dict(res.removed_free_text),
        descriptions_scrubbed=res.scrubbed_descriptions,
        mapping_csv=str(mapping_csv) if mapping_csv else None,
        remaining_findings=_rows(check.findings, 20),
        remaining_summary=_summary(check),
        _render=(
            "DISPLAY RULES — follow exactly:\n"
            "Say how many files were written for how many patients/studies/series, how many "
            "were left out as possible burned-in text (and that they need a look before "
            "sharing), and what was removed. Then remaining_summary and any remaining "
            "findings. If mapping_csv is set, say it re-identifies the data and must be kept "
            "apart. Say that pixel data was not checked for faces or text: head scans should "
            "be defaced with `deface`. " + _PRIVACY
        ),
    )


class FilesDeidResultDict(TypedDict):
    """Result of de-identifying a BIDS/NIfTI folder."""

    output_dir: str
    files: int
    json_keys_removed: dict[str, int]
    table_columns_removed: dict[str, list[str]]
    table_cells_replaced: int
    paths_renamed: int
    nifti_headers_cleared: int
    remaining_findings: list[dict[str, str]]
    remaining_summary: str
    _render: str


def deidentify_files(
    input_dir: Path,
    output_dir: Path,
    rename: dict[str, str] | None = None,
    dates: Literal["remove", "keep"] = "remove",
) -> FilesDeidResultDict:
    """De-identify a BIDS or NIfTI folder into a new folder (originals untouched).

    Removes identifying keys from JSON sidecars (patient name and ID, birth date,
    institution, physicians, station, device serial number, comments, UIDs) and,
    with ``dates="remove"``, calendar dates and times; removes identifying table
    columns (names, birth dates, record numbers, addresses, phone, e-mail);
    clears NIfTI header free text; strips dates from file and folder names; and
    applies ``rename`` (e.g. ``{"MUELLER_HANS": "sub-001"}``) to file and folder
    names and table cells. Images are copied otherwise unchanged; faces are not
    removed (use ``deface``). The result ends with a scan of the output.

    Args:
        input_dir: Folder to copy (BIDS or any NIfTI layout, with JSON and tables).
        output_dir: New, empty folder.
        rename: Old → new for names or IDs in paths and table cells. Without it,
            names in folder or file names stay; the check at the end flags any name
            or ID from the original's sidecars and tables that is still there.
        dates: ``"remove"`` (default) drops date and time keys from sidecars;
            ``"keep"`` leaves them.
    """
    from medmcp_anonymize.engine.files_deid import deidentify_files_folder

    out = Path(output_dir)
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"{out} is not empty; choose a new folder")
    # Names and IDs from the original: the copy's sidecars no longer hold them, so the
    # check below would not know what to look for in folder names and table cells.
    known = scan_folder(Path(input_dir)).identifiers
    res = deidentify_files_folder(Path(input_dir), out, rename=rename, dates=dates)
    check = scan_folder(out, known_identifiers=known)
    return FilesDeidResultDict(
        output_dir=str(out),
        files=res.n_files,
        json_keys_removed=dict(res.json_keys_removed),
        table_columns_removed=res.table_columns_removed,
        table_cells_replaced=res.table_cells_replaced,
        paths_renamed=res.renamed_paths,
        nifti_headers_cleared=res.nifti_headers_cleared,
        remaining_findings=_rows(check.findings, 20),
        remaining_summary=_summary(check),
        _render=(
            "DISPLAY RULES — follow exactly:\n"
            "Say what was removed (sidecar keys with counts, table columns, renamed paths), "
            "then remaining_summary and any remaining findings. If a remaining finding is a "
            "name or ID in a path or table, say plainly that the copy is NOT de-identified "
            "yet and must not be shared, and offer to run again with `rename` mapping each "
            "subject's folder name to a pseudonym (sub-001, sub-002, ...) in a new folder. "
            "Say that faces in head scans are not removed by this step (`deface`). " + _PRIVACY
        ),
    )


class DefaceResult(TypedDict):
    """Result of defacing one image."""

    output_path: str
    qc_png: str | None
    removed_fraction: float
    brain_voxels_unchanged: float
    _render: str


def deface(
    image_path: Path,
    output_path: Path,
    qc_png: Path | None = None,
    buffer_voxels: int = 10,
) -> DefaceResult:
    """Remove the face from a 3D head MRI or CT (HD-BET brain mask + quickshear).

    The brain is found with HD-BET; everything on the face side of a plane under
    the brain's outline (plus ``buffer_voxels`` margin) is set to zero, so ears,
    nose, mouth and eyes are removed and the brain is untouched. Writes a side-view
    picture before/after (``qc_png``, default next to the output) that must be
    looked at: automatic defacing can leave part of a face or cut too much.

    Args:
        image_path: 3D head image (NIfTI).
        output_path: Where to write the defaced image (a new file).
        qc_png: Where to write the before/after picture.
        buffer_voxels: Margin between the brain and the cutting plane.
    """
    from medmcp_anonymize.engine.deface import deface_image

    out = Path(output_path)
    if out.resolve() == Path(image_path).resolve():
        raise ValueError("output_path must be a new file, not the input")
    png = Path(qc_png) if qc_png else out.with_name(out.name.split(".")[0] + "_deface_qc.png")
    res = deface_image(Path(image_path), out, buffer_voxels=buffer_voxels, qc_png=png)
    return DefaceResult(
        output_path=res["output_path"],
        qc_png=res["qc_png"],
        removed_fraction=res["removed_fraction"],
        brain_voxels_unchanged=res["brain_voxels_unchanged"],
        _render=(
            "DISPLAY RULES — follow exactly:\n"
            "Give output_path and show qc_png (the viewer shows it). Say what share of the "
            "head was removed and that the brain was unchanged (brain_voxels_unchanged). Ask "
            "the user to look at the picture: the face must be gone and the brain intact. "
            "Defacing does not touch the header; run `deidentify_files` or `deidentify_dicom` "
            "for that."
        ),
    )
