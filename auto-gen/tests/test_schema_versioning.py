from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import prepare_schema_release as release
import schema_release_bot as bot
from schema_versioning import classify, increment
import test_generate_schema_pages as fixtures


class CompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.schema = {"type": "object", "properties": {"x": {"type": "number", "minimum": 0}},
                       "required": ["x"], "additionalProperties": False}

    def test_numeric_relaxation_and_tightening(self):
        for minimum, expected in ((-1, "minor"), (1, "major")):
            new = deepcopy(self.schema)
            new["properties"]["x"]["minimum"] = minimum
            self.assertEqual(classify(self.schema, new)["bump"], expected)

    def test_mixed_numeric_bounds_follow_serialized_decimal_values(self):
        # These integers lie between a float's binary payload and the decimal
        # value of the JSON token it serializes to. Both tokens pass parsing.
        boundaries = (("99999999999999995000000", "1e23"),
                      ("-99999999999999995000000", "-1e23"))
        keys = ("minimum", "exclusiveMinimum", "maximum", "exclusiveMaximum")
        for left, right in boundaries:
            for old_literal, new_literal in ((left, right), (right, left)):
                for key in keys:
                    with self.subTest(old=old_literal, new=new_literal, key=key):
                        def parsed(literal):
                            return release.parse_schema((
                                '{"$schema":' + json.dumps(release.generator.SCHEMA_DRAFT)
                                + ',"' + key + '":' + literal + '}').encode())
                        old, new = parsed(old_literal), parsed(new_literal)
                        lower = key in {"minimum", "exclusiveMinimum"}
                        relaxed = (Decimal(new_literal) < Decimal(old_literal) if lower
                                   else Decimal(new_literal) > Decimal(old_literal))
                        self.assertEqual(classify(old, new)["bump"], "minor" if relaxed else "major")

    def test_required_relaxation_and_addition(self):
        new = deepcopy(self.schema)
        new["required"] = []
        self.assertEqual(classify(self.schema, new)["bump"], "minor")
        self.assertEqual(classify(new, self.schema)["bump"], "major")

    def test_optional_extension_depends_on_additional_properties(self):
        for closed, expected in ((True, "minor"), (False, "major")):
            old = deepcopy(self.schema)
            old["additionalProperties"] = not closed
            new = deepcopy(old)
            new["properties"]["y"] = {"type": "string"}
            self.assertEqual(classify(old, new)["bump"], expected)

    def test_complex_rules_use_major_fallback(self):
        for key, value in (("oneOf", [{"required": ["x"]}]), ("$ref", "#/$defs/a"),
                           ("unevaluatedProperties", False)):
            old = {**self.schema, key: value}
            new = deepcopy(old)
            new["properties"]["x"]["minimum"] = -1
            self.assertEqual(classify(old, new)["bump"], "major")
            self.assertIn("Conservative fallback", classify(old, new)["reasons"][0])

    def test_annotation_patch_and_meaning_change_major(self):
        old = {**self.schema, "description": "Temperature in Celsius."}
        for extra, expected in (({"title": "Better title"}, "patch"),
                                ({"examples": [{"x": 1}]}, "patch"),
                                ({"description": "Temperature in Kelvin."}, "major")):
            self.assertEqual(classify(old, {**old, **extra})["bump"], expected)

    def test_reference_into_annotation_cannot_hide_a_breaking_change(self):
        old = {"type": "object", "properties": {"x": {"$ref": "#/examples/0"}},
               "examples": [{"type": "string"}]}
        new = {**old, "examples": [{"type": "number"}]}
        validator = release.Draft202012Validator
        self.assertTrue(validator(old).is_valid({"x": "previously valid"}))
        self.assertFalse(validator(new).is_valid({"x": "previously valid"}))
        self.assertEqual(classify(old, new)["bump"], "major")

    def test_reference_annotations_use_major_fallback_at_nested_schema_positions(self):
        for keyword in ("$ref", "$dynamicRef", "$recursiveRef"):
            for position in ("properties", "$defs", "allOf", "items"):
                with self.subTest(keyword=keyword, position=position):
                    node = {keyword: "#/examples/0"}
                    value = ({"x": node} if position in {"properties", "$defs"}
                             else [node] if position == "allOf" else node)
                    old = {position: value, "examples": [{"type": "string"}]}
                    new = {**old, "examples": [{"type": "number"}]}
                    self.assertEqual(classify(old, new)["bump"], "major")
                    self.assertEqual(classify(old, deepcopy(old))["bump"], "none")

    def test_annotations_are_not_stripped_from_user_data(self):
        old = {"const": {"description": "a", "version": "1"}}
        new = {"const": {"description": "b", "version": "1"}}
        self.assertEqual(classify(old, new)["bump"], "major")
        old = {"properties": {"description": {"type": "string"}}}
        new = {"properties": {"description": {"type": "number"}}}
        self.assertEqual(classify(old, new)["bump"], "major")

    def test_enum_booleans_are_not_numbers_and_integer_is_subset_of_number(self):
        self.assertEqual(classify({"enum": [True]}, {"enum": [1]})["bump"], "major")
        self.assertEqual(classify({"enum": [1]}, {"enum": [1, 2]})["bump"], "minor")
        self.assertEqual(classify({"type": "integer"}, {"type": "number"})["bump"], "minor")
        self.assertEqual(classify({"type": "number"}, {"type": "integer"})["bump"], "major")

    def test_identity_bookkeeping_and_unknown_keywords(self):
        self.assertEqual(classify({**self.schema, "version": "1.0.0", "$id": "old"},
                                  {**self.schema, "version": "99.0.0", "$id": "new"})["bump"], "none")
        self.assertEqual(classify(self.schema, {**self.schema, "x-units": "Kelvin"})["bump"], "major")

    def test_increment_resets_lower_components(self):
        for bump, expected in (("none", "1.2.3"), ("patch", "1.2.4"), ("minor", "1.3.0"), ("major", "2.0.0")):
            self.assertEqual(increment("1.2.3", bump), expected)
        with self.assertRaises(ValueError):
            increment("1.2.3-rc.1", "patch")


class ReleasePlanTests(unittest.TestCase):
    setUp = fixtures.CatalogTests.setUp
    write_inputs = fixtures.CatalogTests.write_inputs
    run_generator = fixtures.CatalogTests.run_generator
    release = fixtures.CatalogTests.release
    git = fixtures.CatalogTests.git

    def publish_baseline(self):
        self.assertEqual(self.run_generator(), 0)
        self.git("init")
        self.git("add", ".")
        self.git("commit", "--no-gpg-sign", "-m", "Published baseline")
        self.base = self.git("rev-parse", "HEAD")

    def test_supported_numbers_keep_their_decimal_values_on_serialization(self):
        for literal in ("0.1", "1.2300", "1e-10", "9007199254740993", "9007199254740992.0", "0e-999"):
            with self.subTest(literal=literal):
                raw = ('{"$schema":' + json.dumps(release.generator.SCHEMA_DRAFT)
                       + ',"const":' + literal + '}').encode()
                parsed = release.parse_schema(raw)
                emitted = json.loads(json.dumps(parsed), parse_float=Decimal, parse_int=Decimal)
                self.assertEqual(emitted["const"], Decimal(literal))

    def test_existing_catalog_is_not_released_again(self):
        self.publish_baseline()
        before = (self.source / "pcr.json").read_bytes()
        plan = release.plan_release(self.root, self.base)
        self.assertEqual(plan["summary"], [])
        self.assertEqual(release.apply_plan(self.root, plan), [])
        self.assertEqual((self.source / "pcr.json").read_bytes(), before)

    def test_prepare_is_idempotent_and_updates_all_release_outputs(self):
        self.publish_baseline()
        original_release = self.release().read_bytes()
        self.schema["title"] = "Improved process title"
        self.schema.pop("version")
        self.schema.pop("$id")
        self.row["version"] = ""
        self.write_inputs()
        plan = release.plan_release(self.root, self.base)
        self.assertEqual(plan["summary"][0]["version"], "1.0.1")
        release.apply_plan(self.root, plan)
        repeated = release.plan_release(self.root, self.base)
        self.assertEqual(repeated["summary"][0]["version"], "1.0.1")
        self.assertEqual(release.apply_plan(self.root, repeated), [])
        self.assertEqual(self.release().read_bytes(), original_release)
        self.assertTrue(self.release("1.0.1").exists())
        self.assertIn("/1.0.1/master-schema.json", (self.source / "pcr.json").read_text())
        with release.catalog_at(self.root):
            self.assertEqual(release.generator.main(["--check"]), 0)

    def test_unknown_compatibility_and_meaning_changes_get_major(self):
        self.publish_baseline()
        self.schema["description"] = "A different scientific meaning."
        self.write_inputs()
        plan = release.plan_release(self.root, self.base)
        self.assertEqual(plan["summary"][0]["version"], "2.0.0")
        self.assertIn("meaning", plan["summary"][0]["reasons"][0])

    def test_new_schema_starts_at_one_and_manual_number_is_ignored(self):
        self.publish_baseline()
        new_row = {**self.row, "filename": "new-process.json", "slug": "new-process", "version": "99.0.0"}
        self.write_inputs([self.row, new_row])
        (self.source / "new-process.json").write_text(json.dumps(self.schema))
        plan = release.plan_release(self.root, self.base)
        self.assertEqual(plan["summary"][0]["version"], "1.0.0")
        self.assertIn("schemas/biology/new-process/1.0.0/master-schema.json", plan["outputs"])

    def test_invalid_input_never_modifies_the_source(self):
        self.publish_baseline()
        self.schema["properties"]["temperature"]["type"] = "invalid"
        self.write_inputs()
        before = {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file() and ".git" not in path.parts}
        with self.assertRaises(Exception):
            release.plan_release(self.root, self.base)
        self.assertEqual(before, {path: path.read_bytes() for path in before})

    def test_formatting_does_not_create_release(self):
        self.publish_baseline()
        (self.source / "pcr.json").write_text(json.dumps(self.schema, indent=4))
        plan = release.plan_release(self.root, self.base)
        self.assertEqual(plan["summary"], [])
        self.assertEqual(plan["outputs"][release.SOURCE_PREFIX + "pcr.json"], plan["baseline"][release.SOURCE_PREFIX + "pcr.json"])

    def test_moving_a_schema_needs_separate_migration(self):
        self.publish_baseline()
        self.row["slug"] = "renamed-process"
        self.write_inputs()
        with self.assertRaisesRegex(ValueError, "migration"):
            release.plan_release(self.root, self.base)

    def test_unplanned_release_cannot_be_smuggled_into_the_history(self):
        self.publish_baseline()
        extra = self.release("0.9.0")
        extra.parent.mkdir()
        extra.write_text('{"title":"Unreviewed historical release"}')
        for committed in (False, True):
            with self.subTest(committed=committed):
                if committed:
                    self.git("add", ".")
                    self.git("commit", "--no-gpg-sign", "-m", "Fabricated release")
                with self.assertRaisesRegex(ValueError, "Unplanned versioned release"):
                    release.plan_release(self.root, self.base)

    def test_preparation_rejects_overflowing_numbers_without_writes(self):
        self.publish_baseline()
        path = self.source / "pcr.json"
        path.write_text(json.dumps(self.schema)[:-1] + ', "maximum":1e999}')
        before = path.read_bytes()
        with self.assertRaisesRegex(ValueError, "finite range"):
            release.plan_release(self.root, self.base)
        self.assertEqual(path.read_bytes(), before)

    def test_title_only_release_rejects_lossy_numbers_without_rewriting_constraints(self):
        self.publish_baseline()
        path = self.source / "pcr.json"
        # Model a previously published schema containing an exact JSON number
        # that the old parser would silently round before serializing a patch.
        for literal in ("9007199254740993.0", "0.10000000000000000001", "1e-999"):
            with self.subTest(literal=literal):
                raw = json.dumps(self.schema)[:-1] + ', "const":' + literal + '}'
                path.write_text(raw, encoding="utf-8")
                self.release().write_bytes(path.read_bytes())
                self.git("add", ".")
                self.git("commit", "--no-gpg-sign", "-m", "Published exact-number constraint")
                base = self.git("rev-parse", "HEAD")
                path.write_text(raw.replace('"title": "PCR"', '"title": "Better title"'), encoding="utf-8")
                before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file() and ".git" not in p.parts}
                with self.assertRaisesRegex(ValueError, "precision loss"):
                    release.plan_release(self.root, base)
                self.assertEqual(before, {p: p.read_bytes() for p in before})

    def test_complete_bot_run_prepares_once_and_retries_without_incrementing(self):
        self.publish_baseline()
        before = (self.source / "pcr.json").read_bytes()
        source = {"number": 7, "state": "open", "draft": False,
                  "head": {"ref": "contribution", "sha": "a" * 40, "repo": {"full_name": "someone/fork"}},
                  "base": {"ref": "main", "repo": {"full_name": "scischema/scischema"}}}
        incoming_schema = {**self.schema, "title": "Better title"}
        incoming_schema.pop("version")
        incoming_schema.pop("$id")
        incoming = {release.METADATA: release.metadata_bytes([{**self.row, "version": ""}]),
                    release.SOURCE_PREFIX + "pcr.json": json.dumps(incoming_schema).encode()}
        paths = list(incoming)
        api = unittest.mock.Mock()
        api.repository = "scischema/scischema"
        state = {"prepared": None, "head": None, "commits": 0, "tree": None}
        def pages(path):
            if path == "pulls?state=open":
                return [source] + ([state["prepared"]] if state["prepared"] else [])
            if path == "pulls/7/files":
                return [{"filename": p, "status": "modified"} for p in paths]
            return [state["prepared"]] if state["prepared"] else []
        def call(method, path, body=None):
            if "/git/trees/" in path:
                return {"tree": [{"path": p, "mode": "100644", "type": "blob", "size": len(incoming[p]), "sha": str(i)}
                                 for i, p in enumerate(paths)]}
            index = int(path.rsplit("/", 1)[1])
            return {"encoding": "base64", "content": __import__('base64').b64encode(incoming[paths[index]]).decode()}
        def repo(method, path, body=None):
            if path == "pulls/7":
                return source
            if path.startswith("compare/"):
                return {"merge_base_commit": {"sha": self.base}}
            if path == "git/ref/heads/main":
                return {"object": {"sha": self.base}}
            if method == "GET" and path.startswith("git/ref/heads/"):
                if state["head"]:
                    return {"object": {"sha": state["head"]}}
                raise HTTPError("https://api.github.com/", 404, "not found", {}, None)
            if method == "GET" and path.startswith("git/commits/"):
                return {"tree": {"sha": "newtree" if path.endswith("c" * 40) else "basetree"}}
            if path == "git/trees":
                state["tree"] = body["tree"]
                return {"sha": "newtree"}
            if path == "git/commits":
                state["commits"] += 1
                return {"sha": "c" * 40}
            if path == "git/refs":
                state["head"] = body["sha"]
            if path == "pulls":
                state["prepared"] = {**body, "number": 8, "state": "open", "head": {
                                        "ref": bot.BRANCH_PREFIX + "7", "sha": "c" * 40,
                                        "repo": {"full_name": api.repository}},
                                     "user": {"login": "github-actions[bot]"}, "html_url": "https://github.com/scischema/scischema/pull/8"}
                return state["prepared"]
            if path == "pulls/8":
                state["prepared"].update(body)
                return state["prepared"]
            return {}
        api.pages.side_effect, api.call.side_effect, api.repo.side_effect = pages, call, repo
        event = {"repository": {"default_branch": "main"}, "action": "opened", "pull_request": source}
        for _ in range(2):
            bot.run(api, self.root, event, "pull_request_target")
        self.assertEqual(state["commits"], 1)
        self.assertIn("1.0.1", state["prepared"]["body"])
        output = next(item["content"] for item in state["tree"] if item["path"] == release.SOURCE_PREFIX + "pcr.json")
        self.assertEqual(json.loads(output)["version"], "1.0.1")
        self.assertEqual((self.source / "pcr.json").read_bytes(), before)
        dispatches = [call for call in api.repo.call_args_list if call.args[:2] == ("POST", "actions/workflows/schema-ci.yml/dispatches")]
        self.assertEqual(len(dispatches), 2)

    def test_merged_baseline_advancing_recalculates_next_number(self):
        self.publish_baseline()
        self.schema["title"] = "First title correction"
        self.write_inputs()
        release.apply_plan(self.root, release.plan_release(self.root, self.base))
        self.git("add", ".")
        self.git("commit", "--no-gpg-sign", "-m", "Merge first correction")
        latest = self.git("rev-parse", "HEAD")
        self.schema["title"] = "Second title correction"
        self.write_inputs()
        plan = release.plan_release(self.root, latest)
        self.assertEqual(plan["summary"][0]["version"], "1.0.2")


class BotTests(unittest.TestCase):
    def test_requested_source_lookup_failure_does_not_skip_other_contributions(self):
        for failure in (HTTPError("https://api.github.com/", 404, "not found", {}, None),
                        URLError("temporary connection failure"), TimeoutError("socket timed out")):
            with self.subTest(failure=type(failure).__name__):
                api = unittest.mock.Mock(repository="scischema/scischema")
                other = {"number": 9, "state": "open", "head": {
                             "ref": "contribution", "sha": "a" * 40,
                             "repo": {"full_name": "someone/fork"}},
                         "base": {"ref": "main", "repo": {"full_name": api.repository}}}
                def repo(method, path, body=None):
                    if method == "GET" and path == "pulls/7":
                        raise failure
                    if method == "GET" and path == "pulls/9":
                        return other
                    if method == "GET" and path.startswith("compare/"):
                        return {"merge_base_commit": {"sha": "d" * 40}}
                    raise AssertionError((method, path))
                def pages(path):
                    if path == "pulls?state=open":
                        return [other]
                    if path == "pulls/9/files":
                        return [{"filename": release.SOURCE_PREFIX + "pcr.json", "status": "modified"}]
                    if path.startswith("pulls?state=all&head="):
                        return []
                    raise AssertionError(path)
                api.repo.side_effect, api.pages.side_effect = repo, pages
                event = {"repository": {"default_branch": "main"}, "inputs": {"pull_request_number": "7"}}
                with patch.object(bot, "snapshot", return_value=("d" * 40, {})), \
                     patch.object(bot, "fetch_inputs", return_value={}), \
                     patch.object(bot, "merge_inputs", return_value={}), \
                     patch.object(bot, "plan_release", return_value={}), \
                     patch.object(bot, "publish", return_value="prepared #9") as publish:
                    with self.assertRaisesRegex(ValueError, "PR #7"):
                        bot.run(api, Path("."), event, "workflow_dispatch")
                publish.assert_called_once()
                self.assertEqual(publish.call_args.args[2]["number"], 9)
                api.repo.assert_any_call("GET", "pulls/7")

    def test_every_event_reconciles_other_sources_and_orphaned_prepared_prs(self):
        """The triggering event may replace a different PR's pending update/close."""
        source = {"number": 7, "state": "open", "draft": False,
                  "head": {"ref": "contribution", "sha": "a" * 40, "repo": {"full_name": "someone/fork"}},
                  "base": {"ref": "main", "repo": {"full_name": "scischema/scischema"}}}
        prepared = {"number": 8, "state": "open", "head": {
                        "ref": bot.BRANCH_PREFIX + "7", "sha": "b" * 40,
                        "repo": {"full_name": "scischema/scischema"}},
                    "user": {"login": "github-actions[bot]"},
                    "body": f"<!-- scischema-release source=7 head={'a' * 40} prepared={'b' * 40} -->"}
        unrelated = {**source, "number": 9}
        for state in ("closed", "draft", "retargeted", "updated", "withdrawn"):
            for event_name in ("pull_request_target", "push", "workflow_dispatch"):
                with self.subTest(state=state, event=event_name):
                    current = deepcopy(source)
                    if state == "closed":
                        current["state"] = "closed"
                    elif state == "draft":
                        current["draft"] = True
                    elif state == "retargeted":
                        current["base"]["ref"] = "other"
                    elif state == "updated":
                        current["head"]["sha"] = "c" * 40
                    api = unittest.mock.Mock(repository="scischema/scischema")
                    def pages(path):
                        if path == "pulls?state=open":
                            return [prepared, unrelated] + ([current] if state != "closed" else [])
                        if path.startswith("pulls?state=all&head="):
                            return [prepared] if "pr-7" in path else []
                        if path.endswith("/files"):
                            return ([{"filename": release.SOURCE_PREFIX + "pcr.json", "status": "modified"}]
                                    if path == "pulls/7/files" and state == "updated" else [])
                        raise AssertionError(path)
                    def repo(method, path, body=None):
                        if path == "pulls/7" and method == "GET":
                            return current
                        if path == "pulls/9" and method == "GET":
                            return unrelated
                        if path.startswith("compare/"):
                            return {"merge_base_commit": {"sha": "d" * 40}}
                        return {}
                    api.pages.side_effect, api.repo.side_effect = pages, repo
                    event = {"repository": {"default_branch": "main"}}
                    if event_name == "pull_request_target":
                        event.update(action="synchronize", pull_request=unrelated)
                    elif event_name == "workflow_dispatch":
                        event["inputs"] = {"pull_request_number": "9"}
                    with patch.object(bot, "snapshot", return_value=("d" * 40, {})), \
                         patch.object(bot, "fetch_inputs", return_value={}), \
                         patch.object(bot, "merge_inputs", return_value={}), \
                         patch.object(bot, "plan_release", return_value={}), \
                         patch.object(bot, "publish", return_value="prepared") as publish:
                        bot.run(api, Path("."), event, event_name)
                    api.repo.assert_any_call("PATCH", "pulls/8", {"state": "closed"})
                    if state == "updated":
                        self.assertEqual(publish.call_args.args[2]["number"], 7)
                    else:
                        publish.assert_not_called()

    def test_fork_branch_name_cannot_impersonate_a_prepared_pr(self):
        api = unittest.mock.Mock(repository="scischema/scischema")
        source = {"number": 7, "state": "open", "draft": False,
                  "head": {"ref": bot.BRANCH_PREFIX + "1", "sha": "a" * 40,
                           "repo": {"full_name": "someone/fork"}},
                  "user": {"login": "someone"},
                  "base": {"ref": "main", "repo": {"full_name": "scischema/scischema"}}}
        api.repo.return_value = source
        api.pages.side_effect = lambda path: [source] if path == "pulls?state=open" else []
        event = {"repository": {"default_branch": "main"}, "pull_request": source, "action": "opened"}
        with patch.object(bot, "snapshot", return_value=("b" * 40, {})):
            bot.run(api, Path("."), event, "pull_request_target")
        api.pages.assert_any_call("pulls/7/files")

    def test_unavailable_source_closes_prepared_pr_and_reports_failure(self):
        api = unittest.mock.Mock(repository="scischema/scischema")
        prepared = {"number": 8, "state": "open", "head": {
                        "ref": bot.BRANCH_PREFIX + "7", "sha": "b" * 40,
                        "repo": {"full_name": api.repository}},
                    "user": {"login": "github-actions[bot]"}}
        api.pages.return_value = [prepared]
        def repo(method, path, body=None):
            if method == "GET" and path == "pulls/7":
                raise HTTPError("https://api.github.com/", 404, "not found", {}, None)
            return {}
        api.repo.side_effect = repo
        with patch.object(bot, "snapshot", return_value=("d" * 40, {})):
            with self.assertRaisesRegex(ValueError, "source could not be inspected"):
                bot.run(api, Path("."), {"repository": {"default_branch": "main"}}, "push")
        api.repo.assert_any_call("PATCH", "pulls/8", {"state": "closed"})

    def test_source_transport_failure_does_not_stop_cleanup_or_other_contributions(self):
        for failure in (URLError("temporary connection failure"), TimeoutError("socket timed out")):
            for cleanup_fails in (False, True):
                with self.subTest(failure=type(failure).__name__, cleanup_fails=cleanup_fails):
                    api = unittest.mock.Mock(repository="scischema/scischema")
                    def prepared(number):
                        return {"number": number + 1, "state": "open", "head": {
                                    "ref": bot.BRANCH_PREFIX + str(number), "sha": "b" * 40,
                                    "repo": {"full_name": api.repository}},
                                "user": {"login": "github-actions[bot]"}}
                    source = {"number": 11, "state": "open", "head": {
                                  "ref": "contribution", "sha": "a" * 40,
                                  "repo": {"full_name": "someone/fork"}},
                              "base": {"ref": "main", "repo": {"full_name": api.repository}}}
                    failed_once = False
                    def repo(method, path, body=None):
                        nonlocal failed_once
                        if method == "GET" and path == "pulls/7" and not failed_once:
                            failed_once = True
                            raise failure
                        if method == "PATCH" and path == "pulls/8" and cleanup_fails:
                            raise URLError("cleanup also failed")
                        if method == "GET" and path == "pulls/9":
                            return {**source, "number": 9, "state": "closed"}
                        if method == "GET" and path == "pulls/11":
                            return source
                        return {}
                    def pages(path):
                        if path == "pulls?state=open":
                            return [prepared(7), prepared(9), source]
                        if path == "pulls/11/files":
                            return []
                        if path.startswith("pulls?state=all&head="):
                            return []
                        raise AssertionError(path)
                    api.repo.side_effect, api.pages.side_effect = repo, pages
                    with patch.object(bot, "snapshot", return_value=("d" * 40, {})):
                        with self.assertRaisesRegex(ValueError, "source could not be inspected"):
                            bot.run(api, Path("."), {"repository": {"default_branch": "main"}}, "push")
                    api.repo.assert_any_call("PATCH", "pulls/8", {"state": "closed"})
                    api.repo.assert_any_call("PATCH", "pulls/10", {"state": "closed"})
                    api.pages.assert_any_call("pulls/11/files")

    def test_withdrawn_schema_inputs_close_prepared_pr_on_update_and_main_refresh(self):
        source = {"number": 7, "state": "open", "draft": False,
                  "head": {"ref": "contribution", "sha": "a" * 40, "repo": {"full_name": "someone/fork"}},
                  "base": {"ref": "main", "repo": {"full_name": "scischema/scischema"}}}
        prepared = {"number": 8, "state": "open", "head": {"ref": bot.BRANCH_PREFIX + "7",
                                                             "repo": {"full_name": "scischema/scischema"}},
                    "user": {"login": "github-actions[bot]"}}
        for event_name in ("pull_request_target", "push"):
            for remaining in ([], [{"filename": "README.md", "status": "modified"}]):
                with self.subTest(event=event_name, remaining=remaining):
                    api = unittest.mock.Mock()
                    api.repository = "scischema/scischema"
                    api.repo.return_value = source
                    def pages(path):
                        if path == "pulls?state=open":
                            return [source]
                        if path == "pulls/7/files":
                            return remaining
                        if path.startswith("pulls?state=all&head="):
                            return [prepared]
                        raise AssertionError(f"Unexpected API request: {path}")
                    api.pages.side_effect = pages
                    event = {"repository": {"default_branch": "main"}}
                    if event_name == "pull_request_target":
                        event.update(action="synchronize", pull_request=source)
                    with patch.object(bot, "snapshot", return_value=("b" * 40, {})), \
                         patch.object(bot, "fetch_inputs") as fetch, \
                         patch.object(bot, "plan_release") as plan, \
                         patch.object(bot, "publish") as publish:
                        bot.run(api, Path("."), event, event_name)
                    api.repo.assert_any_call("PATCH", "pulls/8", {"state": "closed"})
                    fetch.assert_not_called()
                    plan.assert_not_called()
                    publish.assert_not_called()

    def test_api_client_blocks_reviews_merging_and_other_writes_before_network(self):
        api = bot.GitHub("scischema/scischema", "test-token")
        blocked = (
            ("POST", "repos/scischema/scischema/pulls/8/reviews", {"event": "APPROVE"}),
            ("POST", "repos/scischema/scischema/pulls/8/reviews/1/events", {"event": "APPROVE"}),
            ("PUT", "repos/scischema/scischema/pulls/8/merge", {}),
            ("PATCH", "repos/scischema/scischema/pulls/8", {"auto_merge": True}),
            ("POST", "repos/scischema/scischema/git/refs", {"ref": "refs/heads/main", "sha": "a" * 40}),
            ("PATCH", "repos/scischema/scischema/git/refs/heads/main", {"sha": "a" * 40, "force": False}),
            ("POST", "repos/other/repo/pulls", {"head": bot.BRANCH_PREFIX + "7"}),
        )
        with patch.object(bot, "urlopen") as network:
            for method, path, body in blocked:
                with self.subTest(path=path), self.assertRaises(PermissionError):
                    api.call(method, path, body)
            network.assert_not_called()

    def test_api_guard_allows_preparation_operations(self):
        for method, path, body in (
            ("POST", "git/trees", {}), ("POST", "git/commits", {}),
            ("POST", "git/refs", {"ref": "refs/heads/" + bot.BRANCH_PREFIX + "7"}),
            ("PATCH", "git/refs/heads/codex%2Fschema-release%2Fpr-7", {"force": False}),
            ("POST", "pulls", {"head": bot.BRANCH_PREFIX + "7", "base": "main", "title": "Release", "body": "Details"}),
            ("PATCH", "pulls/8", {"body": "Details", "state": "open"}),
            ("POST", "actions/workflows/schema-ci.yml/dispatches", {"ref": bot.BRANCH_PREFIX + "7"}),
        ):
            with self.subTest(path=path):
                bot.validate_write(method, path, body)

    def test_three_way_metadata_merge_preserves_other_contributions(self):
        row = dict(zip(release.generator.METADATA_COLUMNS,
                       ("pcr.json", "PCR", "biology", "Biology", "pcr", "", "old", "1.0.0")))
        schema = {"$schema": release.generator.SCHEMA_DRAFT, "type": "object", "title": "old"}
        original = {release.METADATA: release.metadata_bytes([row]),
                    release.SOURCE_PREFIX + "pcr.json": json.dumps(schema).encode()}
        latest = {**original, release.METADATA: release.metadata_bytes([{**row, "version": "1.1.0", "description": "new catalog text"}])}
        incoming = {**original, release.SOURCE_PREFIX + "pcr.json": json.dumps({**schema, "title": "new title"}).encode()}
        merged = bot.merge_inputs(original, latest, incoming)
        rows = release.generator.parse_metadata(merged[release.METADATA].decode())
        self.assertEqual(rows[0]["version"], "1.1.0")
        self.assertEqual(rows[0]["description"], "new catalog text")
        latest[release.SOURCE_PREFIX + "pcr.json"] = json.dumps({**schema, "title": "another title"}).encode()
        with self.assertRaisesRegex(ValueError, "merge conflict"):
            bot.merge_inputs(original, latest, incoming)

    def test_only_data_paths_are_accepted_and_releases_cannot_be_rewritten(self):
        source = {"filename": "auto-gen/schema-json/pcr.json", "status": "modified"}
        self.assertTrue(bot.check_contribution_files([source], {}))
        for extra in ({"filename": ".github/workflows/evil.yml", "status": "added"},
                      {"filename": "auto-gen/schema-json/pcr.json", "status": "removed"},
                      {"filename": "schemas/biology/pcr/master-schema.json", "status": "renamed",
                       "previous_filename": "schemas/biology/pcr/1.0.0/master-schema.json"},
                      {"filename": "schemas/biology/pcr/1.0.0/master-schema.json", "status": "modified"}):
            with self.assertRaises(ValueError):
                bot.check_contribution_files([source, extra], {"schemas/biology/pcr/1.0.0/master-schema.json": b"{}"})

    def test_symlink_input_is_never_followed(self):
        api = unittest.mock.Mock()
        api.call.return_value = {"tree": [{"path": release.METADATA, "mode": "120000", "type": "blob", "size": 1}]}
        pr = {"head": {"repo": {"full_name": "someone/fork"}, "sha": "a" * 40}}
        with self.assertRaisesRegex(ValueError, "regular files"):
            bot.fetch_inputs(api, pr, [])
        self.assertEqual(api.call.call_count, 1)

    def test_superseded_merge_event_closes_only_matching_source(self):
        for matching in (True, False):
            with self.subTest(matching=matching):
                api = unittest.mock.Mock(repository="scischema/scischema")
                source = {"number": 1, "head": {"ref": "contribution", "sha": ("a" if matching else "c") * 40,
                                               "repo": {"full_name": "someone/fork"}}, "state": "open",
                          "base": {"ref": "main", "repo": {"full_name": api.repository}}}
                previous = {"number": 2, "state": "closed", "merged_at": "2026-12-07T12:00:00Z",
                            "head": {"ref": bot.BRANCH_PREFIX + "1", "sha": "b" * 40,
                                     "repo": {"full_name": api.repository}},
                            "user": {"login": "github-actions[bot]"},
                            "body": f"<!-- scischema-release source=1 head={'a' * 40} prepared={'b' * 40} -->"}
                api.repo.return_value = source
                def pages(path):
                    if path == "pulls?state=open":
                        return [source]
                    if path.startswith("pulls?state=all&head="):
                        return [previous]
                    return []
                api.pages.side_effect = pages
                event = {"repository": {"default_branch": "main"}}
                with patch.object(bot, "snapshot", return_value=("d" * 40, {})):
                    bot.run(api, Path("."), event, "push")
                closed = unittest.mock.call("PATCH", "pulls/1", {"state": "closed"})
                self.assertEqual(closed in api.repo.call_args_list, matching)
                if matching:
                    self.assertFalse(any(call.args[0].endswith("/files") for call in api.pages.call_args_list))

    def test_publish_uses_bot_pr_and_dispatches_ci_without_merge(self):
        api = unittest.mock.Mock()
        api.repository = "scischema/scischema"
        api.pages.return_value = []
        source = {"number": 7, "state": "open", "head": {"ref": "contribution", "sha": "a" * 40,
                                                         "repo": {"full_name": "someone/fork"}},
                  "base": {"ref": "main", "repo": {"full_name": api.repository}}}
        plan = {"base_sha": "b" * 40, "baseline": {}, "outputs": {release.METADATA: b"data"}, "summary": []}
        def respond(method, path, body=None):
            if path == "pulls/7":
                return source
            if method == "GET" and path == "git/ref/heads/main":
                return {"object": {"sha": plan["base_sha"]}}
            if method == "GET" and path.startswith("git/ref/heads/"):
                raise HTTPError("https://api.github.com/", 404, "not found", {}, None)
            if method == "GET" and path.startswith("git/commits/"):
                return {"tree": {"sha": "oldtree"}}
            if path == "git/trees":
                return {"sha": "newtree"}
            if path == "git/commits":
                return {"sha": "c" * 40}
            if path == "pulls":
                return {"html_url": "https://github.com/scischema/scischema/pull/8"}
            return {}
        api.repo.side_effect = respond
        bot.publish(api, Path("."), source, plan, "main")
        api.repo.assert_any_call("POST", "actions/workflows/schema-ci.yml/dispatches", {
            "ref": bot.BRANCH_PREFIX + "7", "inputs": {"version_base_sha": "b" * 40}})
        writes = [call for call in api.repo.call_args_list if call.args[0] != "GET"]
        self.assertFalse(any("merge" in call.args[1] or "reviews" in call.args[1] for call in writes))
        self.assertTrue(any(call.args[:2] == ("POST", "pulls") for call in writes))

    def test_publication_stops_if_source_is_withdrawn_or_retargeted(self):
        source = {"number": 7, "state": "open", "head": {"ref": "contribution", "sha": "a" * 40,
                                                         "repo": {"full_name": "someone/fork"}},
                  "base": {"ref": "main", "repo": {"full_name": "scischema/scischema"}}}
        plan = {"base_sha": "b" * 40, "baseline": {}, "outputs": {release.METADATA: b"data"}, "summary": []}
        for withdrawal in ("closed", "draft", "retargeted", "deleted_fork", "new_commit"):
            for during_tree_write in (False, True):
                with self.subTest(withdrawal=withdrawal, during_tree_write=during_tree_write):
                    api = unittest.mock.Mock(repository="scischema/scischema")
                    api.pages.return_value = []
                    current = deepcopy(source)
                    def withdraw():
                        if withdrawal == "closed":
                            current["state"] = "closed"
                        elif withdrawal == "draft":
                            current["draft"] = True
                        elif withdrawal == "retargeted":
                            current["base"]["ref"] = "other"
                        elif withdrawal == "deleted_fork":
                            current["head"]["repo"] = None
                        else:
                            current["head"]["sha"] = "d" * 40
                    if not during_tree_write:
                        withdraw()
                    def repo(method, path, body=None):
                        if path == "pulls/7":
                            return current
                        if path == "git/ref/heads/main":
                            return {"object": {"sha": plan["base_sha"]}}
                        if method == "GET" and path.startswith("git/ref/heads/"):
                            raise HTTPError("https://api.github.com/", 404, "not found", {}, None)
                        if path.startswith("git/commits/"):
                            return {"tree": {"sha": "basetree"}}
                        if path == "git/trees":
                            withdraw()
                            return {"sha": "newtree"}
                        if path == "git/commits":
                            return {"sha": "c" * 40}
                        return {}
                    api.repo.side_effect = repo
                    with self.assertRaisesRegex(ValueError, "withdrawn"):
                        bot.publish(api, Path("."), source, plan, "main")
                    self.assertFalse(any(call.args[:2] == ("POST", "pulls") for call in api.repo.call_args_list))
                    self.assertFalse(any("dispatches" in call.args[1] for call in api.repo.call_args_list))


if __name__ == "__main__":
    unittest.main()
