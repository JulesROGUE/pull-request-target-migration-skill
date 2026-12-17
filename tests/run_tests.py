#!/usr/bin/env python3
"""Tests for the pull-request-target-migration skill (standard library only).

Run from the repository root:  python3 tests/run_tests.py
Optional: if PyYAML is installed, the built-in YAML reader is compared with it.
"""
import glob
import json
import os
import re
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(ROOT, "skills", "pull-request-target-migration")
SCAN = os.path.join(SKILL, "scripts", "scan_workflows.py")
BEFORE = os.path.join(ROOT, "tests", "fixtures", "repo-before")
AFTER = os.path.join(ROOT, "tests", "fixtures", "repo-after")
EVALS = os.path.join(SKILL, "evals", "files")

failures = []
passed = 0


def check(cond, label):
    global passed
    if cond:
        passed += 1
    else:
        failures.append(label)
        print("FAIL:", label)


def scan(*args):
    p = subprocess.run([sys.executable, "-B", SCAN] + list(args), capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def scan_json(path):
    code, out, _err = scan(path, "--format", "json", "--fail-on", "never")
    return {os.path.basename(r["file"]): r for r in json.loads(out)}


# 1. Frontmatter and structure --------------------------------------------
with open(os.path.join(SKILL, "SKILL.md"), encoding="utf-8") as fh:
    skill_md = fh.read()
m = re.match(r"^---\n(.*?)\n---\n(.*)$", skill_md, re.S)
check(m is not None, "SKILL.md starts with a YAML frontmatter block")
front, body = m.group(1), m.group(2)
fields = dict(re.findall(r"^([a-z-]+):\s*(.*)$", front, re.M))
name = fields.get("name", "")
desc = fields.get("description", "")
check(re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name) is not None and len(name) <= 64, "name format")
check(name == os.path.basename(SKILL), "name matches folder")
check("claude" not in name and "anthropic" not in name, "name has no reserved word")
check(0 < len(desc) <= 1024, "description length %d <= 1024" % len(desc))
check(not re.search(r"<[^>]+>", desc), "description has no XML tags")
check(re.search(r"\bUse when\b", desc) is not None, "description says when to use it")
check(fields.get("license") == "MIT", "license MIT")
check(len(body.splitlines()) < 500, "body under 500 lines (%d)" % len(body.splitlines()))

# 2. Internal links -------------------------------------------------------
for md in [os.path.join(SKILL, "SKILL.md")] + glob.glob(os.path.join(SKILL, "references", "*.md")):
    with open(md, encoding="utf-8") as fh:
        text = fh.read()
    for target in re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", text):
        if target.startswith("http"):
            continue
        path = os.path.normpath(os.path.join(os.path.dirname(md), target))
        check(os.path.exists(path), "link %s -> %s exists" % (os.path.relpath(md, ROOT), target))

# 3. YAML reader vs PyYAML ------------------------------------------------
sys.path.insert(0, os.path.dirname(SCAN))
import scan_workflows as sw  # noqa: E402

yaml_files = sorted(os.path.join(d, n) for d, _s, ns in os.walk(ROOT) for n in ns
                    if n.endswith((".yml", ".yaml")) and "broken" not in n and "/.git/" not in d + "/")
check(len(yaml_files) >= 20, "found %d workflow files to compare" % len(yaml_files))
print("YAML files compared with PyYAML:", len(yaml_files))
try:
    import yaml  # type: ignore

    def norm(v):
        if isinstance(v, dict):
            return {("on" if k is True else str(k)): norm(x) for k, x in v.items()}
        if isinstance(v, list):
            return [norm(x) for x in v]
        return v

    for f in yaml_files:
        with open(f, encoding="utf-8") as fh:
            text = fh.read()
        check(norm(sw.load_yaml(text)) == norm(yaml.safe_load(text)), "YAML reader == PyYAML for %s" % os.path.relpath(f, ROOT))
except ImportError:
    print("PyYAML not installed: comparison skipped")

edge = "a: 'it''s'\nb: \"x: y\" # c\nc: [1, 'two', {d: e}]\nd: >-\n  folded\n  text\ne: |\n  line1\n\n  line3\nf:\n- x\n- y: 1\n  z: 2\n"
check(sw.load_yaml(edge) == {"a": "it's", "b": "x: y", "c": [1, "two", {"d": "e"}], "d": "folded text",
                             "e": "line1\n\nline3\n", "f": ["x", {"y": 1, "z": 2}]}, "edge-case YAML")

try:
    sw.load_yaml("jobs:\n  a:\n    steps:\n      - run: echo a: b\n")
    check(False, "unquoted ': ' rejected")
except sw.YamlError:
    check(True, "unquoted ': ' rejected")

# 4. Before: recipes and rules ------------------------------------------------
before = scan_json(BEFORE)
expect = {"coverage-comment.yml": "C", "labeler.yml": "B", "title-lint.yml": "A", "e2e.yml": "E",
          "dependabot-automerge.yml": "D"}
for f, recipe in expect.items():
    check(before[f]["recipe"] == recipe, "%s recipe %s (got %s)" % (f, recipe, before[f]["recipe"]))


def rules(f):
    return {(x["rule"], x["severity"]) for x in before[f]["findings"]}


check(("PRT011", "high") in rules("coverage-comment.yml"), "coverage: PRT011 high")
check(any(x["rule"] == "PRT011" and x["line"] == 14 for x in before["coverage-comment.yml"]["findings"]), "coverage: PRT011 on line 14")
check(("PRT020", "high") in rules("title-lint.yml"), "title-lint: PRT020 high")
check(any(x["rule"] == "PRT020" and x["line"] == 14 for x in before["title-lint.yml"]["findings"]), "title-lint: PRT020 on line 14")
check(("PRT011", "high") in rules("e2e.yml") and "STAGING_API_KEY" in before["e2e.yml"]["uses_secrets"], "e2e: PRT011 + secret")
check({"PRT052", "PRT020", "PRT080", "PRT081", "PRT030"} <= {r for r, _s in rules("report.yml")}, "report: workflow_run rules")
check(("PRT000", "high") in rules("broken.yml"), "broken: PRT000")
check(before["ci.yml"]["findings"] == [], "ci.yml: no finding")
check(("PRT032", "low") in rules("labeler.yml"), "labeler: PRT032 low (no top-level permissions)")
check(all(r["file"].startswith(".github/workflows/") for r in before.values()), "repo-relative display paths")
code, _o, _e = scan(BEFORE)
check(code == 1, "before: exit 1 with default --fail-on high")

# 5. After: verification loop passes -----------------------------------------
code, out, _e = scan(AFTER, "--fail-on", "medium")
check(code == 0, "after: exit 0 with --fail-on medium")
check("Allowlist candidates" in out and "labeler.yml" in out, "after: labeler listed for the policy")

# 6. Eval fixtures ----------------------------------------------------------
ev = scan_json(os.path.join(EVALS, "report-repo"))
check({"PRT080", "PRT052", "PRT020", "PRT081"} <= {x["rule"] for x in ev["report.yml"]["findings"]}, "eval report-repo rules")
ev = scan_json(os.path.join(EVALS, "labeler-repo"))
check(ev["labeler.yml"]["recipe"] == "B" and ev["title-lint.yml"]["recipe"] == "A", "eval labeler-repo recipes")

# 7. Errors -----------------------------------------------------------------------
code, _o, err = scan(os.path.join(ROOT, "does-not-exist"))
check(code == 2 and "path not found" in err, "missing path: exit 2 + message")
with tempfile.TemporaryDirectory() as tmp:
    code, _o, err = scan(tmp)
    check(code == 2 and "no .yml" in err, "empty folder: exit 2 + message")
    bad = os.path.join(tmp, "latin1.yml")
    with open(bad, "wb") as fh:
        fh.write("name: caf\xe9\n".encode("latin-1"))
    code, out, _e = scan(bad)
    check(code == 1 and "PRT000" in out, "non UTF-8 file: PRT000")

print("\n%d passed, %d failed" % (passed, len(failures)))
sys.exit(1 if failures else 0)
