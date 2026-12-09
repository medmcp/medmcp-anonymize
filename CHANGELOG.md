# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.0] - 2026-12-09

### Changed

- Files follow MedMCP's file convention (`_outputs.py`, copied from medmcp-template).
  `output_dir` / `output_path` are now optional on every tool; a folder or file you
  name is used exactly. Every output gets a `.json` sidecar. Sidecars of
  de-identified outputs name no source path (it can hold an identifier), seed,
  `rename` table or mapping.
- De-identified copies default to `<folder>_desc-anon/` beside the input (named
  `dataset_desc-anon` when the input folder's name holds a name, ID or date from the
  data); the sidecar sits beside the folder, never inside it. The mapping CSV keeps
  no default: it is written only where asked and never inside the copy.
- Results now carry `sidecar_path` (and `findings_sidecar`, `qc_sidecar`,
  `mapping_sidecar`).

| Tool | Before | After |
|---|---|---|
| `scan_identifiers` | `<output_dir>/identifiers_found.csv` (required) | `results/medmcp/anonymize/<folder>_identifiers-found.csv` |
| `deidentify_dicom`, `deidentify_files` | `output_dir` (required) | `<folder>_desc-anon/` beside the input |
| `deface` image | `output_path` (required) | `<stem>_desc-quickshear.nii.gz` beside the input |
| `deface` picture | `<output stem>_deface_qc.png` next to the output | `results/medmcp/anonymize/<image's folders>/<stem>_deface-qc.png` |

### Fixed

- Output names: a source whose name ends in `_` or `-` (dcm2niix's `3000534_.nii.gz`) no longer gives a doubled separator (`3000534__desc-…`); `_outputs.py` from medmcp-template.


## [0.1.0] - 2026-11-29

### Fixed

- `deidentify_files`: a name or ID left in a folder or file name (no `rename` given), or in a table cell, was not flagged by the check at the end, because the copy's sidecars no longer held the names to look for. The check now searches for the original's names and IDs (from sidecars and name/ID table columns), the result says the copy is not de-identified while such findings remain, and the report masks the whole path component (a short surname leaked next to `[ID]`).

- Tools whose libraries start worker processes (`deface`: HD-BET's nnU-Net) no longer hang under
  the agent: workers are spawned instead of forked (a forked child inherited
  stdin's lock from the stdio transport's reader thread and hung at start), and
  what libraries and workers print goes to the log instead of the JSON-RPC
  stream.

### Changed

- `LICENSE` is no longer a template-shared file: the licence is each stack's own
  choice. Most stacks stay Apache-2.0; stacks that build on GPL libraries (such as
  pingouin) are GPL-3.0, and the drift check no longer flags them.
- The image workflow no longer rebuilds on every push and every pull request. Path
  filters limit it to changes that can actually alter the image — the Dockerfile, the
  dependency files, `src/**`, and the workflow itself — and dependency-bump PRs are
  skipped, since CI already tests the bump and the image is rebuilt on merge to `main`
  anyway. Building a stack image costs two native runners and a multi-gigabyte
  dependency install, so a docs- or test-only commit was buying an image nobody
  needed. Note that `README.md` and `LICENSE` are copied into the image but never read
  at runtime, so they deliberately do not trigger a rebuild; a published image can
  carry a slightly older copy of them. Stacks scaffolded before this should pick the
  change up — `medmcp-neuro-core`, `medmcp-dicom` and `medmcp-totalsegmentator` have it.

- The scaffolding docs match what a real stack ends up looking like. `CONTRIBUTING.md`
  told contributors to add an entry to `skills/<pkg>/references/TOOLS.md`, a file that
  exists in no stack and not in this template either, and it documented neither the
  versioning policy nor the all-contributors bot — even though `.all-contributorsrc`
  and the README markers ship here ready for it. The README's weights section is now
  a bundled-tools table plus a citation section, matching `NOTICE`, which already asked
  for both. `scripts/rename.sh` names `NOTICE` in its closing checklist, which it
  never did.
- README carries the all-contributors markers and points at `NOTICE` from the
  licence section, so `.all-contributorsrc` has somewhere to render and the
  attribution file is actually discoverable.

- `CODEOWNERS` is gone. Every stack repo shipped the same fully commented-out
  file behind a "replace before the repo goes public" note, so it assigned no
  ownership and requested no reviews. With two maintainers who already watch
  these repos it earns nothing today, and under code-owner-gated branch
  protection it would mean neither maintainer could merge without the other. It
  is three lines to reinstate when there are outside contributors or genuinely
  separate areas of ownership.
- Docs and build files refer to the core repo as `medmcp`, not the pre-rename
  `medmcp-dev`.

- `rename.sh` now finishes the job: it strips the `TEMPLATE-ONLY` sections from
  README/CONTRIBUTING, points the image workflow at the new stack and enables
  publishing, and removes itself. `medmcp-dicom` shipped the template's "creating a
  new package" instructions because these were left to the reader.
- README follows the same shape as the published stacks (tool inventory, skill
  inventory, development, contributing, license), so a scaffolded repo starts
  consistent instead of being reshaped later.
- The image workflow takes a `concurrency` group. Two merges landing close together
  could otherwise leave `:main` built from the older commit, silently (medmcp#109).

- Container scaffold: `Dockerfile` + `.dockerignore` + `.devcontainer` + `just docker-build`; `org.medmcp.stack` label; `rename.sh` also renames the Dockerfile and devcontainer.json; dev-container-first contributor docs.

- Initial template scaffold: pyproject + uv, ruff + pyright strict, pytest, just, pre-commit
- GitHub Actions CI workflow (lint, format-check, pyright, pytest on py3.12 / 3.13)
- Contributor docs: README, CONTRIBUTING, CODE_OF_CONDUCT, SECURITY
- Issue and PR templates with medical-context PHI warnings
- Rename helper script for one-shot placeholder replacement

### Added

- Releases: a version tag publishes the image as `:X.Y.Z`, `:X.Y` and `:latest`, signed, with a GitHub Release, and the stack reports its own version to MedMCP. Before, it reported the mcp library's version.
- Every tool declares its effect (read-only, writes new files, destructive) for MedMCP's approval card.
- A test asserting `server_config()` still satisfies the core's autodiscovery
  contract, and a commented `startup_timeout_sec` beside it. A stack that answers
  too slowly is dropped with no tools and no error, which is a miserable thing to
  debug from the far side.

- Shared-file sync: `scripts/shared-files.txt` lists what every stack inherits from
  this template, `scripts/sync-from-template.sh` pulls those files into a stack, and
  a **Template drift** workflow reports when one has diverged. Four such drifts had
  already accumulated across the stacks, unnoticed.
- `NOTICE`, `certs/` (+ `.gitignore` rules) and `.all-contributorsrc`, so a scaffolded
  stack starts with attribution, proxy-friendly builds and contributor credit rather
  than acquiring them one repo at a time.

