"""MCP tools: find and remove identifying information, and deface head images."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Literal, TypedDict

from medmcp_anonymize import _outputs
from medmcp_anonymize.engine import rules
from medmcp_anonymize.engine.scan import Finding, ScanReport, scan_folder

STACK = "anonymize"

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
    findings_sidecar: str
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


def _naming_source(folder: Path, identifiers: set[str]) -> Path:
    """The path whose name an output beside *folder* is built from.

    ``<folder>_desc-anon`` carries the folder's name; when that name holds a name,
    an ID or a date from the data, a copy named after it would carry the
    identifier in its own name, so a neutral ``dataset`` stands in.
    """
    low = folder.name.lower()
    tokens = rules.identifier_tokens(identifiers)
    if any(t in low for t in tokens) or rules.DATE_PATTERN.search(folder.name):
        return folder.parent / "dataset"
    return folder


def _copy_target(
    source: Path, output_dir: Path | None, identifiers: set[str]
) -> tuple[Path, Path | None]:
    """The new folder of a de-identified copy, and the source its name came from.

    A given *output_dir* is the new folder itself; otherwise
    ``<source>_desc-anon/`` beside the source (see :func:`_naming_source`).
    The folder is not created. The second value is ``None`` when the name was made
    neutral, so the sidecar says nothing about the original either.
    """
    if output_dir is not None and str(output_dir).strip():
        return Path(output_dir).expanduser(), None
    named = _naming_source(source, identifiers)
    folder = _outputs.derived_folder(named) / _outputs.derived_name(named, desc="anon", ext="")
    return folder, (source if named == source else None)


def _write_copy_sidecar(
    folder: Path,
    tool: str,
    parameters: dict[str, object],
    mapping: Path | None,
) -> str:
    """Sidecar of a de-identified copy, beside the folder (it does not travel with it).

    No ``Sources``: the original's path may carry a name, and this record sits where
    the copy is shared from. Parameters never hold the seed, a ``rename`` table or a
    mapping: those are keys.
    """
    return str(
        _outputs.write_sidecar(
            folder,
            stack=STACK,
            tool=tool,
            sources=[],
            parameters=parameters,
            extra={
                "SourcesOmitted": "the original's path can hold identifiers",
                "ReidentificationKeyWritten": mapping is not None,
            },
        )
    )


def _summary(report: ScanReport) -> str:
    high = sum(1 for f in report.findings if f.severity == "high")
    if not report.findings:
        return f"Checked {report.n_files} files: nothing identifying found."
    return (
        f"Checked {report.n_files} files ({report.n_dicom} DICOM, {report.n_json} JSON, "
        f"{report.n_tables} tables, {report.n_nifti} NIfTI): {len(report.findings)} findings, "
        f"{high} of them high (names, IDs, birth dates, institutions, burned-in text)."
    )


def scan_identifiers(input_dir: Path, output_dir: Path | None = None) -> ScanResult:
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
        output_dir: Folder for the findings table. Default
            ``results/medmcp/anonymize/<the folder's parents>/``;
            a given folder is used as is. The table is ``<folder name>_identifiers-found.csv``
            (``identifiers-found.csv`` when the folder's name itself holds an
            identifier), with a ``.json`` sidecar.
    """
    folder = Path(input_dir)
    report = scan_folder(folder)
    neutral = _naming_source(folder, report.identifiers) != folder
    out_csv = _outputs.result_path(
        STACK,
        "identifiers-found",
        ".csv",
        source=None if neutral else folder,
        output_dir=output_dir,
    )
    csv_path = _write_findings(report.findings, out_csv)
    sidecar = _outputs.write_sidecar(
        out_csv,
        stack=STACK,
        tool="scan_identifiers",
        sources=[] if neutral else [folder],
        parameters={"n_files": report.n_files},
        extra={"Masked": True},
    )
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
        findings_sidecar=str(sidecar),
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
    sidecar_path: str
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
    mapping_sidecar: str | None
    remaining_findings: list[dict[str, str]]
    remaining_summary: str
    _render: str


def deidentify_dicom(
    input_dir: Path,
    output_dir: Path | None = None,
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
        output_dir: New, empty folder for the de-identified copies; used as is.
            Default: ``<input folder>_desc-anon/`` beside the input folder (named
            ``dataset_desc-anon`` when the input folder's name holds a name, ID or
            date from the data). A ``.json`` sidecar sits beside the new folder, not
            inside it, and names no source or seed.
        mapping_csv: Where to write original PatientID → pseudonym; used exactly as
            given, and none is written without it. It re-identifies the data, so it
            is the one file that must never travel with the copy: it may not be
            inside ``output_dir``, and there is no default place for it. Put it
            somewhere apart from the data and from what is shared.
        seed: Makes pseudonyms and date shifts reproducible across deliveries;
            treat it like a key.
        id_prefix: Prefix for the pseudonyms, e.g. ``"STUDY01-"``.
        keep_private_tags: Keep vendor private tags (they can hold identifiers).
        include_burned_in: Also copy files that may show text in their pixels.
    """
    from medmcp_anonymize.engine.dicom_deid import deidentify_dicom_folder, write_mapping

    source = Path(input_dir)
    out, _ = _copy_target(source, output_dir, scan_folder(source).identifiers)
    if mapping_csv is not None and out.resolve() in Path(mapping_csv).resolve().parents:
        raise ValueError("mapping_csv must not be inside output_dir: it would travel with the data")
    if out.resolve() == source.resolve() or source.resolve() in out.resolve().parents:
        raise ValueError("output_dir must not be the input folder or inside it")
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"{out} is not empty; choose a new folder")
    out.mkdir(parents=True, exist_ok=True)
    res = deidentify_dicom_folder(
        Path(input_dir),
        out,
        seed=seed,
        keep_private_tags=keep_private_tags,
        include_burned_in=include_burned_in,
        id_prefix=id_prefix,
    )
    mapping_sidecar: str | None = None
    if mapping_csv is not None:
        write_mapping(res.mapping_rows, Path(mapping_csv))
        mapping_sidecar = str(
            _outputs.write_sidecar(
                mapping_csv,
                stack=STACK,
                tool="deidentify_dicom",
                sources=[],
                parameters={},
                extra={"Sensitive": "re-identifies the data; keep apart from it"},
            )
        )
    sidecar = _write_copy_sidecar(
        out,
        "deidentify_dicom",
        {
            "seeded": seed is not None,
            "id_prefix": id_prefix,
            "keep_private_tags": keep_private_tags,
            "include_burned_in": include_burned_in,
            "files_written": res.n_written,
        },
        Path(mapping_csv) if mapping_csv else None,
    )
    check = scan_folder(out)
    return DicomDeidResultDict(
        output_dir=str(out),
        sidecar_path=sidecar,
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
        mapping_sidecar=mapping_sidecar,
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
    sidecar_path: str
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
    output_dir: Path | None = None,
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
        output_dir: New, empty folder; used as is. Default: ``<input folder>_desc-anon/``
            beside the input folder (named ``dataset_desc-anon`` when the input
            folder's name holds a name, ID or date from the data). A ``.json``
            sidecar sits beside the new folder, not inside it, and names no source
            and no ``rename`` entry.
        rename: Old → new for names or IDs in paths and table cells. Without it,
            names in folder or file names stay; the check at the end flags any name
            or ID from the original's sidecars and tables that is still there.
        dates: ``"remove"`` (default) drops date and time keys from sidecars;
            ``"keep"`` leaves them.
    """
    from medmcp_anonymize.engine.files_deid import deidentify_files_folder

    source = Path(input_dir)
    # Names and IDs from the original: the copy's sidecars no longer hold them, so the
    # check below would not know what to look for in folder names and table cells.
    known = scan_folder(source).identifiers
    out, _ = _copy_target(source, output_dir, known | set(rename or {}))
    if out.resolve() == source.resolve() or source.resolve() in out.resolve().parents:
        raise ValueError("output_dir must not be the input folder or inside it")
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"{out} is not empty; choose a new folder")
    out.mkdir(parents=True, exist_ok=True)
    res = deidentify_files_folder(Path(input_dir), out, rename=rename, dates=dates)
    sidecar = _write_copy_sidecar(
        out,
        "deidentify_files",
        {"dates": dates, "rename_entries": len(rename or {}), "files": res.n_files},
        None,
    )
    check = scan_folder(out, known_identifiers=known)
    return FilesDeidResultDict(
        output_dir=str(out),
        sidecar_path=sidecar,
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
    sidecar_path: str
    qc_png: str | None
    qc_sidecar: str | None
    removed_fraction: float
    brain_voxels_unchanged: float
    _render: str


def deface(
    image_path: Path,
    output_path: Path | None = None,
    qc_png: Path | None = None,
    buffer_voxels: int = 10,
) -> DefaceResult:
    """Remove the face from a 3D head MRI or CT (HD-BET brain mask + quickshear).

    The brain is found with HD-BET; everything on the face side of a plane under
    the brain's outline (plus ``buffer_voxels`` margin) is set to zero, so ears,
    nose, mouth and eyes are removed and the brain is untouched. Writes a side-view
    picture before/after (``qc_png``) that must be looked at: automatic defacing
    can leave part of a face or cut too much.

    The defaced image is a derivative of the input and goes beside it as
    ``<stem>_desc-quickshear.nii.gz`` (``desc`` names the defacing method, not the
    brain mask), with a ``.json`` sidecar that names the source by file name only,
    since the sidecar may be shared with the image. The picture goes to
    ``results/medmcp/anonymize/<the image's folders>/<stem>_deface-qc.png`` (+ sidecar).

    Args:
        image_path: 3D head image (NIfTI).
        output_path: Where to write the defaced image (a new file); used exactly as
            given. Default: beside the input, ``<stem>_desc-quickshear.nii.gz``.
        qc_png: Where to write the before/after picture; used exactly as given.
            Default ``results/medmcp/anonymize/<the image's folders>/<stem>_deface-qc.png``.
        buffer_voxels: Margin between the brain and the cutting plane.
    """
    from medmcp_anonymize.engine.deface import deface_image

    src = Path(image_path)
    if output_path is not None and Path(output_path).resolve() == src.resolve():
        raise ValueError("output_path must be a new file, not the input")
    out = _outputs.derived_path(
        src,
        desc="quickshear",
        filename=Path(output_path).name if output_path else None,
        output_dir=Path(output_path).parent if output_path else None,
    )
    png = _outputs.result_path(
        STACK,
        "deface-qc",
        ".png",
        source=src,
        filename=Path(qc_png).name if qc_png else None,
        output_dir=Path(qc_png).parent if qc_png else None,
    )
    res = deface_image(src, out, buffer_voxels=buffer_voxels, qc_png=png)
    parameters = {"buffer_voxels": buffer_voxels, "brain_mask": "HD-BET", "method": "quickshear"}
    sidecar = _outputs.write_sidecar(
        out,
        stack=STACK,
        tool="deface",
        sources=[src.name],
        parameters=parameters,
        extra={"SourcesNote": "file name only; the full path can hold identifiers"},
    )
    qc_sidecar = _outputs.write_sidecar(
        png, stack=STACK, tool="deface", sources=[src.name], parameters=parameters
    )
    return DefaceResult(
        output_path=res["output_path"],
        sidecar_path=str(sidecar),
        qc_png=res["qc_png"],
        qc_sidecar=str(qc_sidecar),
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
