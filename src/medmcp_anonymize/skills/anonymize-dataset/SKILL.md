---
name: anonymize-dataset
description: Check a dataset for identifying information and produce a de-identified copy (DICOM headers, JSON sidecars, tables, file names) and defaced head scans.
---

# Skill: anonymize-dataset

## When

- The user wants to share, upload, send, publish or hand over data, or asks
  whether a folder is anonymised / contains patient data.
- Before anything leaves the institution. Never claim data is anonymous without
  having run `scan_identifiers` on the copy that will leave.

## How

1. `scan_identifiers(input_dir)`: what is in there (the findings table goes to
   `results/medmcp/anonymize/`, masked; pass `output_dir` only if the user names a folder). Report the
   summary and the table of findings. Values are masked; never print one.
2. Make a de-identified **copy** in a new folder (originals are never changed):
   - DICOM → `deidentify_dicom(input_dir, mapping_csv=...)`. Without `output_dir`
     the copy is `<folder>_desc-anon/` beside the input (`dataset_desc-anon` if
     the folder's name holds a name or ID), with its sidecar beside it. Only if the
     user wants to be able to re-identify, ask where the mapping file should go:
     it has no default place and may not be inside the copy; keep it apart from
     the data and from what is shared. Files that may show text in their pixels are
     left out by default: say how many and that they need a look.
   - BIDS / NIfTI / tables → `deidentify_files(input_dir, rename=...)` (copy in `<folder>_desc-anon/`).
     Ask whether dates must go (`dates="remove"`, default) or are needed for the
     analysis (`"keep"`).
3. Head MRI/CT that may show a face (`face_candidates`) → `deface(image)`
   per image (writes `<stem>_desc-quickshear.nii.gz` beside it; the picture is in
   `results/medmcp/anonymize/`), and show the before/after picture; the user has to look at it.
4. Run `scan_identifiers` on the output and report what is left.

## Rules

- Never write a name, ID or seed into a file name or note; the tools keep them out of
  sidecars (no `Sources`, no seed, no `rename` table).

- Header and file de-identification do not touch pixels: faces need `deface`,
  burned-in text needs a human look.
- Do not write scripts to edit headers or rename files; these tools do it and
  check their own output. If something is not covered, say so and ask.
- Pseudonymised (mapping kept) is not anonymous; say which one the user has.
