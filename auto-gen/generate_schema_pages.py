import argparse
import csv
from decimal import Decimal, InvalidOperation
import io
import json
import math
import re
import subprocess
import sys
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator, SchemaError


SCRIPT_DIR = Path(__file__).resolve().parent
WEBSITE_ROOT = SCRIPT_DIR.parent

SOURCE_DIR = SCRIPT_DIR / "schema-json"
METADATA_FILE = SCRIPT_DIR / "schema-metadata.csv"
TARGET_DIR = WEBSITE_ROOT / "schemas"

VERSION_RE = re.compile(
    r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-((?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
    r"(?:\.(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*))*))?"
)
SLUG_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
METADATA_COLUMNS = (
    "filename", "process_name", "domain_slug", "domain_name", "slug",
    "orkg_url", "description", "version",
)
SCHEMA_DRAFT = "https://json-schema.org/draft/2020-12/schema"


def slugify(text: str) -> str:
    text = text.lower()
    text = text.replace("&", "and")
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-")


def prop_type(prop: dict | bool) -> str:
    if isinstance(prop, bool):
        return "Any" if prop else "Never"
    if "$ref" in prop:
        return "Object"

    value = prop.get("type", "Object")

    if isinstance(value, list):
        return " or ".join(v.title() for v in value)

    return str(value).title()


def table_rows(schema: dict) -> str:
    required = set(schema.get("required", []))
    rows = []

    for name, prop in schema.get("properties", {}).items():
        rows.append(f"""          <tr>
            <td>{escape(name)}</td>
            <td>{escape(prop_type(prop))}</td>
            <td>{escape(prop.get("description", "")) if isinstance(prop, dict) else ""}</td>
            <td>{"Yes" if name in required else "No"}</td>
          </tr>""")

    return "\n".join(rows)


def parse_metadata(text: str, require_version: bool = True) -> list[dict]:
    with io.StringIO(text.lstrip("\ufeff"), newline="") as f:
        reader = csv.DictReader(f, strict=True)
        if (reader.fieldnames is None
                or len(reader.fieldnames) != len(METADATA_COLUMNS)
                or set(reader.fieldnames) != set(METADATA_COLUMNS)):
            raise ValueError(f"CSV header must contain exactly: {','.join(METADATA_COLUMNS)}")
        metadata = []
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"CSV line {reader.line_num}: wrong number of columns")
            row = {key: value.strip() for key, value in row.items()}
            for key in METADATA_COLUMNS:
                if key != "orkg_url" and (key != "version" or require_version) and not row[key]:
                    raise ValueError(f"CSV line {reader.line_num}: {key} is required")
            metadata.append(row)
        if not metadata:
            raise ValueError("Metadata must contain at least one schema")
        return metadata


def load_metadata() -> list[dict]:
    return parse_metadata(METADATA_FILE.read_text(encoding="utf-8-sig"))


def validate_version(version: str) -> str:
    """Return a safe semantic version suitable for use as a directory name."""
    version = version.strip()
    if not VERSION_RE.fullmatch(version):
        raise ValueError(
            f"Invalid version {version!r}; expected SemVer such as 1.0.0 or 1.1.0-rc.1"
        )
    return version


def version_sort_key(version: str) -> tuple:
    core, _, prerelease = version.partition("-")
    major, minor, patch = (int(part) for part in core.split("."))
    identifiers = tuple(
        (0, int(part)) if part.isdigit() else (1, part)
        for part in prerelease.split(".")
    ) if prerelease else ()
    return major, minor, patch, not prerelease, identifiers


def published_versions(out_dir: Path) -> list[str]:
    """Return immutable versions already present for a schema, newest first."""
    versions = [
        path.name
        for path in out_dir.iterdir()
        if path.is_dir()
        and VERSION_RE.fullmatch(path.name)
        and (path / "master-schema.json").is_file()
    ]
    return sorted(versions, key=version_sort_key, reverse=True)


def schema_download_html(
    domain_slug: str,
    slug: str,
    current_version: str,
    versions: list[str],
) -> str:
    base_url = f"/schemas/{domain_slug}/{slug}"
    rows = [f'''          <li>
            <a href="{escape(base_url)}/master-schema.json">Latest version ({escape(current_version)})</a>
            <span> &mdash; JSON Schema representation</span>
          </li>''']
    rows.extend(
        f'''          <li>
            <a href="{escape(base_url)}/{escape(version)}/master-schema.json">Version {escape(version)}</a>
            <span> &mdash; immutable JSON Schema release</span>
          </li>'''
        for version in versions
    )
    return "\n".join(rows)


def orkg_html(orkg_url: str) -> str:
    if orkg_url.strip():
        return f"""          <li>
            <a href="{escape(orkg_url.strip())}">View template in ORKG</a>
            <span> — ORKG template / SHACL representation</span>
          </li>"""

    return """          <li>
            <span>ORKG template / SHACL representation — forthcoming</span>
          </li>"""


def update_existing_orkg_link(index_path: Path, orkg_url: str) -> None:
    """Update only the ORKG template/SHACL block in an existing schema page."""
    if not orkg_url.strip():
        print(f"SKIPPED ORKG update, no ORKG URL provided: {index_path}")
        return

    html = index_path.read_text(encoding="utf-8")
    new_block = orkg_html(orkg_url)

    pattern = re.compile(
        r"""          <li>\s*
\s*(?:<a href="[^"]*">View template in ORKG</a>\s*
\s*<span> — ORKG template / SHACL representation</span>|<span>ORKG template / SHACL representation — forthcoming</span>)\s*
\s*</li>""",
        re.MULTILINE,
    )

    updated_html, count = pattern.subn(new_block, html, count=1)

    if count:
        index_path.write_text(updated_html, encoding="utf-8")
        print(f"UPDATED ORKG link: {index_path}")
    else:
        print(f"WARNING: Could not find ORKG block to update: {index_path}")


def generate_html(
    process_name,
    domain_name,
    domain_slug,
    slug,
    version,
    versions,
    schema_title,
    description,
    rows,
    orkg_url,
):
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>SciSchema — {escape(process_name)}</title>
  <meta name="viewport" content="width=device-width, initial-scale=1">

  <link rel="icon" type="image/png" href="/assets/logo.png">
  <link rel="stylesheet" href="/style.css">
</head>

<body>
  <header>
    <a class="logo" href="/">
      <img src="/assets/logo.png" alt="SciSchema Logo">
      <span>SciSchema</span>
    </a>
    <nav>
      <a href="/docs/">Docs</a>
      <a href="/schemas/">Schemas</a>
      <a href="/about/">About</a>
      <a href="https://github.com/scischema">GitHub</a>
    </nav>
  </header>

  <main class="schema-page">
    <p class="schema-breadcrumb">
      <a href="/schemas/">Schemas</a> ›
      {escape(domain_name)} ›
      {escape(process_name)}
    </p>

    <section class="schema-hero">
      <h1>{escape(process_name)}</h1>
      <p class="schema-subtitle">A SciSchema.org Process Schema</p>

      <p class="schema-meta">
        Domain: {escape(domain_name)}<br>
        Schema: {escape(schema_title)}<br>
        Current version: {escape(version)}
      </p>

      <p class="schema-description">
        {escape(description)}
      </p>
    </section>

    <section class="schema-section">
      <h2>Properties from {escape(process_name)}</h2>

      <p class="schema-description">
        The table below lists the top-level properties of this master schema.
        Each property may contain more detailed nested fields in the JSON Schema representation.
      </p>

      <table class="schema-table">
        <thead>
          <tr>
            <th>Property</th>
            <th>Expected Type</th>
            <th>Description</th>
            <th>Required</th>
          </tr>
        </thead>
        <tbody>
{rows}
        </tbody>
      </table>

      <div class="schema-download">
        <h2>Machine-readable schema representations</h2>

        <p>
          This schema is available in two machine-readable representations:
          as an ORKG template, which can be exported as SHACL, and as a JSON Schema
          document for download and reuse.
        </p>

        <ul>
{orkg_html(orkg_url)}
{schema_download_html(domain_slug, slug, version, versions)}
        </ul>
      </div>
    </section>
  </main>

  <footer>
    <a rel="license" href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>
    <span>•</span>
    <span>SciSchema</span>
    <span>•</span>
    <span>V0.1.0</span>
    <span>|</span>
    <span>2026-06-04</span>
  </footer>
</body>
</html>
"""


def generate_schema_index(metadata: list[dict]) -> str:
    domains: dict[str, dict] = {}

    for item in metadata:
        process_name = item["process_name"].strip()
        domain_slug = item["domain_slug"].strip()
        domain_name = item["domain_name"].strip()
        slug = item["slug"].strip() or slugify(process_name)

        if not process_name or not domain_slug or not domain_name:
            continue

        if domain_slug not in domains:
            domains[domain_slug] = {"name": domain_name, "schemas": []}

        schema_url = f"/schemas/{domain_slug}/{slug}/"

        if not any(schema["url"] == schema_url for schema in domains[domain_slug]["schemas"]):
            domains[domain_slug]["schemas"].append({
                "name": process_name,
                "url": schema_url
            })

    domain_sections = []

    for domain_slug, domain in domains.items():
        items = "\n".join(
            f'      <li><a href="{escape(schema["url"])}">{escape(schema["name"])}</a></li>'
            for schema in domain["schemas"]
        )

        domain_sections.append(f"""    <h2 id="{escape(domain_slug)}">{escape(domain["name"])}</h2>
    <ul>
{items}
    </ul>""")

    sections_html = "\n\n".join(domain_sections)

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>SciSchema — Scientific Process Schemas</title>
  <meta name="viewport" content="width=device-width, initial-scale=1">

  <link rel="icon" type="image/png" href="/assets/logo.png">
  <link rel="stylesheet" href="/style.css">
</head>
<body>
  <header>
    <a class="logo" href="/">
      <img src="/assets/logo.png" alt="SciSchema Logo">
      <span>SciSchema</span>
    </a>
    <nav>
      <a href="/docs/">Docs</a>
      <a href="/schemas/">Schemas</a>
      <a href="/about/">About</a>
      <a href="https://github.com/scischema">GitHub</a>
    </nav>
  </header>

  <main>
    <h1>Schemas</h1>

    <h2>Organization of SciSchemas</h2>

    <p>
      SciSchema schemas describe scientific process types, each associated with a set
      of structured properties. The schemas are organized by scientific domain.
    </p>

    <p>
      Browse the current schema collection below.
    </p>

{sections_html}
  </main>

  <footer>
    <a rel="license" href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>
    <span>•</span>
    <span>SciSchema</span>
    <span>•</span>
    <span>V0.1.0</span>
    <span>|</span>
    <span>2026-06-04</span>
  </footer>
</body>
</html>
"""


def safe_path(root: Path, *parts: str) -> Path:
    """Reject symlinks and paths that could redirect generated files."""
    path = root.joinpath(*parts)
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"Path escapes {root}: {path}")
    for parent in (path, *path.parents):
        if parent.is_symlink():
            raise ValueError(f"Symlinks are not supported: {path}")
        if parent == root:
            break
    return path


def unique_json_object(pairs: list[tuple]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def reject_json_constant(value: str) -> None:
    raise ValueError(f"Invalid JSON constant: {value}")


def finite_json_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"JSON number exceeds the supported finite range: {value}")
    try:
        # Compare decimal values of the input token and the token that Python's
        # JSON encoder will emit. Binary representation alone is not the test:
        # ordinary values such as 0.1 round-trip correctly, but a precise large
        # constant or a tiny nonzero bound must not be silently rounded away.
        exact = Decimal(value)
        serialized = Decimal(repr(number))
    except InvalidOperation as error:
        raise ValueError(f"Unsupported JSON number: {value}") from error
    if exact != serialized:
        raise ValueError(f"JSON number cannot round-trip without precision loss: {value}")
    return number


def validate_inputs() -> tuple[list[dict], list[dict]]:
    """Preflight the whole catalog before generating any files."""
    metadata = load_metadata()
    schemas = []
    filenames = set()
    destinations = set()
    domains = {}

    for item in metadata:
        filename = item["filename"]
        try:
            if not filename.endswith(".json") or not SLUG_RE.fullmatch(filename[:-5]):
                raise ValueError("filename must be a lowercase hyphenated name ending in .json")
            for key in ("domain_slug", "slug"):
                if not SLUG_RE.fullmatch(item[key]):
                    raise ValueError(f"{key} must contain lowercase letters, digits and single hyphens")
            destination = (item["domain_slug"], item["slug"])
            if filename in filenames or destination in destinations:
                raise ValueError("Duplicate filename or domain/slug destination in metadata")
            filenames.add(filename)
            destinations.add(destination)
            domain_name = domains.setdefault(item["domain_slug"], item["domain_name"])
            if domain_name != item["domain_name"]:
                raise ValueError("domain_name must be consistent for a domain_slug")
            if item["orkg_url"]:
                url = urlsplit(item["orkg_url"])
                if (url.scheme != "https" or url.hostname != "orkg.org"
                        or url.username or url.password or url.port
                        or any(char.isspace() for char in item["orkg_url"])):
                    raise ValueError("orkg_url must be an HTTPS URL on orkg.org, or empty")

            version = validate_version(item["version"])
            source_json = safe_path(SOURCE_DIR, filename)
            schema = json.loads(
                source_json.read_text(encoding="utf-8"),
                object_pairs_hook=unique_json_object,
                parse_constant=reject_json_constant,
                parse_float=finite_json_float,
            )
            if not isinstance(schema, dict) or schema.get("$schema") != SCHEMA_DRAFT:
                raise ValueError(f"Schema must be an object declaring $schema: {SCHEMA_DRAFT}")
            Draft202012Validator.check_schema(schema)
            if schema.get("type") != "object" or not schema.get("properties"):
                raise ValueError("Process schemas must have type object and nonempty top-level properties")
            for key in ("title", "description"):
                if not isinstance(schema.get(key), str) or not schema[key].strip():
                    raise ValueError(f"Schema {key} must be a nonempty string")
            if schema.get("version") != version:
                raise ValueError(f"Version mismatch: CSV={version!r}, JSON={schema.get('version')!r}")
            expected_id = (
                f"https://scischema.org/schemas/{item['domain_slug']}/{item['slug']}/"
                f"{version}/master-schema.json"
            )
            if schema.get("$id") != expected_id:
                raise ValueError(f"$id must be {expected_id}")

            out_dir = safe_path(TARGET_DIR, *destination)
            release_path = safe_path(out_dir, version, "master-schema.json")
            if release_path.exists() and release_path.read_bytes() != source_json.read_bytes():
                raise ValueError(f"Refusing to overwrite immutable release {version}; increase the version")
            versions = published_versions(out_dir) if out_dir.exists() else []
            if versions and version_sort_key(version) < version_sort_key(versions[0]):
                raise ValueError(f"Current version cannot go backwards from {versions[0]} to {version}")
            schemas.append(schema)
        except (ValueError, OSError, SchemaError) as error:
            raise ValueError(f"{filename}: {error}") from error

    unlisted = {path.name for path in SOURCE_DIR.glob("*.json")} - filenames
    if unlisted:
        raise ValueError(f"Source schemas missing metadata: {', '.join(sorted(unlisted))}")
    return metadata, schemas


def validate_published_releases(base_ref: str) -> None:
    """Also detect edits/deletions when source and release are changed together."""
    base = subprocess.run(
        ["git", "rev-parse", "--verify", "--end-of-options", f"{base_ref}^{{commit}}"],
        cwd=WEBSITE_ROOT, check=True, capture_output=True, text=True,
    ).stdout.strip()
    changed = subprocess.run(
        ["git", "diff", "--name-only", "--no-renames", "--diff-filter=MDT", "-z",
         base, "--", "schemas/"],
        cwd=WEBSITE_ROOT, check=True, capture_output=True, text=True,
    ).stdout.split("\0")
    for path in filter(None, changed):
        parts = path.split("/")
        if (len(parts) == 5 and VERSION_RE.fullmatch(parts[3])
                and parts[4] == "master-schema.json"):
            raise ValueError(f"Published release changed or removed relative to {base_ref}: {path}")


def expected_outputs(metadata: list[dict], schemas: list[dict]) -> dict[Path, bytes]:
    outputs = {TARGET_DIR / "index.html": generate_schema_index(metadata).encode("utf-8")}
    for item, schema in zip(metadata, schemas):
        out_dir = TARGET_DIR / item["domain_slug"] / item["slug"]
        version = item["version"]
        versions = published_versions(out_dir) if out_dir.exists() else []
        versions = sorted(set(versions) | {version}, key=version_sort_key, reverse=True)
        source = (SOURCE_DIR / item["filename"]).read_bytes()
        outputs[out_dir / "master-schema.json"] = source
        outputs[out_dir / version / "master-schema.json"] = source
        html = generate_html(
            process_name=item["process_name"], domain_name=item["domain_name"],
            domain_slug=item["domain_slug"], slug=item["slug"], version=version,
            versions=versions, schema_title=schema["title"], description=item["description"],
            rows=table_rows(schema), orkg_url=item["orkg_url"],
        )
        outputs[out_dir / "index.html"] = html.encode("utf-8")
    for path in outputs:
        safe_path(TARGET_DIR, str(path.relative_to(TARGET_DIR)))
    return outputs


def output_matches(path: Path, content: bytes) -> bool:
    if not path.is_file():
        return False
    existing = path.read_bytes()
    if path.suffix == ".html":
        # Git may check HTML out with CRLF on Windows. Releases remain byte-exact.
        existing = existing.replace(b"\r\n", b"\n")
    return existing == content


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate and generate the SciSchema catalog.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--validate-only", action="store_true", help="Validate inputs without writing files")
    mode.add_argument("--check", action="store_true", help="Fail if generated files are missing or stale; write nothing")
    parser.add_argument("--base-ref", help="Reject changes to releases published at this Git commit/ref")
    args = parser.parse_args(argv)
    try:
        metadata, schemas = validate_inputs()
        if args.base_ref:
            validate_published_releases(args.base_ref)
        # Rendering is part of preflight, so input errors never leave a partial catalog.
        outputs = expected_outputs(metadata, schemas)
        if args.validate_only:
            print(f"Validated {len(schemas)} schemas and metadata rows.")
            return 0
        stale = [path for path, content in outputs.items() if not output_matches(path, content)]
        if args.check:
            if stale:
                for path in stale:
                    print(f"STALE OR MISSING: {path.relative_to(WEBSITE_ROOT)}", file=sys.stderr)
                raise ValueError("Run python auto-gen/generate_schema_pages.py and commit the generated files")
            print(f"All {len(outputs)} generated files are current.")
            return 0
        for path in stale:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(outputs[path])
            print(f"UPDATED: {path.relative_to(WEBSITE_ROOT)}")
        print(f"Generated {len(schemas)} schemas; updated {len(stale)} files.")
        return 0
    except (ValueError, OSError, csv.Error, subprocess.CalledProcessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
