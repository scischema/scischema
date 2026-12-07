# Contributing to SciSchema

Add a scientific process schema or improve an existing one. You edit the source
files; the bot prepares versions and website pages. A human maintainer approves
and merges the release.

## 1. Edit the schema

Fork this repository and create a branch. You can edit on GitHub or locally.

Add or update a JSON file in [auto-gen/schema-json/](auto-gen/schema-json/).
For a new schema, copy a suitable existing file to a new lowercase, hyphenated
filename, such as `my-process.json`, and replace its content.

Use JSON Schema 2020-12 with a title, description, `"type": "object"`, and nonempty
`properties`. Make descriptions, units, and required fields clear.
For new schemas, omit `version` and `$id`; for existing schemas, leave them unchanged.
Leave published files under `schemas/` unchanged.

## 2. Update the metadata

Edit [auto-gen/schema-metadata.csv](auto-gen/schema-metadata.csv). Keep its header and one row per schema.
For a new schema, copy a suitable row and update its filename, process name, domain,
slug, and description. Leave `version` empty and `orkg_url` empty unless you have
an HTTPS ORKG template URL. Quote values containing commas or quotes.

For an existing schema, update its row as needed but keep its filename and domain/slug.

## 3. Open a pull request

Open a PR targeting `main` containing your source JSON and metadata changes.
Describe the change, provide scientific references, and explain any changes to
accepted data, units, or field meaning. Keep code or documentation changes in a separate PR.

You do not need to choose version numbers, generate pages, or open an issue first.
If an issue already exists, mention its number in your PR description.

## 4. Respond to feedback

The bot opens a separate **prepared release PR** in the [PR list](https://github.com/scischema/scischema/pulls)
with calculated versions and generated pages. Make corrections in your original
PR; the bot refreshes the prepared PR. A maintainer reviews and merges that prepared
PR after its checks pass. Codex may provide feedback; the human makes the final decision.

Version or generated-file failures on the original PR can be expected: the bot
finalizes those files in the prepared PR. If no prepared PR appears or preparation
fails, ask in your PR.

## Need help?

- [Schema format and optional local checks](docs/schema-release-guide.md)
- [Propose a new schema](https://github.com/scischema/scischema/issues/new?template=new-schema.yml)
- [Report a schema problem](https://github.com/scischema/scischema/issues/new?template=schema-problem.yml)
- For code or documentation changes, open a normal PR; release preparation does not apply.

Issues are optional discussions. Submitting a form does not start the release bot or create a PR.

Contributions use [CC BY 4.0](LICENSE), unless otherwise noted.
