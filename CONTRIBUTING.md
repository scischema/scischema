# Contributing to SciSchema

SciSchema is a community-driven collection of machine-readable scientific process
schemas. Contributions are welcome through GitHub pull requests. A maintainer
reviews scientific content, approves contributions, and merges changes.

Unless otherwise noted, schemas and documentation are published under the
[Creative Commons Attribution 4.0 International License (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/).
See [LICENSE](LICENSE) for the full text.

## Set up

Fork [the repository](https://github.com/scischema/scischema), clone your fork, and
create a branch. Maintainers can create a branch directly in the repository.
Use Python 3.12 or newer and install the validation dependency:

```bash
python -m pip install -r auto-gen/requirements.txt
```

## Add a schema and its metadata

Place the source JSON Schema in `auto-gen/schema-json/<filename>.json`.
Use a lowercase filename with digits or single hyphens between words, such as
`pcr.json`. The schema must:

- Declare `"$schema": "https://json-schema.org/draft/2020-12/schema"`.
- Have `"type": "object"`, nonempty top-level `properties`, a title, and a description.
- Include a string `version`, such as `"1.0.0"`.
- Use a versioned `$id` matching its metadata:
  `https://scischema.org/schemas/<domain_slug>/<slug>/<version>/master-schema.json`.

Add exactly one row per source file to `auto-gen/schema-metadata.csv`. Preserve
the existing header and column order:

```csv
filename,process_name,domain_slug,domain_name,slug,orkg_url,description,version
pcr.json,PCR,biology,Biology & Biotechnology,pcr,https://orkg.org/templates/R1640868,Polymerase Chain Reaction amplifies DNA.,1.0.0
```

All fields are required except `orkg_url`, which may be empty. Use an actual HTTPS
URL on `orkg.org` when a template is available; leave the field empty otherwise.
Quote CSV values containing commas or quotes. Reuse an existing domain's slug and
name where appropriate. Domain slugs and schema slugs use lowercase letters,
digits, and single hyphens between words. Filenames and domain/slug pairs must be
unique, and all source JSON files must have metadata rows.

## Update an existing schema

Published files at `schemas/<domain_slug>/<slug>/<version>/master-schema.json`
are immutable. Do not edit, remove, or rename an existing release. Change the
source file, increase `version` in both the JSON and CSV, and update `$id` to the
new versioned URL. The generator preserves previous releases and updates the
unversioned download to the current release.

Use semantic versions (`major.minor.patch`, optionally with a prerelease suffix
such as `1.1.0-rc.1`; build metadata is not supported in release directory names).
Increase the major version for incompatible changes, such as removing a field,
adding a required field, or narrowing accepted values. Use a minor version for
compatible additions and a patch version for compatible corrections. The current
version cannot be older than an already published version. Metadata-only changes
that leave schema bytes unchanged do not require a new release.

## Validate and generate

From the repository root:

```bash
python -m unittest discover -s auto-gen/tests -v
python auto-gen/generate_schema_pages.py --validate-only
python auto-gen/generate_schema_pages.py
python auto-gen/generate_schema_pages.py --check
```

The generator validates all metadata and source schemas before writing output.
Invalid JSON, invalid JSON Schemas, missing files, duplicate destinations, unsafe
paths, version or `$id` mismatches, and attempts to overwrite releases fail the run
with a nonzero exit code. Duplicate JSON keys and nonstandard constants such as
`NaN` are rejected. Validation runs offline and does not check remote URL
availability or prove scientific correctness or backward compatibility.

Generation creates or updates:

```text
schemas/index.html
schemas/<domain_slug>/<slug>/index.html
schemas/<domain_slug>/<slug>/master-schema.json
schemas/<domain_slug>/<slug>/<version>/master-schema.json
```

`--validate-only` writes nothing. `--check` writes nothing and fails if an expected
generated file is missing or stale. To check for edits or deletions of historical
releases relative to a Git commit, also use:

```bash
python auto-gen/generate_schema_pages.py --validate-only --base-ref origin/main
```

Fetch the base branch first if it is not available locally. Commit the source,
metadata, and **all** changed or newly generated files under `schemas/`, including
the catalog index and versioned release. Change the generator to adjust generated
markup; direct edits to generated pages will be replaced on regeneration.

## Inspect and submit a pull request

Serve the repository root to inspect root-relative links and styles:

```bash
python -m http.server 8000
```

Visit `http://localhost:8000/schemas/<domain_slug>/<slug>/`. Confirm that the title,
description, property table, current version, and catalog entry are correct. Check
both the latest and versioned schema downloads, and the ORKG link if provided.

Open a pull request using the repository's PR template. Explain the process,
provide scientific references where appropriate, and identify any compatibility
changes or questions for domain reviewers.

## Automated checks and maintainer review

The **Schema CI** workflow runs on every pull request, pushes to `main`, and manual
runs from the Actions tab. It requires no API key or other secret and has read-only
repository permissions.

- **Validate schemas** runs the regression tests and validates the whole catalog.
  On PRs it also compares published releases against the PR base commit; on pushes
  it compares against the previous commit (except a new branch's zero SHA).
- **Generate catalog** rebuilds the schema pages and index. It uploads a complete
  `scischema-site-<run_id>` artifact for review, retained for seven days, then fails
  if generated files differ from those committed in the PR, including new files.
  Download the artifact from the workflow run, extract it, and serve its root with
  `python -m http.server 8000` to inspect the site.

If the generation check fails, run the generator locally and commit the output.
The workflow generates a review artifact; it does not push commits, deploy the
site, or merge contributions. Existing site publishing settings remain in effect.
Fork PRs may require a maintainer to approve the Actions run under GitHub's policy.

Codex's contribution-review role is defined in [AGENTS.md](AGENTS.md). It focuses
on scientific consistency, compatibility, and consequential issues CI cannot
establish. A maintainer or domain expert makes the final scientific judgment.

### Maintainer setup in GitHub and Codex

After this workflow is merged into the default branch:

1. Enable GitHub Actions for the repository if disabled. Confirm both workflow
   jobs run on a representative PR.
2. Configure a branch ruleset/protection rule for `main` requiring a pull request,
   at least one approving review, **Require review from Code Owners**, and successful **Validate schemas**
   and **Generate catalog** status checks. Select the checks from an actual run.
   Dismiss stale approvals when new commits are pushed, restrict who can update
   `main` to maintainers, and apply protections to administrators where supported.
   Keep auto-merge disabled for this process. These settings are configured in
   GitHub; the workflow and `AGENTS.md` do not enforce branch permissions themselves.
3. Connect this repository to Codex and enable code review and automatic review
   in [Codex settings](https://chatgpt.com/settings/code-review), including the
   desired personal review triggers. Alternatively, request a review with
   `@codex review` on a PR. Follow the
   [Codex GitHub review setup](https://learn.chatgpt.com/docs/third-party/github).
   Adding `AGENTS.md` supplies guidance; it does not activate the integration.

The current maintainer is Jennifer D'Souza (`@jd-coderepos`), who is assigned all
repository paths in `.github/CODEOWNERS`. This file must be merged into `main`
before Code Owner approval can enforce her review. Merge the initial setup PR
and confirm its CI checks before activating the ruleset; keep any staged ruleset
disabled until then.

GitHub does not allow PR authors to approve their own pull requests. As the sole
Code Owner, `@jd-coderepos` can approve contributors' PRs, but PRs authored under
that account need an additional designated Code Owner/reviewer or a separately
agreed exception. Do not silently add an admin bypass to get around this rule.

Passing CI or receiving a Codex review does not authorize merging. A maintainer
reviews the generated site, scientific scope, evidence, and compatibility before
approving and merging the PR.
