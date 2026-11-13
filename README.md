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
| `scan_identifiers` | Find names, IDs, birth dates, addresses, institutions, physicians, device serials, dates, free text, private tags, possible burned-in text, and identifiers repeated in file names or tables. Values are masked. | `input_dir`, `output_dir` | `identifiers_found.csv`, summary, findings table, head scans that may show a face |
| `deidentify_dicom` | DICOM PS3.15 Annex E via dicognito, plus: physicians/institutions/birth date emptied (age kept), free text removed, dates scrubbed from descriptions, private tags dropped, possible burned-in files left out, output laid out by pseudonym. Re-scans the output. | `input_dir`, `output_dir`, `mapping_csv`, `seed`, `id_prefix`, `keep_private_tags`, `include_burned_in` | de-identified copy, optional mapping CSV (kept apart from the data) |
| `deidentify_files` | BIDS/NIfTI side: identifying sidecar keys and (optionally) dates removed, identifying table columns removed, NIfTI header free text cleared, `rename` applied to paths and cells, dates stripped from names. Re-scans the output. | `input_dir`, `output_dir`, `rename`, `dates` | de-identified copy |
| `deface` | HD-BET brain mask + quickshear: everything on the face side of a plane under the brain is zeroed; the brain is unchanged. | `image_path`, `output_path`, `qc_png`, `buffer_voxels` | defaced NIfTI, before/after side-view picture |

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

## Skill inventory

| Skill | What it is for |
|---|---|
| `<task-name>` | REPLACE ME — one line on the task this skill guides the agent through. |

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

Files shared with [medmcp-anonymize](https://github.com/medmcp/medmcp-anonymize) are
listed in `scripts/shared-files.txt`. The **Template drift** workflow reports when
one of them diverges; `./scripts/sync-from-template.sh` pulls them back. A change
that belongs in every stack goes in the template, not here.

---

<!-- TEMPLATE-ONLY:START -->
<!-- Everything between these markers is scaffolding instructions for
     someone creating a stack FROM this template. `scripts/rename.sh`
     deletes it, so a scaffolded repo never ships it. -->

## What's in the box

| Area | Files | Notes |
|---|---|---|
| Build / deps | `pyproject.toml`, `.python-version` | uv-managed, Python ≥3.12, `mcp>=1.0` |
| MCP server | `src/medmcp_anonymize/server.py` | FastMCP over stdio; `server_config()` enables autodiscovery; add tools here |
| Tool scaffold | `src/medmcp_anonymize/tools/example.py` | One file per tool group; include `_render` key for format-critical tools |
| AgentSkill | `src/medmcp_anonymize/skills/<task-name>/SKILL.md` | Workflow steps + gotchas; `name` field must match directory name |
| Dev workflow | `justfile`, `.pre-commit-config.yaml` | `just setup`, `just check`, `just fix` |
| Dev container | `.devcontainer/` | Recommended dev workflow (PyCharm / VS Code) — same toolchain as deployment |
| Container image | `Dockerfile`, `.dockerignore` | Ship the stack as a stdio MCP server image (`FROM medmcp-base`); `just docker-build` |
| CI | `.github/workflows/ci.yml` | Lint, format-check, pyright (strict), pytest on py3.12 / 3.13 |
| Contributor docs | `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md` | |
| Issue management | `.github/ISSUE_TEMPLATE/*`, `PULL_REQUEST_TEMPLATE.md` | Medical-context-aware with PHI warnings |

---

## Using this template

### 1. Scaffold a new repo

Click **Use this template → Create a new repository** on GitHub, then clone locally.

### 2. Rename the placeholder package

```bash
./scripts/rename.sh medmcp-dicom
rm scripts/rename.sh
```

### 3. Update metadata

Edit `pyproject.toml`: set `description`, `keywords`, `authors`, and the `Homepage`/`Issues` URLs.

Confirm that `server_config()` in `server.py` returns the correct `name` and `command` — these must match the renamed console script so the local agent resolves the right binary during autodiscovery.

### 4. Implement your tools

- Add tool functions to `src/<your_package>/tools/`.
- Register them in `src/<your_package>/server.py` with `mcp.add_tool(your_tool)`.
- FastMCP derives the MCP `name`, `description`, and `inputSchema` from the function signature and docstring — keep docstrings focused on what the tool does and what it returns.
- For tools with specific output format requirements, include a `_render` key (str) in the return dict with display rules and a required next action (see `process_image` in `example.py`).

### 5. Update the AgentSkill

- Rename `src/<your_package>/skills/<your_package>/` to a task name (e.g. `explore-data`,
  `segment-brain`). Update the `name` field in `SKILL.md` to match the new directory name.
- Replace the placeholder workflow and gotchas with domain-specific guidance.
- **Do not add output format rules to SKILL.md** — those belong in the tool's `_render`
  return value. Keep the skill focused on workflow steps and gotchas only.

### 6. Install and activate

Install the package as a uv tool — the local agent autodiscovers it on the next session:

```bash
uv tool install ./medmcp-dicom          # local dev
# or
uv tool install medmcp-dicom            # from PyPI once published
```

The package declares itself via the `[medmcp.stacks]` entry point (written to `entry_points.txt` at install time). The agent scans all uv tool environments for this section, calls `server_config()` to retrieve the server name and command, and resolves the absolute binary path — no manual edits to `.vibe/config.toml` needed.

The AgentSkill in `src/<your_package>/skills/<task-name>/` is picked up by the agent alongside the MCP server — no separate install step needed.

### 7. Verify

```bash
just setup && just check
```

---

<!-- TEMPLATE-ONLY:END -->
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
