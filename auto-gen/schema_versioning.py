"""Conservative, deterministic version decisions; no network or file writes."""

from decimal import Decimal
import json


ANNOTATIONS = {"title", "description", "$comment", "examples"}
MAP_SCHEMAS = {"properties", "patternProperties", "$defs", "definitions", "dependentSchemas"}
SINGLE_SCHEMAS = {
    "items", "additionalProperties", "unevaluatedProperties", "unevaluatedItems",
    "contains", "propertyNames", "not", "if", "then", "else", "additionalItems",
}
ARRAY_SCHEMAS = {"allOf", "anyOf", "oneOf", "prefixItems"}
COMPLEX = {
    "$ref", "$dynamicRef", "$recursiveRef", "$defs", "definitions", "allOf",
    "anyOf", "oneOf", "not", "if", "then", "else", "contains", "dependentSchemas",
    "dependencies", "patternProperties", "unevaluatedProperties", "unevaluatedItems",
}
REFERENCES = {"$ref", "$dynamicRef", "$recursiveRef"}
LEVELS = {"none": 0, "patch": 1, "minor": 2, "major": 3}
MISSING = object()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def decimal_bound(value):
    """Compare the exact decimal value emitted in JSON, not a float's binary payload."""
    return Decimal(canonical(value))


def content(schema):
    """Only root release bookkeeping is excluded, never user properties named version/$id."""
    return {key: value for key, value in schema.items() if key not in {"version", "$id"}}


def children(schema):
    if not isinstance(schema, dict):
        return []
    result = []
    for key, value in schema.items():
        if key in MAP_SCHEMAS and isinstance(value, dict):
            result.extend((f"{key}/{name}", node) for name, node in value.items())
        elif key in SINGLE_SCHEMAS and isinstance(value, (dict, bool)):
            result.append((key, value))
        elif key in ARRAY_SCHEMAS and isinstance(value, list):
            result.extend((f"{key}/{index}", node) for index, node in enumerate(value))
    return result


def validation_view(schema):
    if not isinstance(schema, dict):
        return schema
    result = {}
    for key, value in schema.items():
        if key in ANNOTATIONS:
            continue
        if key in MAP_SCHEMAS and isinstance(value, dict):
            value = {name: validation_view(node) for name, node in value.items()}
        elif key in SINGLE_SCHEMAS and isinstance(value, (dict, bool)):
            value = validation_view(value)
        elif key in ARRAY_SCHEMAS and isinstance(value, list):
            value = [validation_view(node) for node in value]
        elif key in {"required", "enum", "type"} and isinstance(value, list):
            value = sorted(value, key=canonical)
        result[key] = value
    return result


def has_complex(schema):
    return isinstance(schema, dict) and (
        bool(COMPLEX.intersection(schema)) or any(has_complex(node) for _, node in children(schema))
    )


def has_references(schema):
    return isinstance(schema, dict) and (
        bool(REFERENCES.intersection(schema)) or any(has_references(node) for _, node in children(schema))
    )


def changed_descriptions(old, new, path=""):
    if not isinstance(old, dict) or not isinstance(new, dict):
        return []
    result = []
    before, after = old.get("description", ""), new.get("description", "")
    if " ".join(before.split()) != " ".join(after.split()):
        result.append(f"{path}/description: scientific meaning may have changed")
    old_children, new_children = dict(children(old)), dict(children(new))
    for key in old_children.keys() & new_children.keys():
        result.extend(changed_descriptions(old_children[key], new_children[key], f"{path}/{key}"))
    return result


def classify(old, new):
    old, new = content(old), content(new)
    if canonical(old) == canonical(new):
        return {"bump": "none", "reasons": ["Schema content is unchanged (formatting/bookkeeping ignored)"]}
    # References can target arbitrary locations, including schema-valued data
    # inside examples. Do not discard annotations before accounting for them.
    # Without resolving the entire reference graph, even annotation edits are
    # uncertain. Keep them on the agreed conservative major-version path.
    if has_references(old) or has_references(new):
        return {"bump": "major", "reasons": [
            "Conservative fallback: references may target changed annotations or other schema content"
        ]}
    semantic = changed_descriptions(old, new)
    if semantic:
        return {"bump": "major", "reasons": semantic}
    before, after = validation_view(old), validation_view(new)
    if canonical(before) == canonical(after):
        return {"bump": "patch", "reasons": ["Only presentation annotations or equivalent set ordering changed"]}
    if has_complex(old) or has_complex(new):
        return {"bump": "major", "reasons": [
            "Conservative fallback: validation changed in a schema with references, composition, or evaluation-dependent rules"
        ]}
    decisions = []

    def record(level, path, reason):
        decisions.append((level, f"{path or '/'}: {reason}"))

    def walk(a, b, path=""):
        if canonical(a) == canonical(b):
            return
        if not isinstance(a, dict) or not isinstance(b, dict):
            record("major", path, "Conservative fallback for a changed boolean/schema structure")
            return
        for key in sorted(a.keys() | b.keys()):
            x, y = a.get(key, MISSING), b.get(key, MISSING)
            if x is not MISSING and y is not MISSING and canonical(x) == canonical(y):
                continue
            location = f"{path}/{key}"
            if key == "properties" and isinstance(x, dict) and isinstance(y, dict):
                for name in sorted(x.keys() | y.keys()):
                    if name not in y:
                        record("major", location + "/" + name, "A documented field was removed")
                    elif name not in x:
                        if a.get("additionalProperties") is False and name not in b.get("required", []):
                            record("minor", location + "/" + name, "Optional field extends a previously closed object")
                        else:
                            record("major", location + "/" + name, "Conservative fallback: a new field may constrain previously accepted data")
                    else:
                        walk(x[name], y[name], location + "/" + name)
            elif key in {"items", "additionalProperties"} and isinstance(x, dict) and isinstance(y, dict):
                walk(x, y, location)
            elif key == "required":
                record("minor" if set(b.get(key, [])) <= set(a.get(key, [])) else "major",
                       location, "Required fields were relaxed or strengthened")
            elif key == "enum" and isinstance(x, list) and isinstance(y, list):
                record("minor" if {canonical(v) for v in x} <= {canonical(v) for v in y} else "major",
                       location, "Allowed enum values were expanded or narrowed")
            elif key == "type" and x is not MISSING and y is not MISSING:
                def types(value):
                    values = set(value if isinstance(value, list) else [value])
                    if "number" in values:
                        values.add("integer")
                    return values
                record("minor" if types(x) <= types(y) else "major", location, "Accepted types were expanded or narrowed")
            elif key in {"minimum", "exclusiveMinimum", "minLength", "minItems", "minProperties"}:
                record("minor" if y is MISSING or (x is not MISSING and decimal_bound(y) <= decimal_bound(x)) else "major",
                       location, "Lower bound was relaxed or strengthened")
            elif key in {"maximum", "exclusiveMaximum", "maxLength", "maxItems", "maxProperties"}:
                record("minor" if y is MISSING or (x is not MISSING and decimal_bound(y) >= decimal_bound(x)) else "major",
                       location, "Upper bound was relaxed or strengthened")
            elif key == "uniqueItems":
                record("minor" if not b.get(key, False) else "major", location, "Array uniqueness requirement changed")
            elif key == "additionalProperties" and x is False and y is True:
                record("minor", location, "Additional properties are now permitted")
            else:
                record("major", location, "Conservative fallback: compatibility is not established for this change")

    walk(before, after)
    level = max((level for level, _ in decisions), key=LEVELS.get)
    return {"bump": level, "reasons": [reason for _, reason in decisions]}


def increment(version, bump):
    if "-" in version:
        raise ValueError("Automatic versioning requires a stable baseline, not a prerelease")
    major, minor, patch = map(int, version.split("."))
    return {
        "none": version, "patch": f"{major}.{minor}.{patch + 1}",
        "minor": f"{major}.{minor + 1}.0", "major": f"{major + 1}.0.0",
    }[bump]
