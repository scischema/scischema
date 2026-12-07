"""Turn schema-only contribution PRs into versioned PRs owned by github-actions[bot].

Run only trusted default-branch code. Contributor files are read through GitHub's
data API, never checked out, imported, or executed. No merging or approval APIs.
"""

import base64
import json
import os
from pathlib import Path
import re
import sys
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

import generate_schema_pages as generator
from prepare_schema_release import (
    METADATA, SOURCE_PREFIX, git, metadata_bytes, parse_schema, plan_release,
    same_text, snapshot, summary_markdown,
)
from schema_versioning import canonical, content


BRANCH_PREFIX = "codex/schema-release/pr-"
MARKER = re.compile(r"<!-- scischema-release source=(\d+) head=([0-9a-f]{40}) prepared=([0-9a-f]{40}) -->")
MAX_FILE_BYTES = 2_000_000


def validate_write(method, path, body):
    """Allow only preparation operations; block reviews, merges and auto-merge.

    This application guard does not change GitHub's bundled token permissions.
    Required human Code Owner review is enforced separately by the branch ruleset.
    """
    body = body or {}
    allowed = (
        (method == "POST" and path in {"git/trees", "git/commits"})
        or (method == "POST" and path == "git/refs"
            and bool(re.fullmatch(r"refs/heads/codex/schema-release/pr-[1-9][0-9]*", body.get("ref", ""))))
        or (method == "PATCH"
            and bool(re.fullmatch(r"git/refs/heads/codex(?:/|%2F)schema-release(?:/|%2F)pr-[1-9][0-9]*", path))
            and body.get("force") is False)
        or (method == "POST" and path == "pulls"
            and set(body) <= {"head", "base", "title", "body"}
            and bool(re.fullmatch(r"codex/schema-release/pr-[1-9][0-9]*", body.get("head", ""))))
        or (method == "PATCH" and bool(re.fullmatch(r"pulls/[1-9][0-9]*", path))
            and set(body) <= {"body", "state"}
            and body.get("state", "open") in {"open", "closed"})
        or (method == "POST" and path == "actions/workflows/schema-ci.yml/dispatches")
    )
    if not allowed:
        raise PermissionError(f"Release bot forbids this write operation: {method} {path}. Approval and merging belong to the maintainer.")


class GitHub:
    def __init__(self, repository, token):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
            raise ValueError("Invalid repository")
        self.repository, self.token = repository, token

    def call(self, method, path, body=None):
        if not path.startswith("repos/") or ".." in path.split("/"):
            raise ValueError("Unexpected API path")
        if method != "GET":
            prefix = f"repos/{self.repository}/"
            if not path.startswith(prefix):
                raise PermissionError("Release bot cannot write to another repository")
            validate_write(method, path[len(prefix):], body)
        request = Request(
            "https://api.github.com/" + path,
            data=json.dumps(body).encode() if body is not None else None,
            method=method,
            headers={"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
                     "Content-Type": "application/json", "X-GitHub-Api-Version": "2022-11-28"},
        )
        with urlopen(request, timeout=60) as response:
            raw = response.read()
            return json.loads(raw) if raw else None

    def repo(self, method, path, body=None):
        return self.call(method, f"repos/{self.repository}/{path}", body)

    def pages(self, path):
        result = []
        for page in range(1, 31):
            values = self.repo("GET", f"{path}{'&' if '?' in path else '?'}per_page=100&page={page}")
            result.extend(values)
            if len(values) < 100:
                return result
        raise ValueError("Too many API results; refusing an incomplete comparison")


def input_path(path):
    return path == METADATA or bool(re.fullmatch(r"auto-gen/schema-json/[a-z0-9]+(?:-[a-z0-9]+)*\.json", path))


def check_contribution_files(files, baseline):
    if not any(input_path(item["filename"]) for item in files):
        return False
    for item in files:
        path = item["filename"]
        if item["status"] == "renamed":
            # Inspect both sides: renaming an immutable release to an otherwise
            # allowed output path still withdraws the published download.
            raise ValueError("Automatic preparation does not accept renamed files")
        if input_path(path):
            if item["status"] not in {"added", "modified"}:
                raise ValueError("Automatic preparation does not delete or rename source schemas")
        elif re.fullmatch(r"schemas/(?:index\.html|[a-z0-9-]+/[a-z0-9-]+/(?:index\.html|master-schema\.json|[0-9A-Za-z.-]+/master-schema\.json))", path):
            if len(path.split("/")) == 5 and path in baseline:
                raise ValueError(f"Contributor changed a published immutable release: {path}")
            # Contributor-generated output is ignored; the trusted generator rebuilds it.
        else:
            raise ValueError("Separate schema inputs from code/workflow/documentation changes before automatic preparation")
    return True


def fetch_inputs(api, pr, files):
    repository = pr["head"]["repo"]["full_name"]
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise ValueError("Invalid contributor repository")
    sha = pr["head"]["sha"]
    tree = api.call("GET", f"repos/{repository}/git/trees/{sha}?recursive=1")
    if tree.get("truncated"):
        raise ValueError("Contributor tree is truncated")
    entries = {item["path"]: item for item in tree["tree"]}
    paths = {item["filename"] for item in files if input_path(item["filename"])} | {METADATA}
    result = {}
    for path in sorted(paths):
        entry = entries.get(path, {})
        if entry.get("mode") != "100644" or entry.get("type") != "blob":
            raise ValueError(f"Schema inputs must be regular files, not symlinks or executable files: {path}")
        if entry.get("size", MAX_FILE_BYTES + 1) > MAX_FILE_BYTES:
            raise ValueError(f"Schema input exceeds {MAX_FILE_BYTES} bytes: {path}")
        blob = api.call("GET", f"repos/{repository}/git/blobs/{entry['sha']}")
        if blob.get("encoding") != "base64":
            raise ValueError("Expected base64 blob content")
        raw = base64.b64decode("".join(blob["content"].split()), validate=True)
        if len(raw) > MAX_FILE_BYTES:
            raise ValueError("Schema input is too large")
        result[path] = raw
    return result


def merge_inputs(origin, latest, incoming):
    """Three-way merge data so a stale contribution cannot undo another merged release."""
    result = {path: raw for path, raw in latest.items() if input_path(path)}
    old_rows = generator.parse_metadata(origin[METADATA].decode("utf-8-sig"))
    new_rows = generator.parse_metadata(incoming[METADATA].decode("utf-8-sig"), require_version=False)
    rows = generator.parse_metadata(latest[METADATA].decode("utf-8-sig"))
    old_map, new_map, current_map = ({row["filename"]: row for row in values}
                                     for values in (old_rows, new_rows, rows))
    if len(new_map) != len(new_rows) or old_map.keys() - new_map.keys():
        raise ValueError("Duplicate or removed metadata rows")
    for name, row in new_map.items():
        if name not in old_map:
            if name in current_map:
                if any(row[key] != current_map[name][key] for key in row if key != "version"):
                    raise ValueError(f"Conflicting new metadata row: {name}")
            else:
                added = dict(row)
                rows.append(added)
                current_map[name] = added
        else:
            if name not in current_map:
                raise ValueError(f"Schema removed from the current baseline: {name}")
            for key, value in row.items():
                if key == "version" or value == old_map[name][key]:
                    continue
                if current_map[name][key] not in {old_map[name][key], value}:
                    raise ValueError(f"Metadata merge conflict for {name}: {key}")
                current_map[name][key] = value
    result[METADATA] = metadata_bytes(rows)
    for path, raw in incoming.items():
        if path == METADATA:
            continue
        target = canonical(content(parse_schema(raw)))
        old = canonical(content(parse_schema(origin[path]))) if path in origin else None
        current = canonical(content(parse_schema(latest[path]))) if path in latest else None
        if target == old:
            continue
        if current not in {old, target}:
            raise ValueError(f"Source merge conflict for {path}; update the contribution from main")
        result[path] = raw
    return result


def existing_prepared(api, number):
    branch = BRANCH_PREFIX + str(number)
    values = api.pages(f"pulls?state=all&head={api.repository.split('/')[0]}:{quote(branch, safe='')}&sort=created&direction=desc")
    for pr in values:
        if (pr["head"]["ref"] == branch
                and (pr["head"].get("repo") or {}).get("full_name") == api.repository):
            if pr["user"]["login"] != "github-actions[bot]":
                raise ValueError("The prepared PR branch belongs to another author")
            return pr
    return None


def prepared_source(api, pr):
    """A branch name alone cannot establish bot ownership (especially on forks)."""
    match = re.fullmatch(re.escape(BRANCH_PREFIX) + r"([1-9][0-9]*)", pr["head"]["ref"])
    if (match and pr.get("user", {}).get("login") == "github-actions[bot]"
            and (pr["head"].get("repo") or {}).get("full_name") == api.repository):
        return int(match.group(1))
    return None


def eligible_source(api, source, default_branch):
    return (source["state"] == "open" and not source.get("draft")
            and (source["head"].get("repo") or {}).get("full_name") is not None
            and source["base"]["ref"] == default_branch
            and source["base"]["repo"]["full_name"] == api.repository
            and prepared_source(api, source) is None)


def assert_current_source(api, source, default_branch):
    current = api.repo("GET", f"pulls/{source['number']}")
    if (not eligible_source(api, current, default_branch)
            or current["head"]["sha"] != source["head"]["sha"]):
        raise ValueError("Source PR changed or was withdrawn during preparation; the next reconciliation will retry")


def close_prepared(api, number):
    previous = existing_prepared(api, number)
    if previous and previous["state"] == "open":
        api.repo("PATCH", f"pulls/{previous['number']}", {"state": "closed"})


def publish(api, root, source, plan, default_branch):
    branch = BRANCH_PREFIX + str(source["number"])
    previous = existing_prepared(api, source["number"])
    changes = [{"path": path, "mode": "100644", "type": "blob", "content": raw.decode("utf-8")}
               for path, raw in plan["outputs"].items()
               if path not in plan["baseline"] or not same_text(raw, plan["baseline"][path])]
    if not changes:
        close_prepared(api, source["number"])
        return "No release changes remain; formatting/bookkeeping-only changes need no release."
    assert_current_source(api, source, default_branch)
    if api.repo("GET", f"git/ref/heads/{quote(default_branch, safe='')}")["object"]["sha"] != plan["base_sha"]:
        raise ValueError("Main changed during preparation; rerun against the latest merged baseline")
    branch_ref = "git/ref/heads/" + quote(branch, safe="")
    try:
        old_head = api.repo("GET", branch_ref)["object"]["sha"]
    except HTTPError as error:
        if error.code != 404:
            raise
        old_head = None
    if old_head:
        marker = MARKER.search((previous or {}).get("body") or "")
        if not marker or marker.group(3) != old_head:
            raise ValueError("Prepared branch changed outside automation; refusing to overwrite it")
    base_commit = api.repo("GET", "git/commits/" + plan["base_sha"])
    tree = api.repo("POST", "git/trees", {"base_tree": base_commit["tree"]["sha"], "tree": changes})
    # Do not keep adding commits or invalidating approvals when an event is repeated.
    unchanged_tree = False
    if old_head:
        old_commit = api.repo("GET", "git/commits/" + old_head)
        if old_commit["tree"]["sha"] == tree["sha"]:
            unchanged_tree = True
    if unchanged_tree:
        commit = {"sha": old_head}
    else:
        parents = [old_head, plan["base_sha"]] if old_head and old_head != plan["base_sha"] else [plan["base_sha"]]
        commit = api.repo("POST", "git/commits", {
            "message": f"Prepare automatic schema versions for contribution #{source['number']}",
            "tree": tree["sha"], "parents": parents,
        })
        if old_head:
            api.repo("PATCH", "git/refs/heads/" + quote(branch, safe=""), {"sha": commit["sha"], "force": False})
        else:
            api.repo("POST", "git/refs", {"ref": "refs/heads/" + branch, "sha": commit["sha"]})
    marker = f"<!-- scischema-release source={source['number']} head={source['head']['sha']} prepared={commit['sha']} -->"
    body = (marker + f"\n\nPrepared from https://github.com/{api.repository}/pull/{source['number']}. "
            "Review and merge **this prepared PR**; the input PR is not the release.\n\n"
            + summary_markdown(plan))
    # Data/API work may take time. Do not reopen a withdrawn contribution merely
    # because its commit SHA stayed the same while it was closed or made a draft.
    assert_current_source(api, source, default_branch)
    if previous and not previous.get("merged_at"):
        prepared = api.repo("PATCH", f"pulls/{previous['number']}", {"body": body, "state": "open"})
    else:
        prepared = api.repo("POST", "pulls", {"head": branch, "base": default_branch,
            "title": f"Prepare schema releases for contribution #{source['number']}", "body": body})
    # GITHUB_TOKEN-generated PR events can require workflow approval. Dispatch CI
    # explicitly on the bot commit so the required checks run without a PAT.
    api.repo("POST", "actions/workflows/schema-ci.yml/dispatches", {
        "ref": branch, "inputs": {"version_base_sha": plan["base_sha"]},
    })
    assert_current_source(api, source, default_branch)
    return f"Prepared PR: {prepared['html_url']}"


def run(api, root, event, event_name):
    default_branch = event["repository"]["default_branch"]
    # Concurrency can replace a pending event even with cancel-in-progress:false.
    # Every surviving run reconciles repository state, not just its trigger PR.
    # In particular, closed sources no longer occur in the open-PR listing.
    open_prs = api.pages("pulls?state=open")
    candidates = {pr["number"] for pr in open_prs if prepared_source(api, pr) is None}
    messages, errors = [], []
    for prepared in open_prs:
        number = prepared_source(api, prepared)
        if number is None:
            continue
        try:
            source = api.repo("GET", f"pulls/{number}")
            marker = MARKER.search(prepared.get("body") or "")
            if (not eligible_source(api, source, default_branch) or not marker
                    or int(marker.group(1)) != number or marker.group(2) != source["head"]["sha"]
                    or marker.group(3) != prepared["head"]["sha"]):
                api.repo("PATCH", f"pulls/{prepared['number']}", {"state": "closed"})
            if eligible_source(api, source, default_branch):
                candidates.add(number)
        except Exception as error:
            # A deleted/unavailable source must not leave a mergeable release.
            # Transport errors (including timeouts), malformed responses, and
            # cleanup failures are isolated to this source, just like HTTP errors.
            try:
                api.repo("PATCH", f"pulls/{prepared['number']}", {"state": "closed"})
            except Exception as cleanup_error:
                errors.append(f"PR #{number}: could not close prepared PR: {cleanup_error}")
            errors.append(f"PR #{number}: source could not be inspected or reconciled: {error}")
    requested = event.get("inputs", {}).get("pull_request_number")
    if requested:
        if not re.fullmatch(r"[1-9][0-9]*", requested):
            raise ValueError("pull_request_number must be a positive PR number")
        # Fetch requested PRs inside the same per-source failure boundary as
        # discovered contributions, so a failed manual lookup cannot skip others.
        candidates.add(int(requested))
    baseline_snapshot = snapshot(root, "HEAD")
    base_sha, baseline = baseline_snapshot
    origins = {base_sha: baseline}
    for number in sorted(candidates):
        try:
            source = api.repo("GET", f"pulls/{number}")
            if not eligible_source(api, source, default_branch):
                close_prepared(api, number)
                continue
            previous = existing_prepared(api, number)
            marker = MARKER.search((previous or {}).get("body") or "")
            if (previous and previous.get("merged_at") and marker
                    and int(marker.group(1)) == number and marker.group(2) == source["head"]["sha"]
                    and marker.group(3) == previous["head"]["sha"]):
                # Recover if the prepared PR's merge event was superseded too.
                api.repo("PATCH", f"pulls/{number}", {"state": "closed"})
                messages.append(f"Contribution #{number} was released; closed its input PR.")
                continue
            files = api.pages(f"pulls/{source['number']}/files")
            if not check_contribution_files(files, baseline):
                # The contributor may have withdrawn inputs after a prepared PR
                # was opened. Do not leave that obsolete release mergeable.
                close_prepared(api, source["number"])
                continue
            comparison = api.repo("GET", f"compare/{base_sha}...{source['head']['sha']}")
            origin_sha = comparison["merge_base_commit"]["sha"]
            if origin_sha not in origins:
                origins[origin_sha] = snapshot(root, origin_sha)[1]
            origin = origins[origin_sha]
            incoming = fetch_inputs(api, source, files)
            candidate = merge_inputs(origin, baseline, incoming)
            plan = plan_release(root, base_sha, candidate_files=candidate, baseline_snapshot=baseline_snapshot)
            messages.append(publish(api, root, source, plan, default_branch))
        except Exception as error:
            try:
                close_prepared(api, number)
            except Exception as cleanup_error:
                errors.append(f"PR #{number}: could not close prepared PR: {cleanup_error}")
            errors.append(f"PR #{number}: {error}")
    if errors:
        raise ValueError("\n".join(messages + errors))
    return messages or ["No open schema-only contributions need preparation."]


def main():
    try:
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
        api = GitHub(os.environ["GITHUB_REPOSITORY"], os.environ["GH_TOKEN"])
        messages = run(api, Path(__file__).resolve().parent.parent, event, os.environ["GITHUB_EVENT_NAME"])
        report = "\n".join(messages)
        print(report)
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as stream:
                stream.write(report + "\n")
        return 0
    except Exception as error:
        # Encode untrusted error text so it cannot inject Actions workflow commands.
        print("Release preparation failed: " + json.dumps(str(error)), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
