# Schema releases: maintainer and advanced reference

Start with the [short contribution guide](../CONTRIBUTING.md). This reference covers
schema format, local checks, versioning policy, automation recovery, and repository setup.

## Issues, templates, and automation triggers

An issue is an optional discussion. There is no workflow triggered by issue creation,
and opening a PR does not create an issue. The PR template only supplies prompts
for its description. Reference an existing issue number manually when relevant.

- **Schema CI** runs when a PR opens, reopens, or receives commits, on pushes to
  `main`, and on manual dispatch.
- **Prepare schema release PR** reconciles contributions on PR lifecycle updates
  (including readiness, draft status, target changes, and closure), pushes to
  `main`, and manual dispatch. Eligible schema-only PRs produce a separate prepared PR.
- **Codex review** follows the repository/personal automatic review settings or an
  explicit `@codex review` request on a PR. These settings are separate from Actions.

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
- Let the release bot set `version` and the versioned `$id`. For an existing schema,
  leave these fields as they are; for a new schema they may be omitted.

Add exactly one row per source file to `auto-gen/schema-metadata.csv`. Preserve
the existing header and column order:

```csv
filename,process_name,domain_slug,domain_name,slug,orkg_url,description,version
pcr.json,PCR,biology,Biology & Biotechnology,pcr,https://orkg.org/templates/R1640868,Polymerase Chain Reaction amplifies DNA.,
```

All fields are required except `orkg_url` and the bot-managed `version`, which may
be empty in an input contribution. Keep the `version` column in the CSV header.
Use an actual HTTPS
URL on `orkg.org` when a template is available; leave the field empty otherwise.
Quote CSV values containing commas or quotes. Reuse an existing domain's slug and
name where appropriate. Domain slugs and schema slugs use lowercase letters,
digits, and single hyphens between words. Filenames and domain/slug pairs must be
unique, and all source JSON files must have metadata rows.

## Update an existing schema

Published files at `schemas/<domain_slug>/<slug>/<version>/master-schema.json`
are immutable. Do not edit, remove, or rename an existing release. Edit only the
source JSON and metadata. The release bot calculates the number, updates `$id`,
preserves previous releases, and generates the current downloads and pages.

## Automatic versioning protocol

Each process schema has its own `major.minor.patch` version. The baseline is the
latest merged release, never a number typed into the contribution or a previous
unmerged bot commit. The first release is `1.0.0`. Lower components reset when a
higher component increases (for example `1.2.3` becomes `2.0.0` for a major change).

| Change | Automated decision |
| --- | --- |
| Formatting, key order, or root release bookkeeping only | No release; preserve the published source bytes |
| Presentation annotations (`title`, `$comment`, `examples`) or description whitespace only, without schema references | Patch |
| A supported simple change proven to continue accepting old valid data | Minor |
| Breaking change or compatibility not established | Major |
| Substantive description, units/meaning, unknown keyword, or dialect change | Major, with an explanation |

Supported minor cases include relaxing numeric/length/count bounds, removing
required fields, expanding enums or types, and adding an optional property to a
previously closed simple object. An optional property in an open object can
constrain previously accepted data and therefore receives a major bump.
Bound comparisons use the exact decimal values written to JSON, including when
one bound uses integer notation and another uses decimal or exponent notation.

Validation changes involving references, composition, conditional/evaluation rules,
or other unhandled behavior use the **conservative major-version fallback**.
Schemas containing `$ref`, `$dynamicRef`, or `$recursiveRef` also use that fallback
for annotation-only edits: a reference can target a schema-valued object inside
an `examples` annotation. The classifier does not resolve the full reference graph
to establish safety. Unchanged content still requires no release.
Description edits beyond whitespace also use that fallback because code cannot
establish that a scientific meaning or unit stayed the same. A harmless prose typo
can therefore receive a major version; this is intentional rather than a claim
that the change was proved incompatible. Codex and the maintainer still review
scientific meaning. No automated classifier can establish every domain meaning.

Catalog-only metadata edits do not increment the schema version. Published schema
bytes are preserved. Automatic preparation does not support deleting/renaming a
published schema, changing its domain/slug, or using a prerelease baseline; those
need a separately reviewed migration. A new JSON Schema standard must first be
supported by the validator and tests; version calculation does not enable it.

## Submit schema inputs and review the prepared PR

Open a **schema-only input PR** containing changes to
`auto-gen/schema-json/*.json` and/or `auto-gen/schema-metadata.csv`. Generated
output may be omitted. Keep code, workflows, and unrelated documentation in a
separate PR. Mixed contributions are rejected by automatic preparation.

After the preparation workflow is installed on `main`, it automatically:

1. Reads source JSON and CSV as data using trusted code from `main`. It never
   checks out or executes contributor code in the workflow that has write access.
2. Compares against merged releases, calculates versions and explains the decisions,
   updates metadata/IDs, validates everything, and regenerates the catalog.
3. Creates or refreshes `codex/schema-release/pr-<input-number>` and opens a
   **prepared PR authored by `github-actions[bot]`**. This separate identity lets
   `@jd-coderepos` approve the prepared PR even when she authored the input PR.
4. Explicitly dispatches Schema CI on the prepared branch using the GitHub token.
   No personal access token or OpenAI API key is required. GitHub may also show an
   approval prompt for the duplicate PR-triggered workflow; the dispatched run
   provides the required checks for the same commit.

The original input PR may fail the version/freshness checks. Review and merge the
linked **prepared PR**, whose checks must pass. Edit the original input PR for
corrections; the bot refreshes its prepared branch. Repeated preparation does not
increment the number again. Updates to `main` refresh open contributions; conflicts
with another merged change stop preparation rather than silently reverting it.
Review decisions appear in the prepared PR body and links appear in the workflow
summary. Closing an input PR, making it a draft, or retargeting it away from
`main` closes its unmerged prepared PR. Withdrawing all schema JSON/CSV changes
also closes that prepared PR, even if the input PR stays open with unrelated
changes. Every preparation run reconciles all open contributions and bot-owned
prepared PRs against the current source state. It does not depend on receiving
each individual event: GitHub's shared concurrency queue can replace a pending
run even with `cancel-in-progress: false`. Draft/base changes and full reversions
trigger reconciliation without a path filter. The bot rechecks source state
during publication and closes obsolete prepared PRs before rebuilding them.
Merging a prepared PR closes its input PR if no newer input commits have
appeared; subsequent runs also recover this closure if the merge event was
superseded. The bot never
approves, merges, enables auto-merge, or bypasses the maintainer rule.
Its API client also rejects review/approval, merge, auto-merge, and unlisted write
operations before making a network request. This is an application guard, not a
separate GitHub credential permission: GitHub bundles PR creation and approval
under the same write capability. Required Code Owner review remains the independent
GitHub enforcement that only the maintainer's approval satisfies the merge rule.

For a retry, run **Prepare schema release PR** in Actions. The optional input PR
number includes that PR explicitly; all runs also reconcile other contributions
so their withdrawals cannot be missed. If an API/network
failure leaves a branch without its corresponding bot PR, preparation refuses to
overwrite that orphan; a maintainer should inspect/remove that unmerged preparation
branch before retrying. Do not edit bot-owned preparation branches directly.
Network failures while inspecting one source trigger an independent attempt to
close its prepared PR and do not stop reconciliation of other contributions.
This also applies to the explicitly requested PR on a manual retry.
The run reports failures, including failed cleanup attempts; inspect and retry
the run when connectivity returns. A cleanup request can itself fail during an
outage, so its successful completion must not be assumed.

## Validate and generate

From the repository root:

```bash
python -m unittest discover -s auto-gen/tests -v
python auto-gen/prepare_schema_release.py --base-ref origin/main
python auto-gen/generate_schema_pages.py --validate-only
python auto-gen/generate_schema_pages.py
python auto-gen/generate_schema_pages.py --check
```

The first command after tests is the local equivalent of the bot's preparation.
Fetch `origin/main` first. The ordinary generator deliberately requires finalized
versions and IDs; it will reject unfinished input contributions. To verify the
calculated release without writing, run:

```bash
python auto-gen/prepare_schema_release.py --base-ref origin/main --check
```

The generator validates all metadata and source schemas before writing output.
Invalid JSON, invalid JSON Schemas, missing files, duplicate destinations, unsafe
paths, version or `$id` mismatches, and attempts to overwrite releases fail the run
with a nonzero exit code. Duplicate JSON keys and nonstandard constants such as
`NaN` and numeric literals outside the supported finite range are rejected.
Numeric tokens must also preserve their exact decimal value when parsed and
serialized by Python's JSON implementation. Values such as `0.1` are supported;
`9007199254740993.0`, `0.10000000000000000001`, and a nonzero value that underflows
to zero are rejected with a precision-loss error before release files are written.
An integer token such as `9007199254740993` retains arbitrary integer precision.
If an existing published schema contains an unsupported number, preparation stops
for maintainer review; it never silently rewrites that historical constraint.
The release check also rejects extra versioned downloads that are neither in the
merged baseline nor calculated for this release; do not add historical versions
by hand. Automatic preparation rejects file renames, including renames from
immutable releases into generated output paths.
Validation runs offline and does not check remote URL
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
  It also checks that versions and generated output match the automatic decisions.
- **Generate catalog** rebuilds the schema pages and index. It uploads a complete
  `scischema-site-<run_id>` artifact for review, retained for seven days, then fails
  if generated files differ from those committed in the PR, including new files.
  Download the artifact from the workflow run, extract it, and serve its root with
  `python -m http.server 8000` to inspect the site.

If the generation check fails, run the generator locally and commit the output.
Schema CI generates a review artifact; it does not push commits, deploy the site,
or merge contributions. The separate **Prepare schema release PR** workflow has
scoped contents/PR write permissions and Actions permission to dispatch CI; it
creates preparation commits and PRs. Existing site publishing settings remain in effect.
Fork PRs may require a maintainer to approve the Actions run under GitHub's policy.

Codex's contribution-review role is defined in [AGENTS.md](../AGENTS.md). It focuses
on scientific consistency, compatibility, and consequential issues CI cannot
establish. A maintainer or domain expert makes the final scientific judgment.

### Maintainer setup in GitHub and Codex

When setting up or auditing repository automation:

1. Enable GitHub Actions for the repository if disabled. Confirm both workflow
   jobs run on a representative PR. Under **Settings > Actions > General > Workflow
   permissions**, enable **Allow GitHub Actions to create and approve pull requests**.
   GitHub combines creation/approval in this setting; our bot only creates PRs and
   never submits approval reviews. Organization policy must allow this setting.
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
repository paths in `.github/CODEOWNERS`. Code Owner review uses this file on
`main`. When bootstrapping a repository, merge the initial setup and confirm CI
before activating required checks and Code Owner approval.

GitHub does not allow PR authors to approve their own pull requests. As the sole
Code Owner, `@jd-coderepos` can approve contributors' PRs, but PRs authored under
that account need an additional designated Code Owner/reviewer or a separately
agreed exception. For schema changes, merge the bot-owned prepared PR instead of
the maintainer-authored input PR. Do not silently add an admin bypass to get around this rule.

Passing CI or receiving a Codex review does not authorize merging. A maintainer
reviews the generated site, scientific scope, evidence, and compatibility before
approving and merging the PR.
