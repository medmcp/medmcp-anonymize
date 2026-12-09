# medmcp-anonymize

De-identify imaging datasets for the [medmcp](https://github.com/medmcp) ecosystem: find
identifying information without showing it, write a de-identified copy (DICOM headers, JSON
sidecars, tables, file and folder names), and remove faces from head scans. Originals are
never modified.

> [!WARNING]
> MedMCP and its ecosystem are research software under active development and are **not
> licensed for clinical use**. Automatic de-identification reduces risk; it does not replace
> the review your data-protection rules require. Pixel data is only changed by `deface`;
> burned-in text is detected from the header and left out, never read from the pixels.

## Tool inventory

| Tool name | Description | Inputs | Outputs |
|---|---|---|---|
| `scan_identifiers` | Find names, IDs, birth dates, addresses, institutions, physicians, device serials, dates, free text, private tags, possible burned-in text, and identifiers repeated in file names or tables. Values are masked. | `input_dir`, `output_dir` (optional) | `results/medmcp/anonymize/<folder>_identifiers-found.csv` (+ `.json`), summary, findings table, head scans that may show a face |
| `deidentify_dicom` | DICOM PS3.15 Annex E via dicognito, plus: physicians/institutions/birth date emptied (age kept), free text removed, dates scrubbed from descriptions, private tags dropped, possible burned-in files left out, output laid out by pseudonym. Re-scans the output. | `input_dir`, `output_dir` (optional), `mapping_csv`, `seed`, `id_prefix`, `keep_private_tags`, `include_burned_in` | `<folder>_desc-anon/` beside the input (+ `.json` beside it), optional mapping CSV (only where you say; never inside the copy) |
| `deidentify_files` | BIDS/NIfTI side: identifying sidecar keys and (optionally) dates removed, identifying table columns removed, NIfTI header free text cleared, `rename` applied to paths and cells, dates stripped from names. Re-scans the output. | `input_dir`, `output_dir` (optional), `rename`, `dates` | `<folder>_desc-anon/` beside the input (+ `.json` beside it) |
| `deface` | HD-BET brain mask + quickshear: everything on the face side of a plane under the brain is zeroed; the brain is unchanged. | `image_path`, `output_path` (optional), `qc_png`, `buffer_voxels` | `<stem>_desc-quickshear.nii.gz` beside the image, before/after picture in `results/medmcp/anonymize/` (each with a `.json` sidecar) |

### Bundled tools

| Tool / weights | Used by | Source | License |
|---|---|---|---|
| dicognito | `deidentify_dicom` | [blairconrad/dicognito](https://github.com/blairconrad/dicognito), package dependency | MIT |
| pydicom | all DICOM reading/writing | [pydicom](https://github.com/pydicom/pydicom), package dependency | MIT |
| HD-BET (code) | `deface` (brain mask) | [MIC-DKFZ/HD-BET](https://github.com/MIC-DKFZ/HD-BET), package dependency | Apache-2.0 |
| HD-BET weights | `deface` | Zenodo record 14445620, baked into the image | see the Zenodo record |
| quickshear | `deface` (cut plane) | [nipy/quickshear](https://github.com/nipy/quickshear), package dependency | BSD-3-Clause |

### Tested on

- MIDI-B (Medical Image De-Identification benchmark, TCIA `Pseudo-PHI-DICOM-Data`, CC BY 4.0):
  836 CT/MR files with synthetic names, addresses, phone numbers, dates in descriptions and
  free-text comments. After `deidentify_dicom` the scan of the output finds nothing.
- Synthetic DICOM/BIDS fixtures in `tests/`.

### Citation

- **HD-BET** — Isensee F, Schell M, Tursunova I, et al. Automated brain extraction of
  multisequence MRI using artificial neural networks. *Hum Brain Mapp* 40(17):4952–4964 (2019).
  [doi:10.1002/hbm.24750](https://doi.org/10.1002/hbm.24750)
- **quickshear** — Schimke N, Hale J. Quickshear defacing for neuroimages. *HealthSec'11*
  (2011).
- **DICOM PS3.15 Annex E** — NEMA, Basic Application Level Confidentiality Profile.

Full third-party attribution belongs in [`NOTICE`](NOTICE).

### Hardware requirements

- `scan_identifiers`, `deidentify_dicom`, `deidentify_files`: CPU only.
- `deface`: runs HD-BET for the brain mask, on a CUDA GPU when one is available and on
  the CPU otherwise (slower). The image is a GPU stack (`"gpu": true` in its
  `org.medmcp.stack` label) for this tool.

## Skill inventory

| Skill | What it is for |
|---|---|
| `anonymize-dataset` | Check a dataset for identifying information and produce a de-identified copy (DICOM headers, JSON sidecars, tables, file names) and defaced head scans. |

Skills live in `src/<package>/skills/<task-name>/SKILL.md`: the workflow steps and
the gotchas for a task, not a description of the tools. The `name:` field must
match the directory name.

---

## Development

### Develop in the dev container (recommended)

This repo ships a dev container (`.devcontainer/`) with the full toolchain
(Python 3.12 + uv, `just`, git, Docker CLI). It derives from the shared
`medmcp-base` image, so build that once from the core repo first (`just docker-base`
in a `medmcp` checkout). Then open the repo with the **Dev Container** action in
PyCharm (2024.2+) or **Reopen in Container** in VS Code — `uv sync` runs on first
start. See the core repo's [CONTRIBUTING](https://github.com/medmcp/medmcp/blob/main/CONTRIBUTING.md)
for IDE specifics.

### Local install (alternative)

```bash
just setup     # install uv, sync dev environment, register pre-commit hooks
just check     # lint + format-check + typecheck + tests
just fix       # auto-fix lint and format
```

For local agent use, install the stack into its own uv tool environment:

```bash
uv tool install --editable .
```

The package registers itself via the `[medmcp.stacks]` entry point. The local
agent autodiscovers it on the next session — no manual config needed.

### Container image (deployment)

```bash
just docker-build           # build the stack image (FROM medmcp-base)
```

It is a stdio MCP server. The medmcp **core** launches it on demand via a
`stacks.d/<your-package>.toml` manifest (`docker run -i …`; GPU stacks add
`--device nvidia.com/gpu=all`, CDI), so deployment nodes need no host Python
install. Build both architectures — the core refuses to install a foreign-arch
image rather than failing later with "exec format error". Pin any GPU/CUDA build
in `pyproject.toml` against the fleet driver floor (CUDA 12.8 / driver R570).

### Staying in sync with the template

Files shared with [medmcp-template](https://github.com/medmcp/medmcp-template) are
listed in `scripts/shared-files.txt`. The **Template drift** workflow reports when
one of them diverges; `./scripts/sync-from-template.sh` pulls them back. A change
that belongs in every stack goes in the template, not here.

---

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Short version: fork, `just setup`, `just check`, open a PR against `main`.

### Contributors

<!-- ALL-CONTRIBUTORS-LIST:START - Do not remove or modify this section -->
<!-- prettier-ignore-start -->
<!-- markdownlint-disable -->
<!-- ALL-CONTRIBUTORS-LIST:END -->

This project follows the [all-contributors](https://allcontributors.org) specification — contributions of any kind are welcome!

## License

[Apache 2.0](LICENSE). Third-party tools, model weights, and templates bundled by
this stack retain their own licenses and are attributed in [`NOTICE`](NOTICE).
