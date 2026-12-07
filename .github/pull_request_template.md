<!--
Thank you for contributing to SciSchema!

SciSchema is a community-driven collection of machine-readable scientific process schemas.
Please complete the information below to help us review your contribution.
-->

# New SciSchema Schema

## Schema Information

**Schema name:**

**Domain:**

**Slug:**

**Version:** Calculated by the release bot for schema-only contributions.

**Short description:**

**ORKG template URL (if available):**

**Contributor GitHub username (@username):**

---

## Files Added or Updated

<!-- Check all that apply. -->

For schema-only input PRs, submit the source JSON/metadata and let the bot prepare
versions and generated files in a linked PR. Merge the bot-owned prepared PR.

- [ ] Added JSON Schema file to `auto-gen/schema-json/`
- [ ] Added metadata row to `auto-gen/schema-metadata.csv`
- [ ] Bot/local release preparer calculated versions and generated output (prepared PR)
- [ ] Generated `schemas/<domain_slug>/<slug>/index.html`
- [ ] Generated `schemas/<domain_slug>/<slug>/master-schema.json`
- [ ] Generated `schemas/<domain_slug>/<slug>/<version>/master-schema.json`
- [ ] Included the updated `schemas/index.html` and all generated changes
- [ ] Preserved every previously published versioned release

---

## Validation Checklist

<!-- Please confirm that the generated page and files were inspected before submitting. -->

- [ ] JSON file is valid
- [ ] Metadata row is complete
- [ ] Regression tests and `--validate-only` pass
- [ ] `python auto-gen/generate_schema_pages.py --check` passes
- [ ] Generated page displays correctly
- [ ] Latest and versioned schema download links work
- [ ] ORKG link works, if provided

## Compatibility and Scientific Review

Describe changes to accepted data, required fields, types, units, or field meaning.
Provide references for scientific claims and identify questions for domain review.

CI and Codex provide checks and review feedback. A maintainer approves scientific
content and performs the merge.

---

## Additional Notes

<!--
Provide any information that may help reviewers understand the schema.

Examples:
- Representative publications.
- Domain-specific considerations.
- Relationship to existing schemas.
-->

<!--
Reviewer Notes

Schema contributions are expected to:

- Represent a clearly defined scientific process.
- Follow the folder structure `schemas/<domain_slug>/<slug>/`.
- Produce a final `master-schema.json`.
- Render correctly on the website.
- Include an ORKG template URL when available.

Thank you for helping build an open collection of reusable scientific process schemas!
-->
