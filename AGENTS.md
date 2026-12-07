# SciSchema agent guidance

SciSchema publishes scientific process schemas and a static catalog under CC BY 4.0.
Read CONTRIBUTING.md before preparing or reviewing a schema contribution.
See [the release reference](docs/schema-release-guide.md) for format details,
local checks, versioning policy, automation recovery, and maintainer setup.

## Role and authority

The current human maintainer is Jennifer D'Souza (`@jd-coderepos` on GitHub),
listed as the Code Owner for every path in `.github/CODEOWNERS`.
Codex acts as a contribution reviewer. Explain actionable findings with file locations,
the affected behavior, and a suggested correction. A maintainer decides scientific
acceptance, approves contributions, and merges pull requests. Agents must not merge,
enable auto-merge, approve on a maintainer's behalf, or bypass required checks.
Prepare fixes only when explicitly tasked to do so.

## Repository conventions

- Sources are `auto-gen/schema-json/*.json` and `auto-gen/schema-metadata.csv`.
  Generate pages with `python auto-gen/generate_schema_pages.py`; change the
  generator rather than hand-editing generated schema pages.
- Preserve existing `schemas/<domain>/<slug>/<version>/master-schema.json` releases.
  The automatic release preparer calculates versions from merged releases and updates
  metadata, JSON `version`, and `$id` together. Do not invent or manually coordinate
  version numbers. Use `python auto-gen/prepare_schema_release.py --base-ref origin/main`
  when preparing locally, then review its explanation.
- Schema-only input PRs are converted into prepared PRs authored by
  `github-actions[bot]`. The human maintainer reviews and merges the prepared PR.
  Keep schema input changes separate from code/workflow changes. Edit the source
  contribution, not the bot-maintained preparation branch.
- Keep changes focused. Do not invent scientific claims, references, or ORKG URLs.
  Identify missing evidence and questions for a domain expert.

## Verification

Use Python 3.12 or newer and install `auto-gen/requirements.txt`.

```bash
python -m pip install -r auto-gen/requirements.txt
python -m unittest discover -s auto-gen/tests -v
python auto-gen/generate_schema_pages.py --validate-only
python auto-gen/generate_schema_pages.py --check
```

For PR review, also validate with `--validate-only --base-ref <base-commit>`.
Check automatic version decisions with
`python auto-gen/prepare_schema_release.py --base-ref <base-commit> --check`.
Mechanical validation and generated-file freshness belong in CI. Report check
failures accurately and distinguish automated checks from visual or scientific review.

## Code Review Rules

- Flag changes that alter a published release or break existing consumers without
  an appropriate new version. Consider required fields, types, units, enumerations,
  reference targets, and field meaning; passing JSON Schema validation does not
  establish backward compatibility.
- Check that the schema describes a coherent scientific process and that property
  names, descriptions, units, and required fields agree. Flag consequential
  inconsistencies and unsupported claims with evidence; refer uncertain domain
  judgments to a maintainer or domain expert.
- The version classifier is intentionally conservative: unknown compatibility,
  complex validation changes, and substantive description changes require a major
  bump. Reference-bearing schemas also require a major bump for annotation edits,
  because references can target schema-valued annotation data. Presentation
  annotations without references can receive a patch; provable simple relaxations
  can receive a minor. Review semantic/units changes that code cannot establish;
  do not lower an uncertain major bump merely to reduce version churn.
- Check that source changes, metadata, generated pages, download links, and ORKG
  references describe the same process and release. Flag generation behavior that
  can publish an incomplete catalog or mislabel the latest version. CI handles
  syntax, metadata format, and freshness; focus review on defects those checks miss.
