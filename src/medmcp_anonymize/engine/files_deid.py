"""De-identify the non-DICOM side of a dataset: JSON sidecars, tables, file names.

Copies a folder (BIDS or any NIfTI layout) to a new folder and on the way:

- removes identifying keys from JSON sidecars, and removes or keeps calendar
  dates (``dates="remove"`` default; ``"keep"`` leaves them);
- removes identifying columns from CSV/TSV tables (names, birth dates, record
  numbers, addresses, phone, e-mail) and replaces subject IDs given in
  ``rename``;
- renames file and folder names with ``rename`` (old → new), and strips dates
  from file and folder names;
- copies images unchanged, except that a NIfTI header's free-text fields
  (``descrip``, ``aux_file``, ``db_name``) are cleared.

The originals are never modified.
"""

# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false

from __future__ import annotations

import csv
import io
import json
import re
import shutil
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, cast

import nibabel as nib

from medmcp_anonymize.engine import rules
from medmcp_anonymize.engine.scan import _iter_files  # pyright: ignore[reportPrivateUsage]


@dataclass
class FilesDeidResult:
    """What was changed while copying."""

    n_files: int = 0
    json_keys_removed: Counter[str] = field(default_factory=lambda: Counter())
    table_columns_removed: dict[str, list[str]] = field(default_factory=lambda: {})
    renamed_paths: int = 0
    nifti_headers_cleared: int = 0
    table_cells_replaced: int = 0


def _rename_part(part: str, rename: dict[str, str]) -> str:
    out = part
    for old, new in sorted(rename.items(), key=lambda kv: -len(kv[0])):
        if old:
            out = re.sub(re.escape(old), new, out, flags=re.IGNORECASE)
    out = rules.DATE_PATTERN.sub("", out)
    out = re.sub(r"[_-]{2,}", "_", out).strip("_-")
    return out or "x"


def _clean_json(data: dict[str, object], dates: str, result: FilesDeidResult) -> dict[str, object]:
    drop = set(rules.JSON_IDENTIFYING) | set(rules.JSON_UIDS)
    if dates == "remove":
        drop |= rules.JSON_DATES
    out: dict[str, object] = {}
    for key, value in data.items():
        if key in drop and value not in (None, ""):
            result.json_keys_removed[key] += 1
            continue
        out[key] = value
    return out


def _clean_table(text: str, rename: dict[str, str], rel: str, result: FilesDeidResult) -> str:
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = "\t" if "\t" in text.splitlines()[0] else ","
    rows = list(csv.reader(text.splitlines(), delimiter=delimiter))
    if not rows:
        return text
    keep = [
        i for i, h in enumerate(rows[0]) if not rules.TABLE_COLUMN.search(rules.normalise_column(h))
    ]
    removed = [h for i, h in enumerate(rows[0]) if i not in keep]
    if removed:
        result.table_columns_removed[rel] = removed
    patterns = [
        (re.compile(re.escape(old), re.IGNORECASE), new)
        for old, new in sorted(rename.items(), key=lambda kv: -len(kv[0]))
        if old
    ]
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=delimiter, lineterminator="\n")
    for n, row in enumerate(rows):
        cells = [row[i] if i < len(row) else "" for i in keep]
        if n > 0 and patterns:
            new_cells: list[str] = []
            for cell in cells:
                new = cell
                for pattern, replacement in patterns:
                    new = pattern.sub(replacement, new)
                if new != cell:
                    result.table_cells_replaced += 1
                new_cells.append(new)
            cells = new_cells
        writer.writerow(cells)
    return buf.getvalue()


def deidentify_files_folder(
    input_dir: Path,
    output_dir: Path,
    *,
    rename: dict[str, str] | None = None,
    dates: Literal["remove", "keep"] = "remove",
) -> FilesDeidResult:
    """Copy *input_dir* to *output_dir* without identifying keys, columns and names."""
    input_dir, output_dir = input_dir.resolve(), output_dir.resolve()
    if output_dir == input_dir or input_dir in output_dir.parents:
        raise ValueError("output_dir must not be inside input_dir")
    rename = dict(rename or {})
    result = FilesDeidResult()
    for path in _iter_files(input_dir):
        result.n_files += 1
        rel = path.relative_to(input_dir)
        new_parts = [_rename_part(p, rename) for p in rel.parts]
        if new_parts != list(rel.parts):
            result.renamed_paths += 1
        target = output_dir.joinpath(*new_parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        name = path.name.lower()
        if name.endswith(".json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError, UnicodeDecodeError):
                shutil.copy2(path, target)
                continue
            if isinstance(data, dict):
                data = _clean_json(cast("dict[str, object]", data), dates, result)
            target.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        elif path.suffix.lower() in {".csv", ".tsv"}:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            target.write_text(_clean_table(text, rename, str(rel), result), encoding="utf-8")
        elif name.endswith((".nii", ".nii.gz")):
            img = nib.load(path)
            header = cast("nib.Nifti1Header", img.header)
            if any(
                bytes(header[k]).strip(b"\x00 ")
                for k in ("descrip", "aux_file", "db_name")
                if k in header
            ):
                for k in ("descrip", "aux_file", "db_name"):
                    if k in header:
                        header[k] = b""
                nib.save(img, target)
                result.nifti_headers_cleared += 1
            else:
                shutil.copy2(path, target)
        else:
            shutil.copy2(path, target)
    return result
