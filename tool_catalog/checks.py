"""Checked-in contracts, deterministic checks and their verification examples."""

import csv
import hashlib
import io
import json
import os
import re
import subprocess


def digest(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode("ascii")).hexdigest()


def text_schema(pattern=None, length=1024):
    schema = {"type": "string", "minLength": 1, "maxLength": length}
    if pattern:
        schema["pattern"] = pattern
    return schema


def array(item, minimum=0, maximum=4096):
    schema = {"type": "array", "items": item, "minItems": minimum}
    if maximum is not None:
        schema["maxItems"] = maximum
    return schema


def obj(**fields):
    return {"type": "object", "properties": fields, "required": list(fields),
            "additionalProperties": False}


def validate(schema, value, location="input"):
    """Validate the small JSON Schema vocabulary used by the built-in recipes."""
    kind = schema["type"]
    if kind == "object":
        if not isinstance(value, dict) or set(value) != set(schema["required"]):
            raise ValueError(f"{location} must contain exactly: {', '.join(schema['required'])}")
        for key, field in schema["properties"].items():
            validate(field, value[key], location + "." + key)
    elif kind == "array":
        if (not isinstance(value, list) or len(value) < schema["minItems"]
                or "maxItems" in schema and len(value) > schema["maxItems"]):
            raise ValueError(f"{location} must be an array within the declared bounds")
        for index, item in enumerate(value):
            validate(schema["items"], item, f"{location}[{index}]")
    elif kind == "string":
        if (not isinstance(value, str) or not schema["minLength"] <= len(value) <= schema["maxLength"]
                or "pattern" in schema and not re.fullmatch(schema["pattern"], value)):
            raise ValueError(f"Invalid {location}")
    elif kind == "integer":
        if value is None and schema.get("nullable"):
            return
        if (type(value) is not int or not schema.get("minimum", value) <= value <= schema.get("maximum", value)):
            raise ValueError(f"Invalid {location}")
    else:
        raise ValueError("Unsupported contract")


WORD = text_schema()
OID = text_schema("^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
HASH = text_schema("^[0-9a-f]{64}$")
REF = text_schema("^[a-z][a-z0-9-]{0,47}@[0-9]{1,4}\\.[0-9]{1,4}\\.[0-9]{1,4}$")
KEY = text_schema("^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")
SCOPE = "change-scope@1.0.0"
JOIN = "evidence-join@1.0.0"
CSV_ROWS = "csv-rows@1.0.0"
EXPECTED = obj(seat=KEY, tool=REF, attempt=KEY, revision=WORD, input_sha256=HASH)
MAX_CSV_ROWS = 512


def result(failed, **outputs):
    return {"disposition": "fail" if failed else "pass", "outputs": outputs}


def check_scope(args, changed):
    allowed = args["allowed"]
    for rule in allowed:
        parts = (rule[:-1] if rule.endswith("/") else rule).split("/")
        if ("\\" in rule or any(p in ("", ".", "..") for p in parts)
                or any(c in rule for c in "*?[\x00") or re.match(r"^[A-Za-z]:", rule)):
            raise ValueError("Use literal project-relative paths or directories ending in /")
    files = sorted(set(changed))
    outside = [p for p in files if not any(p == a or (a.endswith("/") and p.startswith(a))
                                          for a in allowed)]
    return result(bool(outside), changed=files, outside=outside)


def git_changes(project, base, head):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_NO_REPLACE_OBJECTS="1",
               GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="")

    def git(*args):
        command = ["git", "--no-pager", "-C", str(project), *args]
        try:
            proc = subprocess.run(command, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
        except subprocess.TimeoutExpired as error:
            raise ValueError("Git inspection timed out") from error
        if proc.returncode:
            raise ValueError("Git could not read the selected repository or commit")
        return proc.stdout

    if git("rev-parse", "--show-prefix").strip() or git("rev-parse", "--is-inside-work-tree").strip() != b"true":
        raise ValueError("Select the root of a Git working tree")
    for oid in (base, head):
        if git("rev-parse", "--verify", oid + "^{commit}").strip() != oid.encode("ascii"):
            raise ValueError("Scope checks require full commit IDs")
    raw = git("diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--ignore-submodules=none",
              "--name-only", "-z", base, head, "--")
    return [p.decode("utf-8") for p in raw.split(b"\0") if p]


def check_evidence(args, lookup, context, *, scheduled=False):
    def slot(receipt):
        owner = (receipt["seat"], receipt["tool"])
        return owner + (receipt["attempt"],) if scheduled else owner

    expected = {slot(e): e for e in args["expected"]}
    if len(expected) != len(args["expected"]):
        raise ValueError("Expected evidence slots must be unique by seat and pinned tool" +
                         (" and scheduled attempt" if scheduled else ""))
    expected_owners = {key[:2] for key in expected}
    issues, seen, receipt_ids = [], set(), set()
    for receipt_id in args["received"]:
        if scheduled and receipt_id in receipt_ids:
            issues.append("duplicate receipt " + receipt_id)
        receipt_ids.add(receipt_id)
        receipt = lookup(receipt_id)
        if receipt is None:
            issues.append("unknown receipt " + receipt_id)
            continue
        key = slot(receipt)
        label = "/".join(key)
        if key not in expected:
            kind = "stale" if scheduled and key[:2] in expected_owners else "unexpected"
            issues.append(kind + " " + label)
            continue
        if key in seen:
            issues.append("duplicate " + label)
        seen.add(key)
        if (any(receipt[field] != val for field, val in expected[key].items())
                or any(receipt[key] != context[key] for key in ("assignment", "plan_revision"))):
            issues.append("stale " + label)
        if receipt["disposition"] != "pass":
            issues.append("failed " + label)
    issues.extend("missing " + "/".join(k) for k in sorted(expected.keys() - seen))
    return result(bool(issues), issues=sorted(issues))


def check_csv_rows(args, raw):
    expected = args["expected"]
    if len(set(expected)) != len(expected):
        raise ValueError("CSV criterion expects unique row identities")
    try:
        if b"\0" in raw:
            raise ValueError("CSV observations require UTF-8 text")
        rows = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        headers = next(rows, [])
        if len(set(headers)) != len(headers) or args["column"] not in headers:
            raise ValueError("CSV requires a unique header for the approved identity column")
        column = headers.index(args["column"])
        observed = []
        for row in rows:
            if len(observed) >= MAX_CSV_ROWS or len(row) != len(headers):
                raise ValueError("CSV exceeds the row limit or has a row that disagrees with its header")
            validate(WORD, row[column], "CSV identity value")
            observed.append(row[column])
    except (csv.Error, UnicodeError) as error:
        raise ValueError("Invalid committed CSV data") from error
    identities = set(observed)
    counts = {}
    for value in observed:
        counts[value] = counts.get(value, 0) + 1
    duplicates = sorted(value for value, count in counts.items() if count > 1)
    missing = sorted(set(expected) - identities)
    unexpected = sorted(identities - set(expected))
    return result(missing or unexpected or duplicates, expected=expected, observed=observed,
                  missing=missing, unexpected=unexpected, duplicates=duplicates)


def removed_items(args):
    removed = sorted(set(args["before"]) - set(args["after"]))
    return result(bool(removed), removed=removed)


def entry(ref, description, recipe, inputs, outputs, permissions, dependencies, fixtures):
    return dict(ref=ref, description=description, recipe=recipe, inputs=inputs, outputs=outputs,
                permissions=permissions, dependencies=dependencies, fixtures=fixtures)


def case(name, args, expected, **observations):
    return dict(name=name, input=args, expected=expected, **observations)


_SCOPE_INPUT = dict(base="1" * 40, head="2" * 40, allowed=["src/"])
_WANTED = dict(seat="worker-1", tool=SCOPE, attempt="first", revision="2" * 40, input_sha256=digest(_SCOPE_INPUT))
_RECEIPT = dict(_WANTED, assignment=None, plan_revision=None, disposition="pass")
_RID = "a" * 64
_CSV_INPUT = dict(commit="2" * 40, path="review/combined.csv", column="member", expected=["m01", "m02"])
_CSV_IDENTITIES = array(WORD, maximum=MAX_CSV_ROWS)

BUILTINS = {
    SCOPE: entry(SCOPE, "Check both sides of a committed change against approved paths.", "scope",
                 obj(base=OID, head=OID, allowed=array(WORD, 1)),
                 obj(changed=array(text_schema(length=65535), maximum=None),
                     outside=array(text_schema(length=65535), maximum=None)),
                 ["read Git commit metadata and changed paths"], ["Git"],
                 [case("inside", _SCOPE_INPUT, result(False, changed=["src/a"], outside=[]), changed=["src/a"]),
                  case("sibling prefix", _SCOPE_INPUT, result(True, changed=["src-old/a"], outside=["src-old/a"]),
                       changed=["src-old/a"])]),
    JOIN: entry(JOIN, "Check stored receipts against the evidence required for review.", "join",
                obj(expected=array(EXPECTED, 1), received=array(HASH)), obj(issues=array(WORD, maximum=None)),
                ["read project receipt metadata"], [],
                [case("complete", dict(expected=[_WANTED], received=[_RID]), result(False, issues=[]),
                      receipts={_RID: _RECEIPT}),
                 case("missing", dict(expected=[_WANTED], received=[]),
                      result(True, issues=["missing worker-1/" + SCOPE]), receipts={})]),
    CSV_ROWS: entry(CSV_ROWS, "Read one committed CSV and check the exact identities in its rows.", "csv-rows",
                    obj(commit=OID, path=text_schema(length=240), column=WORD, expected=_CSV_IDENTITIES),
                    obj(expected=_CSV_IDENTITIES, observed=_CSV_IDENTITIES, missing=_CSV_IDENTITIES,
                        unexpected=_CSV_IDENTITIES, duplicates=_CSV_IDENTITIES),
                    ["read one approved committed UTF-8 CSV file"], ["Git"],
                    [case("both identities", _CSV_INPUT, result(False, expected=["m01", "m02"],
                          observed=["m01", "m02"], missing=[], unexpected=[], duplicates=[]),
                          contents="member,label\nm01,One\nm02,Two\n"),
                     case("missing and duplicated", _CSV_INPUT, result(True, expected=["m01", "m02"],
                          observed=["m01", "m01", "m03"], missing=["m02"], unexpected=["m03"], duplicates=["m01"]),
                          contents="member,label\nm01,One\nm01,Duplicate\nm03,Three\n")])
}


def candidate_entry(ref, instruction, fixtures=None):
    examples = [
        case("addition", {"before":["--format"], "after":["--format", "--quiet"]}, result(False, removed=[])),
        case("removal", {"before":["--format", "--quiet"], "after":["--quiet"]}, result(True, removed=["--format"]))]
    return entry(ref, instruction, "removed-items", obj(before=array(WORD), after=array(WORD)),
                 obj(removed=array(WORD)), ["compare supplied lists in memory"], [],
                 examples if fixtures is None else fixtures)


def test_fixtures(tool):
    checks = []
    fixtures = tool["fixtures"]
    if not isinstance(fixtures, list) or not 2 <= len(fixtures) <= 64:
        raise ValueError("Supply between 2 and 64 verification fixtures")
    for f in fixtures:
        if not isinstance(f, dict) or not isinstance(f.get("name"), str) or not isinstance(f.get("expected"), dict):
            raise ValueError("A fixture needs a name, input and expected result")
        args = f.get("input")
        validate(tool["inputs"], args)
        if tool["recipe"] == "scope":
            actual = check_scope(args, f["changed"])
        elif tool["recipe"] == "join":
            actual = check_evidence(args, f["receipts"].get, dict(assignment=None, plan_revision=None))
        elif tool["recipe"] == "csv-rows":
            actual = check_csv_rows(args, f["contents"].encode("utf-8"))
        else:
            actual = removed_items(args)
        validate(tool["outputs"], actual["outputs"])
        checks.append(dict(name=f["name"], matched=actual == f["expected"], actual=actual))
    return dict(passed=all(c["matched"] for c in checks) and
                {c["actual"]["disposition"] for c in checks} == {"pass", "fail"}, cases=checks)
