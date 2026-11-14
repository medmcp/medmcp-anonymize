"""Find identifying information in a folder: DICOM headers, JSON, tables, file names.

Values are never returned in the clear: a finding names the file, the field and a
masked example (first character and length), so the report itself does not leak.
"""

# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false

from __future__ import annotations

import csv
import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import pydicom
from pydicom.dataset import Dataset
from pydicom.errors import InvalidDicomError

from medmcp_anonymize.engine import rules

_TABLE_SUFFIXES = {".csv", ".tsv", ".txt"}
_NIFTI_SUFFIXES = (".nii", ".nii.gz")
_HEAD_WORDS = re.compile(
    r"(?<![a-z0-9])(head|brain|skull|neuro|cranial|kopf|sch[aä]del|cerebr\w*|t1w|t2w|flair"
    r"|mprage|spgr)(?![a-z0-9])",
    re.IGNORECASE,
)
_BURNED_IN_MODALITIES = {"OT", "SC", "DOC", "XC", "SR"}


@dataclass
class Finding:
    """One identifying value somewhere."""

    # dicom_header | dicom_free_text | dicom_private | burned_in | json | table | path
    kind: str
    where: str
    field: str
    example: str = ""
    severity: str = "high"  # high | medium | info


@dataclass
class ScanReport:
    """Everything found in one folder."""

    root: str
    n_files: int = 0
    n_dicom: int = 0
    n_json: int = 0
    n_tables: int = 0
    n_nifti: int = 0
    findings: list[Finding] = field(default_factory=lambda: [])
    face_candidates: list[str] = field(default_factory=lambda: [])
    already_deidentified: int = 0
    truncated: bool = False
    # Names and IDs read from headers and identifying table columns. Kept so a scan
    # of a de-identified copy can look for them; never shown to the user.
    identifiers: set[str] = field(default_factory=lambda: set[str]())

    def summary(self) -> dict[str, int]:
        """Findings per kind."""
        return dict(Counter(f.kind for f in self.findings))


def _iter_files(root: Path) -> Iterator[Path]:
    for path in sorted(root.rglob("*")):
        if path.is_file() and not any(
            part.startswith(".") for part in path.relative_to(root).parts
        ):
            yield path


def _read_dicom(path: Path) -> Dataset | None:
    try:
        return pydicom.dcmread(path, stop_before_pixels=True)
    except (InvalidDicomError, OSError, ValueError, AttributeError, KeyError):
        return None


def _walk_elements(ds: Dataset) -> Iterator[Any]:
    for elem in ds:
        if elem.VR == "SQ":
            for item in cast("list[Dataset]", elem.value or []):
                yield from _walk_elements(item)
        else:
            yield elem


def _scan_dicom(path: Path, ds: Dataset, rel: str, report: ScanReport, ids: set[str]) -> None:
    report.n_dicom += 1
    # Only MedMCP's own marker is trusted: other tools' "de-identified" flags
    # have been seen on files that still carry names.
    ours = rules.MEDMCP_MARKER in str(ds.get("DeidentificationMethod", "") or "")
    if ours:
        report.already_deidentified += 1
    else:
        for key in (
            "PatientName",
            "PatientID",
            "OtherPatientIDs",
            "PatientBirthDate",
            "AccessionNumber",
        ):
            value = str(ds.get(key, "") or "").strip()
            if value:
                ids.add(value)
    has_private = False
    for elem in _walk_elements(ds):
        if elem.tag.is_private:
            has_private = True
            continue
        keyword = elem.keyword or ""
        value = "" if elem.value is None else str(elem.value).strip()
        if not value:
            continue
        if elem.VR == "PN" or keyword in rules.DICOM_IDENTIFYING:
            if ours and keyword in {"PatientName", "PatientID", "AccessionNumber", "StudyID"}:
                continue  # pseudonyms written by deidentify_dicom
            report.findings.append(
                Finding("dicom_header", rel, keyword or str(elem.tag), rules.mask(value))
            )
        elif elem.VR in {"DA", "DT"}:
            if not ours:  # ours are shifted by one offset per patient
                report.findings.append(
                    Finding("dicom_header", rel, keyword, rules.mask(value), "medium")
                )
        elif keyword in rules.DICOM_FREE_TEXT:
            report.findings.append(
                Finding("dicom_free_text", rel, keyword, rules.mask(value), "medium")
            )
        elif keyword in rules.DICOM_DESCRIPTIONS and rules.DATE_PATTERN.search(value):
            report.findings.append(
                Finding("dicom_free_text", rel, f"{keyword} (date inside)", rules.mask(value))
            )
    if has_private:
        report.findings.append(Finding("dicom_private", rel, "private tags", severity="medium"))
    modality = str(ds.get("Modality", "") or "")
    if str(ds.get("BurnedInAnnotation", "")).upper() == "YES" or modality in _BURNED_IN_MODALITIES:
        report.findings.append(
            Finding("burned_in", rel, f"BurnedInAnnotation/Modality {modality}", severity="high")
        )
    text = " ".join(
        str(ds.get(k, "") or "")
        for k in ("BodyPartExamined", "StudyDescription", "SeriesDescription")
    )
    if modality in {"MR", "CT", "PT"} and _HEAD_WORDS.search(text):
        report.face_candidates.append(str(path.parent))


def _scan_json(path: Path, rel: str, report: ScanReport, ids: set[str]) -> None:
    report.n_json += 1
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return
    if not isinstance(data, dict):
        return
    meta = cast("dict[str, object]", data)
    for key, value in meta.items():
        text = "" if value is None else str(value).strip()
        if not text:
            continue
        if key in rules.JSON_IDENTIFYING:
            report.findings.append(Finding("json", rel, key, rules.mask(text)))
            if key in {"PatientName", "PatientID", "AccessionNumber"}:
                ids.add(text)
        elif key in rules.JSON_DATES:
            report.findings.append(Finding("json", rel, key, rules.mask(text), "medium"))
        elif key in rules.JSON_UIDS:
            report.findings.append(Finding("json", rel, key, rules.mask(text), "info"))
    body = json.dumps(meta)
    if ("BodyPartExamined" in meta and _HEAD_WORDS.search(str(meta.get("BodyPartExamined")))) or (
        path.name.endswith(".json") and _HEAD_WORDS.search(path.name) and "anat" in rel
    ):
        report.face_candidates.append(str(path))
    del body


def _scan_table(path: Path, rel: str, report: ScanReport, ids: set[str]) -> list[list[str]]:
    report.n_tables += 1
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return []
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
        rows = list(csv.reader(text.splitlines(), dialect))
    except csv.Error:
        rows = [line.split("\t") for line in text.splitlines()]
    if not rows:
        return []
    for col, header in enumerate(rows[0]):
        if rules.TABLE_COLUMN.search(rules.normalise_column(header)):
            values = [r[col].strip() for r in rows[1:] if col < len(r) and r[col].strip()]
            filled = len(values)
            if rules.TABLE_NAME_OR_ID.search(rules.normalise_column(header)):
                ids.update(values)
            if filled:
                report.findings.append(Finding("table", rel, header, f"{filled} filled cells"))
        elif any(
            col < len(r) and rules.DATE_PATTERN.fullmatch(r[col].strip() or "x") for r in rows[1:20]
        ):
            report.findings.append(Finding("table", rel, f"{header} (dates)", severity="medium"))
    return rows


def scan_folder(
    root: Path, *, max_files: int = 50_000, known_identifiers: set[str] | None = None
) -> ScanReport:
    """Scan every file under *root* for identifying information.

    ``known_identifiers`` are names and IDs from elsewhere (the original of a
    de-identified copy): the copy's own headers no longer contain them, so without
    them a name left in a folder name would go unnoticed.
    """
    report = ScanReport(root=str(root))
    ids: set[str] = set(known_identifiers or ())
    tables: dict[str, list[list[str]]] = {}
    paths: list[str] = []
    face_seen: set[str] = set()
    for path in _iter_files(root):
        if report.n_files >= max_files:
            report.truncated = True
            break
        report.n_files += 1
        rel = str(path.relative_to(root))
        paths.append(rel)
        name = path.name.lower()
        if name.endswith(".json"):
            _scan_json(path, rel, report, ids)
        elif path.suffix.lower() in _TABLE_SUFFIXES:
            tables[rel] = _scan_table(path, rel, report, ids)
        elif name.endswith(_NIFTI_SUFFIXES):
            report.n_nifti += 1
        else:
            ds = _read_dicom(path)
            if ds is not None:
                _scan_dicom(path, ds, rel, report, ids)
    # Identifiers seen in headers, searched for where they should not be.
    report.identifiers = set(ids)
    tokens = rules.identifier_tokens(ids)
    # Reported once per path component, not once per file below it.
    leaked: dict[str, set[str]] = defaultdict(set)
    dated: set[str] = set()
    for rel in paths:
        parts = Path(rel).parts
        for depth, part in enumerate(parts):
            prefix = str(Path(*parts[: depth + 1]))
            low = part.lower()
            for token in tokens:
                if token in low:
                    leaked[prefix].add(token)
            if rules.DATE_PATTERN.search(part):
                dated.add(prefix)
    for prefix in sorted(dated):
        report.findings.append(
            Finding(
                "path",
                prefix,
                "date in file or folder name",
                rules.mask(Path(prefix).name),
                "medium",
            )
        )
    for rel, found in sorted(leaked.items()):
        report.findings.append(
            Finding(
                "path", rel, "name or ID from the headers in the path", rules.mask(sorted(found)[0])
            )
        )
    for rel, rows in tables.items():
        # Like paths: a cell holding a name piece ("Mueller_Hans", "Hans Mueller") counts.
        hits = sum(1 for r in rows[1:] for c in r if any(t in c.strip().lower() for t in tokens))
        if hits:
            report.findings.append(
                Finding("table", rel, "names or IDs from the headers", f"{hits} cells")
            )
    for cand in report.face_candidates:
        face_seen.add(cand)
    report.face_candidates = sorted(face_seen)
    report.findings = _dedupe(report.findings)
    # The report must not leak what it found: identifiers and dates in paths are masked.
    for f in report.findings:
        f.where = mask_path(f.where, tokens)
    report.face_candidates = [mask_path(c, tokens) for c in report.face_candidates]
    return report


def mask_path(text: str, tokens: set[str]) -> str:
    """*text* with identifiers replaced by ``[ID]`` and dates by ``[date]``.

    A path component that contains an identifier is masked whole: the rest of
    ``DOE_JOHN`` is as identifying as the part long enough to be a token.
    """
    low_tokens = [t.lower() for t in tokens]
    parts = re.split(r"([/\\])", text)
    masked = ["[ID]" if any(t in part.lower() for t in low_tokens) else part for part in parts]
    return rules.DATE_PATTERN.sub("[date]", "".join(masked))


def _dedupe(findings: list[Finding]) -> list[Finding]:
    """One finding per (kind, field, folder) with a count in ``where``."""
    groups: dict[tuple[str, str, str], list[Finding]] = defaultdict(list)
    for f in findings:
        if f.kind == "json":
            folder = ""  # one row per sidecar key across the dataset
        elif f.kind in {"path", "table"}:
            folder = f.where
        else:
            folder = str(Path(f.where).parent)
        groups[(f.kind, f.field, folder)].append(f)
    out: list[Finding] = []
    for (kind, fld, folder), items in groups.items():
        first = items[0]
        if kind == "json":
            where = first.where if len(items) == 1 else f"{len(items)} sidecars, e.g. {first.where}"
        else:
            where = folder if len(items) == 1 else f"{folder} ({len(items)} files)"
        out.append(Finding(kind, where, fld, first.example, first.severity))
    order = {"high": 0, "medium": 1, "info": 2}
    return sorted(out, key=lambda f: (order.get(f.severity, 3), f.kind, f.where))
