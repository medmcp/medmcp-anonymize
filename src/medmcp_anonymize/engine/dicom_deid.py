"""De-identify a folder of DICOM files into a new folder.

dicognito implements DICOM PS3.15 Annex E (names, IDs, addresses, institutions,
UIDs remapped consistently, dates shifted by one offset per patient so intervals
survive). On top of it:

- free-text attributes that staff type into (comments, history, reasons) are
  removed, and dates are scrubbed out of study and series descriptions;
- private tags are removed unless asked to keep them;
- files whose pixels may show text (burned-in annotation, screenshots, documents)
  are left out unless asked to include them;
- the output layout is built from the de-identified header
  (``<PatientID>/<StudyInstanceUID>/<SeriesNumber>_<SeriesDescription>/<n>.dcm``),
  so no folder or file name from the source survives.

The originals are never modified.
"""

# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false

from __future__ import annotations

import csv
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import pydicom
from dicognito.anonymizer import Anonymizer
from pydicom.dataset import Dataset
from pydicom.multival import MultiValue

from medmcp_anonymize.engine import rules
from medmcp_anonymize.engine.scan import _BURNED_IN_MODALITIES, _iter_files, _read_dicom  # pyright: ignore[reportPrivateUsage]

_SAFE = re.compile(r"[^A-Za-z0-9_.-]+")


@dataclass
class DicomDeidResult:
    """What was written and what was left out."""

    n_in: int = 0
    n_written: int = 0
    n_not_dicom: int = 0
    skipped_burned_in: list[str] = field(default_factory=lambda: [])
    n_patients: int = 0
    n_studies: int = 0
    n_series: int = 0
    removed_free_text: Counter[str] = field(default_factory=lambda: Counter())
    scrubbed_descriptions: int = 0
    mapping_rows: list[tuple[str, str]] = field(default_factory=lambda: [])


def _clean_part(text: str, fallback: str) -> str:
    cleaned = _SAFE.sub("_", rules.DATE_PATTERN.sub("", text)).strip("_.")
    return cleaned[:48] or fallback


def deidentify_dicom_folder(
    input_dir: Path,
    output_dir: Path,
    *,
    seed: str | None = None,
    keep_private_tags: bool = False,
    include_burned_in: bool = False,
    id_prefix: str = "",
) -> DicomDeidResult:
    """De-identify every DICOM file under *input_dir* into *output_dir*.

    Args:
        input_dir: Folder with the original DICOM files (any layout).
        output_dir: New folder for the de-identified copies; must not be inside
            *input_dir*.
        seed: Makes the replacement IDs and the date shift reproducible; the same
            seed on a later delivery maps the same patient to the same pseudonym.
            Treat it like a key: whoever has it can redo the mapping.
        keep_private_tags: Keep vendor private tags (may hold identifiers).
        include_burned_in: Also copy files whose pixels may show text.
        id_prefix: Prefix for the new PatientIDs (e.g. ``"STUDY01-"``).
    """
    input_dir, output_dir = input_dir.resolve(), output_dir.resolve()
    if output_dir == input_dir or input_dir in output_dir.parents:
        raise ValueError("output_dir must not be inside input_dir")
    anonymizer = Anonymizer(id_prefix=id_prefix, seed=seed)
    result = DicomDeidResult()
    patients: set[str] = set()
    studies: set[str] = set()
    series: set[str] = set()
    seen_map: dict[str, str] = {}
    for path in _iter_files(input_dir):
        result.n_in += 1
        header = _read_dicom(path)
        if header is None:
            result.n_not_dicom += 1
            continue
        modality = str(header.get("Modality", "") or "")
        burned = (
            str(header.get("BurnedInAnnotation", "")).upper() == "YES"
            or modality in _BURNED_IN_MODALITIES
        )
        if burned and not include_burned_in:
            result.skipped_burned_in.append(str(path.relative_to(input_dir)))
            continue
        ds: Dataset = pydicom.dcmread(path)
        original_id = str(ds.get("PatientID", "") or "")
        anonymizer.anonymize(ds)
        new_id = str(ds.get("PatientID", "") or "UNKNOWN")
        ds.PatientName = new_id
        for keyword in rules.DICOM_EMPTY_AFTER:
            if keyword in ds:
                ds[keyword].value = ""
        ds.PatientIdentityRemoved = "YES"
        # LO, one or more values of up to 64 characters each: ours goes first.
        old = ds.get("DeidentificationMethod")
        old_values = (
            [str(v) for v in old] if isinstance(old, MultiValue) else ([str(old)] if old else [])
        )
        ds.DeidentificationMethod = [
            rules.MEDMCP_MARKER,
            *[v[:64] for v in old_values if v and v != rules.MEDMCP_MARKER],
        ]
        for keyword in rules.DICOM_FREE_TEXT:
            if keyword in ds and str(ds.get(keyword, "") or "").strip():
                del ds[keyword]
                result.removed_free_text[keyword] += 1
        for keyword in rules.DICOM_DESCRIPTIONS:
            value = str(ds.get(keyword, "") or "")
            if value and rules.DATE_PATTERN.search(value):
                setattr(
                    ds, keyword, re.sub(r"\s{2,}", " ", rules.DATE_PATTERN.sub("", value)).strip()
                )
                result.scrubbed_descriptions += 1
        if not keep_private_tags:
            ds.remove_private_tags()
        if original_id and original_id not in seen_map:
            seen_map[original_id] = new_id
            result.mapping_rows.append((original_id, new_id))
        study_uid = str(ds.get("StudyInstanceUID", "") or "study")
        series_uid = str(ds.get("SeriesInstanceUID", "") or "series")
        patients.add(new_id)
        studies.add(study_uid)
        series.add(series_uid)
        series_dir = (
            f"{int(ds.get('SeriesNumber', 0) or 0):03d}_"
            f"{_clean_part(str(ds.get('SeriesDescription', '') or ''), modality or 'series')}"
        )
        sop_tail = _clean_part(str(ds.get("SOPInstanceUID", "")), "x")[-12:]
        target = (
            output_dir
            / _clean_part(new_id, "patient")
            / _clean_part(study_uid, "study")
            / series_dir
            / f"{int(ds.get('InstanceNumber', 0) or 0):05d}_{sop_tail}.dcm"
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        ds.save_as(target, enforce_file_format=True)
        result.n_written += 1
    result.n_patients, result.n_studies, result.n_series = len(patients), len(studies), len(series)
    return result


def write_mapping(rows: list[tuple[str, str]], path: Path) -> None:
    """Original PatientID → pseudonym, for re-identification by whoever is allowed to."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["original_patient_id", "pseudonym"])
        writer.writerows(rows)
