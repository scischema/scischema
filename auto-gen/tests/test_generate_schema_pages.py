import contextlib
import csv
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location(
    "generate_schema_pages", Path(__file__).resolve().parents[1] / "generate_schema_pages.py"
)
generator = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(generator)


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "auto-gen/schema-json"
        self.source.mkdir(parents=True)
        self.metadata_path = self.root / "auto-gen/schema-metadata.csv"
        self.target = self.root / "schemas"
        for name, value in {
            "WEBSITE_ROOT": self.root, "SOURCE_DIR": self.source,
            "METADATA_FILE": self.metadata_path, "TARGET_DIR": self.target,
        }.items():
            patcher = patch.object(generator, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.row = dict(zip(generator.METADATA_COLUMNS, (
            "pcr.json", "PCR", "biology", "Biology", "pcr", "",
            "A scientific process.", "1.0.0",
        )))
        self.schema = {
            "$schema": generator.SCHEMA_DRAFT,
            "$id": "https://scischema.org/schemas/biology/pcr/1.0.0/master-schema.json",
            "version": "1.0.0", "title": "PCR", "description": "A process.",
            "type": "object", "properties": {"temperature": {"type": "number"}},
        }
        self.write_inputs()

    def write_inputs(self, rows=None):
        with self.metadata_path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=generator.METADATA_COLUMNS)
            writer.writeheader()
            writer.writerows(rows if rows is not None else [self.row])
        (self.source / "pcr.json").write_text(json.dumps(self.schema), encoding="utf-8")

    def run_generator(self, *args):
        self.stdout, self.stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(self.stdout), contextlib.redirect_stderr(self.stderr):
            return generator.main(list(args))

    def release(self, version="1.0.0"):
        return self.target / "biology/pcr" / version / "master-schema.json"

    def git(self, *args):
        return subprocess.run(
            ["git", "-c", "core.autocrlf=false", "-c", "core.hooksPath=/dev/null",
             "-c", "user.name=SciSchema Tests", "-c", "user.email=test@example.invalid",
             *args], cwd=self.root, check=True, capture_output=True, text=True,
        ).stdout.strip()

    def test_validate_only_writes_nothing(self):
        self.assertEqual(self.run_generator("--validate-only"), 0)
        self.assertFalse(self.target.exists())

    def test_generation_is_complete_and_idempotent(self):
        self.assertEqual(self.run_generator(), 0)
        self.assertEqual(self.release().read_bytes(), (self.source / "pcr.json").read_bytes())
        page = self.target / "biology/pcr/index.html"
        self.assertIn("/schemas/biology/pcr/1.0.0/master-schema.json", page.read_text())
        self.assertIn("/schemas/biology/pcr/", (self.target / "index.html").read_text())
        timestamps = {path: path.stat().st_mtime_ns for path in self.target.rglob("*") if path.is_file()}
        self.assertEqual(self.run_generator(), 0)
        self.assertEqual(timestamps, {path: path.stat().st_mtime_ns for path in timestamps})
        self.assertEqual(self.run_generator("--check"), 0)

    def test_check_detects_missing_and_stale_outputs_without_writing(self):
        self.assertEqual(self.run_generator("--check"), 1)
        self.assertFalse(self.target.exists())
        self.assertEqual(self.run_generator(), 0)
        page = self.target / "biology/pcr/index.html"
        page.write_text("stale", encoding="utf-8")
        self.assertEqual(self.run_generator("--check"), 1)
        self.assertEqual(page.read_text(), "stale")
        self.assertEqual(self.run_generator(), 0)
        page.unlink()
        self.assertEqual(self.run_generator("--check"), 1)
        self.assertFalse(page.exists())

    def test_html_crlf_checkout_is_not_stale(self):
        self.assertEqual(self.run_generator(), 0)
        for path in self.target.rglob("*.html"):
            path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        self.assertEqual(self.run_generator("--check"), 0)

    def test_invalid_inputs_fail_before_any_output_is_written(self):
        cases = (
            ("missing source", lambda: (self.source / "pcr.json").unlink()),
            ("invalid JSON", lambda: (self.source / "pcr.json").write_text("{")),
            ("duplicate JSON keys", lambda: (self.source / "pcr.json").write_text('{"a":1,"a":2}')),
            ("nonstandard JSON", lambda: (self.source / "pcr.json").write_text('{"x":NaN}')),
            ("overflowing JSON number", lambda: (self.source / "pcr.json").write_text(
                json.dumps(self.schema)[:-1] + ', "maximum":1e999}')),
            ("lossy JSON number", lambda: (self.source / "pcr.json").write_text(
                json.dumps(self.schema)[:-1] + ', "const":9007199254740993.0}')),
            ("underflowing JSON number", lambda: (self.source / "pcr.json").write_text(
                json.dumps(self.schema)[:-1] + ', "minimum":1e-999}')),
            ("missing metadata", lambda: (self.source / "unlisted.json").write_text("{}")),
        )
        for name, mutate in cases:
            with self.subTest(name=name):
                self.write_inputs()
                mutate()
                self.assertEqual(self.run_generator(), 1)
                self.assertFalse(self.target.exists())
                unlisted = self.source / "unlisted.json"
                if unlisted.exists():
                    unlisted.unlink()

    def test_metadata_rejects_bad_columns_missing_values_and_duplicates(self):
        for key, value in (
            ("filename", "../pcr.json"), ("domain_slug", "../biology"),
            ("slug", "/absolute"), ("version", "01.0.0"),
            ("description", ""), ("orkg_url", "javascript:alert(1)"),
        ):
            with self.subTest(key=key):
                row = {**self.row, key: value}
                self.write_inputs([row])
                self.assertEqual(self.run_generator(), 1)
                self.assertFalse(self.target.exists())
        self.write_inputs([self.row, self.row])
        self.assertEqual(self.run_generator(), 1)
        for content in (
            "filename,version\npcr.json,1.0.0\n",
            ",".join(generator.METADATA_COLUMNS) + "\npcr.json\n",
            self.metadata_path.read_text() + "too,many,cells,for,this,csv,row,here,extra\n",
        ):
            self.metadata_path.write_text(content, encoding="utf-8")
            self.assertEqual(self.run_generator(), 1)

    def test_schema_structure_version_and_id_are_validated(self):
        for change in (
            {"version": "2.0.0"}, {"$id": "https://example.com/wrong"},
            {"$schema": "https://example.com/unknown-draft"},
            {"properties": {"temperature": {"type": "not-a-type"}}},
            {"properties": {}}, {"type": "string"}, {"title": ""},
        ):
            with self.subTest(change=change):
                self.write_inputs()
                (self.source / "pcr.json").write_text(json.dumps({**self.schema, **change}))
                self.assertEqual(self.run_generator(), 1)
                self.assertFalse(self.target.exists())

    def test_later_invalid_row_does_not_leave_partial_catalog(self):
        self.write_inputs([self.row, {**self.row, "filename": "missing.json", "slug": "other"}])
        self.assertEqual(self.run_generator(), 1)
        self.assertFalse(self.target.exists())

    def test_boolean_properties_and_html_escaping(self):
        self.row["process_name"] = '<script>alert("name")</script>'
        self.schema["properties"] = {"<field>": True, "blocked": False}
        self.write_inputs()
        self.assertEqual(self.run_generator(), 0)
        page = (self.target / "biology/pcr/index.html").read_text()
        self.assertIn("&lt;script&gt;", page)
        self.assertIn("&lt;field&gt;", page)
        self.assertNotIn("<script>", page)
        self.assertIn("<td>Never</td>", page)

    def test_immutable_release_and_version_bump(self):
        self.assertEqual(self.run_generator(), 0)
        original = self.release().read_bytes()
        self.schema["properties"]["temperature"]["minimum"] = 0
        self.write_inputs()
        self.assertEqual(self.run_generator(), 1)
        self.assertEqual(self.release().read_bytes(), original)
        self.row["version"] = self.schema["version"] = "1.1.0"
        self.schema["$id"] = self.schema["$id"].replace("1.0.0", "1.1.0")
        self.write_inputs()
        self.assertEqual(self.run_generator(), 0)
        self.assertEqual(self.release().read_bytes(), original)
        self.assertEqual(self.release("1.1.0").read_bytes(), (self.source / "pcr.json").read_bytes())
        self.assertEqual(self.run_generator("--check"), 0)
        self.row["version"] = self.schema["version"] = "0.9.0"
        self.schema["$id"] = self.schema["$id"].replace("1.1.0", "0.9.0")
        self.write_inputs()
        self.assertEqual(self.run_generator(), 1)

    def test_git_base_rejects_release_rewrite_and_deletion(self):
        self.assertEqual(self.run_generator(), 0)
        self.git("init")
        self.git("add", ".")
        self.git("commit", "--no-gpg-sign", "-m", "Published release")
        base = self.git("rev-parse", "HEAD")
        self.assertEqual(self.run_generator("--validate-only", "--base-ref", base), 0)
        # Change both source and release: the current-tree check alone would pass.
        self.schema["title"] = "Rewritten release"
        self.write_inputs()
        self.release().write_bytes((self.source / "pcr.json").read_bytes())
        self.assertEqual(self.run_generator("--validate-only"), 0)
        self.assertEqual(self.run_generator("--validate-only", "--base-ref", base), 1)
        self.release().unlink()
        self.assertEqual(self.run_generator("--validate-only", "--base-ref", base), 1)
        self.assertEqual(self.run_generator("--validate-only", "--base-ref", "missing-ref"), 1)

    def test_semver_ordering(self):
        ascending = [
            "1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta",
            "1.0.0-beta", "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1",
            "1.0.0", "1.1.0", "2.0.0",
        ]
        self.assertEqual(sorted(reversed(ascending), key=generator.version_sort_key), ascending)
        for version in ("1.0.0-01", "01.0.0", "1.0.0-", "../1.0.0", "1.0.0-alpha..1"):
            with self.subTest(version=version), self.assertRaises(ValueError):
                generator.validate_version(version)


if __name__ == "__main__":
    unittest.main()
