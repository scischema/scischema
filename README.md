<p align="center">
  <img src="assets/logo.png" alt="SciSchema logo" width="180">
</p>

<h1 align="center">SciSchema.org</h1>

<p align="center">
  <a href="https://scischema.org">
    <img src="https://img.shields.io/badge/Website-scischema.org-red">
  </a>
  <a href="https://creativecommons.org/licenses/by/4.0/">
    <img src="https://img.shields.io/badge/License-CC_BY_4.0-lightgrey.svg" alt="License: CC BY 4.0">
  </a>
</p>

This repository contains:

* JSON Schema representations of scientific processes.
* Metadata and auto-generation scripts used to build the schema catalog.
* Source files for the SciSchema.org website.

🌐 Website: https://scischema.org


## Files Relevant for Schema Contributions

```text
auto-gen/
    schema-json/
    schema-metadata.csv
    generate_schema_pages.py

schemas/
    <domain>/<schema>/
        index.html
        master-schema.json
```

## Contributing

SciSchema is a community-driven collection of machine-readable scientific process schemas. Contributions from researchers and domain experts are welcome.

Follow the [short contribution guide](CONTRIBUTING.md): edit a schema and its metadata, then open a pull request. Automation prepares the release; a human maintainer reviews and merges it.

## ⚖️ License

Unless otherwise noted, the schemas and documentation in this repository are licensed under the [Creative Commons Attribution 4.0 International License (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/). See [LICENSE](LICENSE) for the full text.

You may share and adapt this material, including for commercial purposes, provided that you give appropriate credit, link to the license, and indicate if changes were made.
