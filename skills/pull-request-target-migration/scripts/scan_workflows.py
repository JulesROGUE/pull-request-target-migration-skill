#!/usr/bin/env python3
"""Offline scanner for pull_request_target / workflow_run migrations.

Reads every workflow in .github/workflows (or the files/dirs given), flags
pwn-request patterns and suggests a migration recipe (A-E) for each
pull_request_target workflow. Python 3.8+ standard library only, no network.

Usage:
  python3 scan_workflows.py [PATH ...] [--format md|json] [--fail-on high|medium|low|never]

PATH is a repository root, a workflows directory or a workflow file
(default: current directory). Exit codes: 0 = nothing at or above the
--fail-on level, 1 = findings at or above it, 2 = usage error.
"""
import argparse
import json
import os
import re
import sys

SEVERITIES = ["high", "medium", "low", "info"]
SEV_RANK = {s: i for i, s in enumerate(SEVERITIES)}

# ---------------------------------------------------------------------------
# Minimal YAML reader (block/flow collections, quoted/plain/block scalars,
# anchors and aliases). Enough for workflow files; keeps line numbers.
# ---------------------------------------------------------------------------


class LDict(dict):
    """dict that remembers the 1-based line of the mapping and of each key."""

    def __init__(self, line=0):
        super().__init__()
        self.line = line
        self.key_lines = {}


class YamlError(Exception):
    pass


def _indent(s):
    return len(s) - len(s.lstrip(" "))


def _strip_comment(s):
    """Remove a trailing ' #comment' outside quotes."""
    quote = None
    for i, ch in enumerate(s):
        if quote:
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            if i == 0 or s[i - 1] in " [{,:":
                quote = ch
        elif ch == "#" and (i == 0 or s[i - 1] in " \t"):
            return s[:i].rstrip()
    return s.rstrip()


def _split_key(c):
    """Split 'key: value' -> (key, value) or (None, None)."""
    if c[:1] in ("'", '"'):
        q = c[0]
        end = c.find(q, 1)
        if end > 0 and c[end + 1:end + 2] == ":" and (len(c) == end + 2 or c[end + 2] in " \t"):
            return c[1:end], c[end + 2:].strip()
        return None, None
    m = re.match(r"^([^\s'\"#\[\]{},][^#]*?)\s*:(?:[ \t]+(.*)|$)", c)
    if not m:
        return None, None
    return m.group(1).strip(), (m.group(2) or "").strip()


def _unquote(v):
    if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
        inner = v[1:-1]
        if v[0] == "'":
            return inner.replace("''", "'")
        return bytes(inner, "utf-8").decode("unicode_escape") if "\\" in inner else inner
    return v


def _plain(v):
    if v in ("", "~", "null", "Null", "NULL"):
        return None
    if v in ("true", "True", "TRUE"):
        return True
    if v in ("false", "False", "FALSE"):
        return False
    if re.fullmatch(r"[-+]?\d+", v):
        return int(v)
    return v


def _parse_flow(s):
    """Parse a flow collection or scalar such as [a, 'b', {c: d}]."""
    pos = 0

    def ws():
        nonlocal pos
        while pos < len(s) and s[pos] in " \t\n":
            pos += 1

    def scalar(stop):
        nonlocal pos
        ws()
        if pos < len(s) and s[pos] in ("'", '"'):
            q = s[pos]
            end = pos + 1
            while end < len(s):
                if s[end] == q:
                    if q == "'" and end + 1 < len(s) and s[end + 1] == "'":
                        end += 2
                        continue
                    break
                if q == '"' and s[end] == "\\":
                    end += 1
                end += 1
            val = _unquote(s[pos:end + 1])
            pos = end + 1
            return val
        start = pos
        while pos < len(s) and s[pos] not in stop:
            pos += 1
        return _plain(s[start:pos].strip())

    def node():
        nonlocal pos
        ws()
        if pos < len(s) and s[pos] == "[":
            pos += 1
            out = []
            while True:
                ws()
                if pos >= len(s):
                    raise YamlError("unterminated [")
                if s[pos] == "]":
                    pos += 1
                    return out
                out.append(node())
                ws()
                if pos < len(s) and s[pos] == ",":
                    pos += 1
        if pos < len(s) and s[pos] == "{":
            pos += 1
            out = LDict()
            while True:
                ws()
                if pos >= len(s):
                    raise YamlError("unterminated {")
                if s[pos] == "}":
                    pos += 1
                    return out
                k = scalar(":,}")
                ws()
                v = None
                if pos < len(s) and s[pos] == ":":
                    pos += 1
                    v = node()
                out[str(k)] = v
                ws()
                if pos < len(s) and s[pos] == ",":
                    pos += 1
        return scalar(",]}")

    return node()


class MiniYaml:
    def __init__(self, text):
        self.lines = text.replace("\t", "  ").splitlines()
        self.i = 0
        self.anchors = {}

    def eof(self):
        return self.i >= len(self.lines)

    def skip_blank(self):
        while not self.eof():
            st = self.lines[self.i].strip()
            if st == "" or st.startswith("#") or st in ("---", "..."):
                self.i += 1
            else:
                break

    @staticmethod
    def is_seq(c):
        return c == "-" or c.startswith("- ")

    def parse(self):
        self.skip_blank()
        if self.eof():
            return None
        return self.block(_indent(self.lines[self.i]))

    def block(self, ind):
        self.skip_blank()
        if self.eof():
            return None
        line = self.lines[self.i]
        li = _indent(line)
        if li < ind:
            return None
        c = line.strip()
        if self.is_seq(c):
            return self.seq(li)
        key, _ = _split_key(_strip_comment(c))
        if key is None:
            self.i += 1
            return self.value(_strip_comment(c), li - 1)
        return self.mapping(li)

    def seq(self, ind):
        out = []
        while True:
            self.skip_blank()
            if self.eof():
                break
            line = self.lines[self.i]
            li = _indent(line)
            c = line.strip()
            if li != ind or not self.is_seq(c):
                break
            rest = c[1:].lstrip()
            col = li + (len(c) - len(rest))
            if rest == "" or rest.startswith("#"):
                self.i += 1
                out.append(self.block(ind + 1))
                continue
            key, _ = _split_key(_strip_comment(rest))
            if key is not None and not rest.startswith(("[", "{")):
                self.lines[self.i] = " " * col + rest
                out.append(self.mapping(col))
            else:
                self.i += 1
                out.append(self.value(_strip_comment(rest), ind))
        return out

    def mapping(self, ind):
        out = LDict(self.i + 1)
        while True:
            self.skip_blank()
            if self.eof():
                break
            line = self.lines[self.i]
            li = _indent(line)
            c = line.strip()
            if li != ind or self.is_seq(c):
                break
            key, rest = _split_key(_strip_comment(c))
            if key is None:
                raise YamlError("line %d: expected 'key: value'" % (self.i + 1))
            lineno = self.i + 1
            self.i += 1
            anchor = None
            m = re.match(r"^&([^\s]+)\s*(.*)$", rest)
            if m:
                anchor, rest = m.group(1), m.group(2)
            if rest == "":
                self.skip_blank()
                val = None
                if not self.eof():
                    nl = self.lines[self.i]
                    ni = _indent(nl)
                    if ni > ind:
                        val = self.block(ni)
                    elif ni == ind and self.is_seq(nl.strip()):
                        val = self.seq(ind)
            else:
                val = self.value(rest, ind)
            if anchor:
                self.anchors[anchor] = val
            if key == "<<" and isinstance(val, dict):
                for k2, v2 in val.items():
                    out.setdefault(k2, v2)
                    out.key_lines.setdefault(k2, lineno)
                continue
            out[key] = val
            out.key_lines[key] = lineno
        return out

    def value(self, rest, ind):
        """Scalar or flow value that starts on the current (already consumed) line."""
        if rest.startswith("*"):
            name = rest[1:].strip()
            if name not in self.anchors:
                raise YamlError("line %d: unknown alias *%s" % (self.i, name))
            return self.anchors[name]
        if re.match(r"^[|>][0-9+-]*$", rest):
            return self.block_scalar(rest, ind)
        if rest[:1] in ("[", "{"):
            text = rest
            while text.count("[") + text.count("{") > text.count("]") + text.count("}") and not self.eof():
                text += " " + _strip_comment(self.lines[self.i].strip())
                self.i += 1
            return _parse_flow(text)
        if rest[:1] in ("'", '"'):
            q = rest[0]
            text = rest
            while not self.eof() and not self._closed(text, q):
                text += " " + self.lines[self.i].strip()
                self.i += 1
            return _unquote(text.strip())
        parts = [rest]
        start_line = self.i
        while not self.eof():
            nl = self.lines[self.i]
            st = nl.strip()
            if st == "" or st.startswith("#") or _indent(nl) <= ind:
                break
            parts.append(_strip_comment(st))
            self.i += 1
        for n, part in enumerate(parts):
            if re.search(r":(?:\s|$)", part):
                raise YamlError("line %d: unquoted value contains ': ' (GitHub rejects this file; "
                                "quote the value or use a block scalar 'run: |')" % (start_line + n))
        return _plain(" ".join(parts))

    @staticmethod
    def _closed(text, q):
        body = text[1:]
        if q == "'":
            body = body.replace("''", "")
        else:
            body = re.sub(r"\\.", "", body)
        return q in body

    def block_scalar(self, header, ind):
        style = header[0]
        chomp = "-" if "-" in header else ("+" if "+" in header else "")
        raw = []
        block_ind = None
        while not self.eof():
            nl = self.lines[self.i]
            if nl.strip() == "":
                raw.append("")
                self.i += 1
                continue
            ni = _indent(nl)
            if ni <= ind:
                break
            if block_ind is None:
                block_ind = ni
            if ni < block_ind:
                break
            raw.append(nl[block_ind:])
            self.i += 1
        while raw and raw[-1] == "" and chomp != "+":
            raw.pop()
        if style == "|":
            text = "\n".join(raw)
        else:
            text = re.sub(r"(?<!\n)\n(?!\n)", " ", "\n".join(raw))
        return text if chomp == "-" else text + "\n"


def load_yaml(text):
    return MiniYaml(text).parse()


# ---------------------------------------------------------------------------
# Workflow analysis
# ---------------------------------------------------------------------------

PRIVILEGED = ("pull_request_target", "workflow_run")
FIRST_PARTY_OWNERS = ("actions", "github", "dependabot")

UNTRUSTED_EXPR = re.compile(
    r"github\.head_ref|github\.event\.(?:"
    r"pull_request\.(?:title|body|head\.(?:ref|label|repo\.default_branch))"
    r"|issue\.(?:title|body)|comment\.body|review\.body|review_comment\.body"
    r"|workflow_run\.(?:head_branch|display_title|head_commit\.(?:message|author\.(?:name|email)))"
    r"|head_commit\.(?:message|author\.(?:name|email))|commits\b|pages\b"
    r"|discussion\.(?:title|body)|discussion_comment\.body)"
)
EXPR = re.compile(r"\$\{\{(.*?)\}\}", re.S)
PR_HEAD_REF = re.compile(
    r"pull_request\.head\.(?:sha|ref)|pull_request\.merge_commit_sha|github\.head_ref"
    r"|refs/pull/|workflow_run\.head_(?:sha|branch)|head\.repo\.full_name|head_repository\.full_name"
)
FETCH_PR_CODE = re.compile(r"\bgh\s+pr\s+checkout\b|git\s+fetch\b[^\n]*\bpull/|git\s+(?:checkout|switch)\b[^\n]*\$\{\{[^}]*head")
EXEC_CMD = re.compile(
    r"\b(?:npm|npx|yarn|pnpm|bun|node|deno|make|cmake|pip3?|python3?|pytest|tox|poetry|uv|"
    r"dotnet|msbuild|mvn|gradle|gradlew|cargo|go|ruby|bundle|rake|composer|php|"
    r"bash|sh|zsh|pwsh|source|docker|ant|sbt|swift|flutter|dart|mix|rebar3|cabal|stack)\b"
    r"|(?:^|[;&|(]\s*)\./[\w./-]+|\bchmod\s+\+x",
    re.M,
)
RUNS_FILE = re.compile(
    r"(?:^|[;&|(]\s*)\./[\w./-]+|\b(?:bash|sh|zsh|source|python3?|node|pwsh)\s+[\w./-]+|\bchmod\s+\+x",
    re.M,
)
EXEC_ACTION = re.compile(r"build|test|lint|install|compile|gradle|maven|cypress|playwright", re.I)
WRITE_ACTIONS = re.compile(
    r"^(?:actions/github-script|actions/labeler|actions/first-interaction|actions/stale"
    r"|peter-evans/(?:create-or-update-comment|create-pull-request|find-comment)"
    r"|marocchino/sticky-pull-request-comment|thollander/actions-comment-pull-request"
    r"|mshick/add-pr-comment|actions-ecosystem/action-(?:add|remove)-labels"
    r"|actions-cool/[\w-]+|codecov/codecov-action)\b",
    re.I,
)
WRITE_CLI = re.compile(
    r"\bgh\s+(?:pr\s+(?:comment|edit|review|merge|close|ready)|issue\s+(?:comment|edit|close)|label\b|release\b|workflow\s+run)"
    r"|\bgh\s+api\b[^\n]*(?:-X\s*|--method\s+)(?:POST|PATCH|PUT|DELETE)"
)
DOWNLOAD_ARTIFACT = re.compile(
    r"^(?:actions/download-artifact|dawidd6/action-download-artifact)\b|\bgh\s+run\s+download\b", re.I
)
VALIDATION_HINT = re.compile(
    r"\^\[0-9\]|\^\\d|\[\[:digit:\]\]|Number\.isInteger|parseInt|isdigit|=~|\^\[0-9a-f\]|grep\s+-[A-Za-z]*[Eqx]"
)
SHA_PIN = re.compile(r"@[0-9a-f]{40}$")


def as_events(on):
    """Normalise the 'on' value to {event: config}."""
    if on is None:
        return {}
    if isinstance(on, str):
        return {on: None}
    if isinstance(on, list):
        return {str(e): None for e in on}
    if isinstance(on, dict):
        return {str(k): v for k, v in on.items()}
    return {}


def text_of(v):
    """All keys and scalar values of a node, one per line (no escaping)."""
    if v is None:
        return ""
    if isinstance(v, dict):
        return "\n".join("%s\n%s" % (k, text_of(x)) for k, x in v.items())
    if isinstance(v, list):
        return "\n".join(text_of(x) for x in v)
    return str(v)


def line_in_block(holder, key, body, offset, raw):
    """1-based line of a match inside a (possibly multi-line) scalar value."""
    base = getattr(holder, "key_lines", {}).get(key, getattr(holder, "line", 0))
    extra = body[:offset].count("\n")
    if 0 < base <= len(raw) and re.search(r":\s*[|>][0-9+-]*\s*(?:#.*)?$", raw[base - 1]):
        extra += 1  # block scalars start on the line after the key
    return base + extra


class Finding:
    def __init__(self, rule, severity, line, message, fix):
        self.rule, self.severity, self.line, self.message, self.fix = rule, severity, line, message, fix

    def as_dict(self):
        return {"rule": self.rule, "severity": self.severity, "line": self.line,
                "message": self.message, "fix": self.fix}


def permission_writes(perm):
    """Return (explicit, write_scopes) for a permissions value."""
    if perm is None:
        return False, []
    if isinstance(perm, str):
        if perm == "write-all":
            return True, ["write-all"]
        return True, []
    if isinstance(perm, dict):
        return True, sorted(k for k, v in perm.items() if str(v) == "write")
    return True, []


def analyse(path, text):
    findings = []
    raw = text.splitlines()
    info = {"file": path, "name": None, "events": [], "recipe": None, "recipe_reason": None,
            "needs_policy": False}
    try:
        doc = load_yaml(text)
    except (YamlError, RecursionError, ValueError, IndexError) as exc:
        findings.append(Finding("PRT000", "high", 0, "Could not parse the workflow (%s)." % exc,
                                "Fix the YAML or review this file by hand with references/findings.md."))
        return info, findings
    if not isinstance(doc, dict):
        findings.append(Finding("PRT000", "high", 0, "Not a workflow mapping.",
                                "Check that the file is a GitHub Actions workflow."))
        return info, findings

    info["name"] = doc.get("name") if isinstance(doc.get("name"), str) else None
    events = as_events(doc.get("on", doc.get(True)))
    info["events"] = sorted(events)
    on_line = getattr(doc, "key_lines", {}).get("on", 1)
    privileged = [e for e in events if e in PRIVILEGED]
    is_prt = "pull_request_target" in events
    is_wfr = "workflow_run" in events
    top_perm_explicit, top_writes = permission_writes(doc.get("permissions"))
    jobs = doc.get("jobs") if isinstance(doc.get("jobs"), dict) else {}

    if is_prt:
        findings.append(Finding(
            "PRT001", "info", on_line,
            "Uses pull_request_target: since 2026-12-02 public repositories block this trigger "
            "unless an Actions event policy explicitly allows this workflow file.",
            "Pick a recipe (A-E) from the report; allowlist the exact file only if recipe B applies."))

    if "issue_comment" in events:
        findings.append(Finding(
            "PRT060", "info", on_line,
            "issue_comment runs with secrets and a write token and is not covered by the December 2026 block.",
            "Never check out or run PR code from a comment trigger without a maintainer check on the commenter."))

    if privileged and not top_perm_explicit and any(
            not permission_writes(j.get("permissions"))[0] for j in jobs.values() if isinstance(j, dict)):
        findings.append(Finding(
            "PRT030", "medium", on_line,
            "Privileged workflow without explicit permissions: the token may get the repository default (often read/write).",
            "Add 'permissions: {}' at the top and grant only the scopes each job needs."))
    elif privileged and not top_perm_explicit:
        findings.append(Finding(
            "PRT032", "low", on_line,
            "Privileged workflow without top-level permissions (each job sets its own).",
            "Add 'permissions: {}' at the top so a new job never inherits the repository default."))
    if privileged and top_writes:
        findings.append(Finding(
            "PRT031", "medium", getattr(doc, "key_lines", {}).get("permissions", on_line),
            "Workflow-level write permissions in a privileged workflow: %s." % ", ".join(top_writes),
            "Move write scopes to the single job that needs them."))

    uses_secrets = set()
    needs_write = bool(top_writes)
    runs_pr_code = False
    secret_and_code_same_job = False
    dependabot_jobs = 0
    wfr_names = []
    if is_wfr and isinstance(events.get("workflow_run"), dict):
        w = events["workflow_run"].get("workflows")
        wfr_names = [w] if isinstance(w, str) else [str(x) for x in (w or [])]
    info["workflow_run_targets"] = wfr_names

    whole = text
    for m in re.finditer(r"secrets\.([A-Za-z_][A-Za-z0-9_]*)", whole):
        if m.group(1) != "GITHUB_TOKEN":
            uses_secrets.add(m.group(1))
    if re.search(r"secrets:\s*inherit", whole):
        uses_secrets.add("(inherit)")

    for job_id, job in jobs.items():
        if not isinstance(job, dict):
            continue
        job_line = getattr(jobs, "key_lines", {}).get(job_id, 0)
        j_explicit, j_writes = permission_writes(job.get("permissions"))
        if j_writes:
            needs_write = True
        job_if = text_of(job.get("if"))
        if "dependabot[bot]" in job_if:
            dependabot_jobs += 1
        if isinstance(job.get("uses"), str) and privileged:
            findings.append(Finding(
                "PRT041", "medium", job_line,
                "Job '%s' calls a reusable workflow (%s) from a privileged trigger." % (job_id, job["uses"]),
                "Scan the called workflow too; pass only the secrets it needs instead of 'secrets: inherit'."))
        steps = job.get("steps") if isinstance(job.get("steps"), list) else []
        pr_checkout_line = None
        pr_code_present = False
        job_secrets = bool(re.search(r"secrets\.(?!GITHUB_TOKEN\b)", text_of(job)))
        downloaded = False
        for step in steps:
            if not isinstance(step, dict):
                continue
            sline = getattr(step, "line", job_line)
            uses = step.get("uses") if isinstance(step.get("uses"), str) else ""
            run = step.get("run") if isinstance(step.get("run"), str) else ""
            with_ = step.get("with") if isinstance(step.get("with"), dict) else {}
            # --- untrusted expressions in run / github-script
            for key, body in (("run", run), ("script", text_of(with_.get("script")) if uses.startswith("actions/github-script") else "")):
                if not body:
                    continue
                holder = step if key == "run" else with_
                for em in EXPR.finditer(body):
                    if UNTRUSTED_EXPR.search(em.group(1)):
                        sev = "high" if privileged or "issue_comment" in events else "medium"
                        findings.append(Finding(
                            "PRT020", sev, line_in_block(holder, key, body, em.start(), raw),
                            "Untrusted value interpolated in %s: ${{%s}}" % (key, em.group(1)),
                            "Pass it through env: (e.g. TITLE: ${{ github.event.pull_request.title }}) and use \"$TITLE\"."))
            # --- writes
            if uses and WRITE_ACTIONS.search(uses):
                needs_write = True
            if run and WRITE_CLI.search(run):
                needs_write = True
            # --- does this step execute code from the pull request checked out earlier?
            if pr_code_present:
                if (run and EXEC_CMD.search(run)) or uses.startswith("./") or (
                        uses and not uses.lower().startswith("actions/checkout") and EXEC_ACTION.search(uses)
                        and not WRITE_ACTIONS.search(uses)):
                    runs_pr_code = True
                    secret_and_code_same_job = secret_and_code_same_job or job_secrets
            # --- checkout of PR code
            if uses.lower().startswith("actions/checkout"):
                ref = text_of(with_.get("ref")) + " " + text_of(with_.get("repository"))
                if str(with_.get("allow-unsafe-pr-checkout")).lower() == "true":
                    findings.append(Finding(
                        "PRT012", "high", getattr(with_, "key_lines", {}).get("allow-unsafe-pr-checkout", sline),
                        "allow-unsafe-pr-checkout: true disables the checkout guard against fork code.",
                        "Remove it unless the checked-out files are only read as data; document why otherwise."))
                if privileged and PR_HEAD_REF.search(ref):
                    pr_checkout_line = pr_checkout_line or getattr(with_, "key_lines", {}).get("ref", sline)
                    pr_code_present = True
                if privileged and str(with_.get("persist-credentials")).lower() != "false":
                    findings.append(Finding(
                        "PRT070", "low", sline,
                        "actions/checkout in a privileged workflow keeps the token in .git/config.",
                        "Add 'persist-credentials: false'."))
            fm = FETCH_PR_CODE.search(run) if (privileged and run) else None
            if fm:
                pr_checkout_line = pr_checkout_line or line_in_block(step, "run", run, fm.start(), raw)
                pr_code_present = True
                if EXEC_CMD.search(run[fm.end():]):
                    runs_pr_code = True
                    secret_and_code_same_job = secret_and_code_same_job or job_secrets
            # --- artifacts from other runs are untrusted data
            if privileged and ((uses and DOWNLOAD_ARTIFACT.search(uses)) or (run and DOWNLOAD_ARTIFACT.search(run))):
                downloaded = True
            elif downloaded and run and RUNS_FILE.search(run):
                findings.append(Finding(
                    "PRT052", "high", step.key_lines.get("run", sline),
                    "A step after an artifact download may execute files that came from an untrusted run.",
                    "Treat artifacts as data only: parse and validate them, never execute them."))
            # --- pinning
            if privileged and uses and "@" in uses and not uses.startswith(("./", "docker://")):
                if not SHA_PIN.search(uses):
                    owner = uses.split("/")[0].lower()
                    first = owner in FIRST_PARTY_OWNERS
                    findings.append(Finding(
                        "PRT040", "low" if first else "medium", sline,
                        "Action not pinned to a full commit SHA in a privileged workflow: %s" % uses,
                        "Pin to the 40-character commit SHA and keep the version as a comment."))
        if pr_checkout_line:
            if runs_pr_code:
                findings.append(Finding(
                    "PRT011", "high", pr_checkout_line,
                    "Job '%s' checks out pull request code and then runs it with %s (pwn request)." % (
                        job_id, "secrets and a privileged token" if job_secrets else "a privileged token"),
                    "Move the build/test to a pull_request workflow (recipe C) or require a maintainer-approved run (recipe E)."))
            else:
                findings.append(Finding(
                    "PRT010", "medium", pr_checkout_line,
                    "Job '%s' checks out pull request code in a privileged workflow." % job_id,
                    "Make sure the files are only read as data, or drop the checkout."))
        if downloaded and is_wfr:
            body = text_of(job)
            if not VALIDATION_HINT.search(body):
                findings.append(Finding(
                    "PRT051", "medium", job_line,
                    "Job '%s' uses an artifact from another run without visible validation." % job_id,
                    "Validate every value (digits-only PR number, 40-hex SHA, numbers in range) before use."))
        if is_wfr and "workflow_run.pull_requests" in text_of(job):
            findings.append(Finding(
                "PRT081", "medium", job_line,
                "github.event.workflow_run.pull_requests is empty for pull requests from forks.",
                "Pass the PR number through the artifact and check it against workflow_run.head_sha."))

    info["uses_secrets"] = sorted(uses_secrets)
    info["needs_write"] = needs_write
    info["runs_pr_code"] = runs_pr_code

    if is_prt:
        if dependabot_jobs and dependabot_jobs == len([j for j in jobs.values() if isinstance(j, dict)]):
            recipe, why = "D", "only runs for Dependabot pull requests"
        elif runs_pr_code and secret_and_code_same_job:
            recipe, why = "E", "runs pull request code in a job that also holds secrets: needs a human decision"
        elif runs_pr_code:
            recipe, why = "C", "runs pull request code and then writes back with a privileged token"
        elif needs_write or uses_secrets:
            recipe, why = "B", "needs a write token or secrets but does not run pull request code"
        else:
            recipe, why = "A", "no write access, secret or PR-code execution detected"
        info["recipe"], info["recipe_reason"] = recipe, why
        info["needs_policy"] = recipe == "B"
    return info, findings


def collect(paths):
    """Return [(path_on_disk, path_to_display)]; display paths are repo-relative."""
    files = []
    for p in paths:
        if os.path.isfile(p):
            files.append((p, p))
            continue
        if not os.path.isdir(p):
            raise FileNotFoundError(p)
        wf = os.path.join(p, ".github", "workflows")
        base = wf if os.path.isdir(wf) else p
        norm = os.path.normpath(os.path.abspath(base)).replace(os.sep, "/")
        for root, _dirs, names in os.walk(base):
            for n in sorted(names):
                if n.endswith((".yml", ".yaml")):
                    full = os.path.join(root, n)
                    rel = os.path.relpath(full, base).replace(os.sep, "/")
                    if base == wf or norm.endswith("/.github/workflows"):
                        rel = ".github/workflows/" + rel
                    files.append((full, rel))
            if base == wf:
                break
    seen, out = set(), []
    for full, rel in files:
        key = os.path.abspath(full)
        if key not in seen:
            seen.add(key)
            out.append((full, rel))
    return sorted(out, key=lambda x: x[1])


def cross_checks(results):
    """workflow_run targets must match an existing workflow name."""
    names = set()
    for info, _f in results:
        base = os.path.basename(info["file"])
        names.update(filter(None, [info.get("name"), base, ".github/workflows/" + base]))
    for info, findings in results:
        for target in info.get("workflow_run_targets") or []:
            if target not in names:
                findings.append(Finding(
                    "PRT080", "medium", 0,
                    "workflow_run waits for '%s' but no scanned workflow has that name: it will never trigger." % target,
                    "Use the exact 'name:' of the pull_request workflow (case-sensitive)."))


def render_md(results):
    out = ["# pull_request_target scan", ""]
    counts = {s: 0 for s in SEVERITIES}
    for _i, fs in results:
        for f in fs:
            counts[f.severity] += 1
    out.append("Files: %d · high: %d · medium: %d · low: %d · info: %d" % (
        len(results), counts["high"], counts["medium"], counts["low"], counts["info"]))
    out += ["", "| Workflow | Triggers | Recipe | Highest |", "|---|---|---|---|"]
    for info, fs in results:
        top = min((SEV_RANK[f.severity] for f in fs), default=None)
        out.append("| %s | %s | %s | %s |" % (
            info["file"], ", ".join(info["events"]) or "-", info.get("recipe") or "-",
            SEVERITIES[top] if top is not None else "none"))
    policy = [i["file"] for i, _f in results if i.get("needs_policy")]
    if policy:
        out += ["", "Allowlist candidates (recipe B, after hardening): " + ", ".join(policy)]
    for info, fs in results:
        if not fs and not info.get("recipe"):
            continue
        out += ["", "## %s" % info["file"]]
        if info.get("recipe"):
            out.append("Suggested recipe: **%s** (%s). Secrets: %s. Write access: %s. Runs PR code: %s." % (
                info["recipe"], info["recipe_reason"], ", ".join(info.get("uses_secrets") or []) or "none",
                "yes" if info.get("needs_write") else "no", "yes" if info.get("runs_pr_code") else "no"))
        for f in sorted(fs, key=lambda x: (SEV_RANK[x.severity], x.line)):
            out.append("- [%s] %s line %s: %s Fix: %s" % (f.severity.upper(), f.rule, f.line or "-", f.message, f.fix))
    return "\n".join(out) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Scan workflows for pull_request_target migration.")
    ap.add_argument("paths", nargs="*", default=["."])
    ap.add_argument("--format", choices=["md", "json"], default="md")
    ap.add_argument("--fail-on", choices=["high", "medium", "low", "never"], default="high")
    args = ap.parse_args(argv)
    try:
        files = collect(args.paths)
    except FileNotFoundError as exc:
        print("error: path not found: %s" % exc, file=sys.stderr)
        return 2
    if not files:
        print("error: no .yml/.yaml workflow found under %s" % ", ".join(args.paths), file=sys.stderr)
        return 2
    results = []
    for f, shown in files:
        try:
            with open(f, encoding="utf-8") as fh:
                text = fh.read()
        except (OSError, UnicodeDecodeError) as exc:
            results.append(({"file": shown, "name": None, "events": []},
                            [Finding("PRT000", "high", 0, "Cannot read file (%s)." % exc, "Check the file encoding.")]))
            continue
        results.append(analyse(shown, text))
    cross_checks(results)
    if args.format == "json":
        print(json.dumps([dict(info, findings=[x.as_dict() for x in sorted(fs, key=lambda f: (SEV_RANK[f.severity], f.line))])
                          for info, fs in results], indent=2))
    else:
        sys.stdout.write(render_md(results))
    if args.fail_on == "never":
        return 0
    limit = SEV_RANK[args.fail_on]
    worst = min((SEV_RANK[f.severity] for _i, fs in results for f in fs if f.severity != "info"), default=99)
    return 1 if worst <= limit else 0


if __name__ == "__main__":
    sys.exit(main())
