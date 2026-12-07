"""Prepare/check versions and generated files against a fixed merged Git baseline."""

import argparse
from contextlib import contextmanager
import csv
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from jsonschema import Draft202012Validator, SchemaError

import generate_schema_pages as generator
from schema_versioning import canonical, classify, increment


METADATA = "auto-gen/schema-metadata.csv"
SOURCE_PREFIX = "auto-gen/schema-json/"


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True).stdout


def snapshot(root, ref):
    sha = git(root, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").decode().strip()
    names = git(root, "ls-tree", "-r", "--name-only", "-z", sha, "--",
                SOURCE_PREFIX, METADATA, "schemas/").decode().split("\0")
    return sha, {name: git(root, "show", f"{sha}:{name}") for name in names if name}


def parse_schema(raw):
    schema = json.loads(raw.decode("utf-8"), object_pairs_hook=generator.unique_json_object,
                        parse_constant=generator.reject_json_constant, parse_float=generator.finite_json_float)
    if not isinstance(schema, dict) or schema.get("$schema") != generator.SCHEMA_DRAFT:
        raise ValueError(f"Process schema must declare {generator.SCHEMA_DRAFT}; new standards need validator support first")
    Draft202012Validator.check_schema(schema)
    return schema


@contextmanager
def catalog_at(root):
    replacements = {
        "WEBSITE_ROOT": root, "SOURCE_DIR": root / SOURCE_PREFIX,
        "METADATA_FILE": root / METADATA, "TARGET_DIR": root / "schemas",
    }
    previous = {name: getattr(generator, name) for name in replacements}
    try:
        for name, value in replacements.items():
            setattr(generator, name, value)
        yield
    finally:
        for name, value in previous.items():
            setattr(generator, name, value)


def metadata_bytes(rows):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=generator.METADATA_COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8")


def same_text(left, right):
    return left.replace(b"\r\n", b"\n") == right.replace(b"\r\n", b"\n")


def plan_release(root, base_ref, candidate_files=None, baseline_snapshot=None):
    root = Path(root).resolve()
    sha, baseline = baseline_snapshot if baseline_snapshot is not None else snapshot(root, base_ref)
    old_rows = generator.parse_metadata(baseline[METADATA].decode("utf-8-sig"))
    inputs = candidate_files if candidate_files is not None else {
        METADATA: (root / METADATA).read_bytes(),
        **{SOURCE_PREFIX + path.name: generator.safe_path(root / SOURCE_PREFIX, path.name).read_bytes()
           for path in (root / SOURCE_PREFIX).glob("*.json")},
    }
    rows = generator.parse_metadata(inputs[METADATA].decode("utf-8-sig"), require_version=False)
    old_by_name = {row["filename"]: row for row in old_rows}
    if set(old_by_name) - {row["filename"] for row in rows}:
        raise ValueError("Automatic releases cannot remove an existing schema or metadata row")
    with catalog_at(root):
        generator.validate_published_releases(sha)
    outputs, summary, names, destinations = {}, [], set(), set()
    for row in rows:
        name = row["filename"]
        if not name.endswith(".json") or not generator.SLUG_RE.fullmatch(name[:-5]):
            raise ValueError(f"Unsafe source filename: {name}")
        for key in ("domain_slug", "slug"):
            if not generator.SLUG_RE.fullmatch(row[key]):
                raise ValueError(f"Invalid {key}: {row[key]}")
        destination = (row["domain_slug"], row["slug"])
        if name in names or destination in destinations:
            raise ValueError("Duplicate filename or destination in metadata")
        names.add(name)
        destinations.add(destination)
        path = SOURCE_PREFIX + name
        schema = parse_schema(inputs[path])
        old_row = old_by_name.get(name)
        if old_row:
            if destination != (old_row["domain_slug"], old_row["slug"]):
                raise ValueError(f"{name}: moving a published schema needs a separate migration")
            old_schema = parse_schema(baseline[path])
            generator.validate_version(old_row["version"])
            decision = classify(old_schema, schema)
            version = increment(old_row["version"], decision["bump"])
        else:
            decision = {"bump": "new", "reasons": ["First release of a new process schema"]}
            version = "1.0.0"
        row["version"] = version
        schema["version"] = version
        schema["$id"] = (
            f"https://scischema.org/schemas/{row['domain_slug']}/{row['slug']}/"
            f"{version}/master-schema.json"
        )
        outputs[path] = (baseline[path] if old_row and decision["bump"] == "none" else
                         (json.dumps(schema, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        if decision["bump"] != "none" or (old_row and row != old_row):
            summary.append({"filename": name, "previous": old_row["version"] if old_row else None,
                            "version": version, **decision})
    if {path[len(SOURCE_PREFIX):] for path in inputs if path.startswith(SOURCE_PREFIX)} != names:
        raise ValueError("Every source schema needs exactly one metadata row")
    outputs[METADATA] = baseline[METADATA] if rows == old_rows else metadata_bytes(rows)

    # Validate and render everything in isolation before touching the contributor's files.
    with tempfile.TemporaryDirectory() as temp:
        staging = Path(temp)
        for path, raw in {**{p: raw for p, raw in baseline.items() if p.startswith("schemas/")}, **outputs}.items():
            target = staging / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
        (staging / "schemas").mkdir(exist_ok=True)
        with catalog_at(staging):
            metadata, schemas = generator.validate_inputs()
            outputs.update({str(path.relative_to(staging)).replace("\\", "/"): raw
                            for path, raw in generator.expected_outputs(metadata, schemas).items()})
    if candidate_files is None:
        # A fabricated historical download must not become an immutable release
        # merely because it was committed alongside a correctly prepared schema.
        for path in (root / "schemas").rglob("master-schema.json"):
            relative = path.relative_to(root).as_posix()
            parts = relative.split("/")
            if (len(parts) == 5 and generator.VERSION_RE.fullmatch(parts[3])
                    and relative not in baseline and relative not in outputs):
                raise ValueError(f"Unplanned versioned release: {relative}; keep only releases calculated from the baseline")
    return {"base_sha": sha, "outputs": outputs, "summary": summary, "baseline": baseline}


def summary_markdown(plan):
    lines = ["## Automatic schema version decisions", "",
             "Versions are calculated against merged releases; uncertain compatibility receives a major bump.", ""]
    if not plan["summary"]:
        lines.append("No schema release or metadata change is needed.")
    for change in plan["summary"]:
        lines.append(f"- **{change['filename']}**: {change['previous'] or 'new'} → **{change['version']}** ({change['bump']})")
        # JSON encoding keeps contributor-controlled text from becoming mentions, HTML or workflow commands.
        reasons = json.dumps(change["reasons"], ensure_ascii=True).replace("<", "\\u003c").replace("@", "\\u0040").replace("`", "\\u0060")
        lines.append(f"  Reasons: `{reasons[:4000]}`")
    lines.extend(["", "A human maintainer reviews scientific meaning, approves, and merges. No automatic merging."])
    return "\n".join(lines) + "\n"


def apply_plan(root, plan):
    changed = []
    for relative, raw in plan["outputs"].items():
        path = generator.safe_path(Path(root).resolve(), relative)
        if not path.is_file() or not same_text(path.read_bytes(), raw):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            changed.append(relative)
    return changed


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-ref", required=True, help="Merged Git baseline, normally origin/main")
    parser.add_argument("--check", action="store_true", help="Check the calculated release without writing")
    args = parser.parse_args(argv)
    try:
        root = Path(__file__).resolve().parent.parent
        plan = plan_release(root, args.base_ref)
        stale = [p for p, raw in plan["outputs"].items()
                 if not (root / p).is_file() or not same_text((root / p).read_bytes(), raw)]
        print(summary_markdown(plan))
        if args.check and stale:
            raise ValueError("Automatic release preparation required: " + ", ".join(stale))
        if not args.check:
            apply_plan(root, plan)
        return 0
    except (ValueError, KeyError, OSError, csv.Error, SchemaError, subprocess.CalledProcessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
