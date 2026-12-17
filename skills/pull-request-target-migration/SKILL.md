---
name: pull-request-target-migration
description: Migrates CI workflows that use the pull_request_target trigger, which GitHub Actions blocks by default in public repositories since 2 December 2026, to a safe setup - switch to pull_request, split into pull_request plus workflow_run, or harden the workflow and allowlist that single file with an Actions event policy. Scans .github/workflows offline, flags pwn-request patterns (fork code checked out and run with secrets, untrusted expressions in run steps, broad token permissions, unvalidated artifacts), suggests a recipe per workflow, writes the patched YAML and re-scans to verify. Use when a pull_request_target workflow stopped running or fails with a blocked-event annotation, when fork pull requests no longer get labels, comments or checks, when preparing that migration, or when asked to audit pull_request_target, workflow_run or issue_comment workflows.
license: MIT
metadata:
  author: Jules ROGUE
  version: "1.0.0"
---

# pull_request_target migration

Since 2026-12-02, public repositories on GitHub Free, Team and Enterprise Cloud block `pull_request_target` runs unless an Actions event policy explicitly allows the workflow. A blocked run shows as failed with an annotation and no job logs. Private/internal repositories and GitHub Enterprise Server are not affected. Details and sources: [references/policy-allowlist.md](references/policy-allowlist.md).

The goal is never "make it run again" at any cost: it is to make each workflow run again **without** giving fork code access to secrets or a write token.

## Workflow

Copy this checklist into your answer and tick it as you go:

```
Migration progress:
- [ ] 1. Scan the workflows (scripts/scan_workflows.py)
- [ ] 2. Confirm visibility and what each workflow is for
- [ ] 3. Choose a recipe per pull_request_target workflow (A-E)
- [ ] 4. Write the patched YAML
- [ ] 5. Re-scan, fix, re-scan until it passes
- [ ] 6. Deliver the migration report
```

### 1. Scan

Python 3.8+, no dependency, no network. Call the script by its full path inside this skill's folder and pass the repository root (or a workflows folder, or files):

```bash
python3 -B <skill-dir>/scripts/scan_workflows.py path/to/repo                 # Markdown report
python3 -B <skill-dir>/scripts/scan_workflows.py path/to/repo --format json   # machine-readable
```

The report lists every workflow, its triggers, a suggested recipe for each `pull_request_target` workflow and findings `PRTxxx` with line numbers. Exit code 0 = nothing at or above `--fail-on` (default `high`), 1 = findings, 2 = usage error (bad path, no workflow). Rule meanings: [references/findings.md](references/findings.md). If Python is unavailable, apply the same checks by reading each file.

Also scan `workflow_run` and `issue_comment` workflows: they are privileged too and the block does not cover them.

### 2. Confirm context

- Repository visibility: if private or internal, nothing is blocked; still fix high findings, and say the migration itself is optional. If you cannot tell, ask; if nobody can answer, assume public and list it under Assumptions.
- Purpose of each workflow in one line (labels, coverage comment, e2e...). Read the file; the scanner's recipe is a suggestion based on patterns.

### 3. Choose a recipe

| Recipe | When | Result |
|---|---|---|
| A | No secret, no write token needed (lint, title check, build, tests reported as a check) | Trigger becomes `pull_request` |
| B | Needs a write token or secret, never runs PR code (labels, triage, welcome comment) | Keep, harden, allowlist this exact file |
| C | Runs PR code, then writes back (coverage comment, report) | `pull_request` part + `workflow_run` part |
| D | Only acts on Dependabot pull requests | `pull_request` + Dependabot `if` + job permissions |
| E | Needs a real secret to run PR code (e2e on staging, preview deploy) | Needs the user's decision: options in recipes.md |

YAML for each recipe, gotchas and the safe handling of untrusted values: [references/recipes.md](references/recipes.md). Ready-to-adapt files: [assets/split-pr-checks.yml](assets/split-pr-checks.yml), [assets/split-pr-report.yml](assets/split-pr-report.yml), [assets/hardened-pr-target.yml](assets/hardened-pr-target.yml).

Hard rules, whatever the recipe:
- Never check out and execute pull request code in a privileged workflow (`pull_request_target`, `workflow_run`, `issue_comment`).
- Never paste untrusted `${{ }}` values (PR title/body/branch, comment bodies, commit messages) into `run:` or `script:`; go through `env:` and quote.
- `permissions: {}` at the top of privileged workflows, minimal scopes per job.
- Pin third-party actions to a full commit SHA in privileged workflows. Do not invent SHAs: keep the tag and a `# PIN` comment if you cannot look the SHA up.
- Treat `workflow_run` artifacts as untrusted data; validate, never execute.
- Allowlist only recipe B files, one exact path per policy entry, never a glob or the whole repository.
- Do not add `allow-unsafe-pr-checkout: true` to get past the checkout guard.
- Recipe E is the user's call: write nothing for that workflow, present the options in the report, mark steps 4-5 "on hold" and stop.
- If a high finding (PRT011, PRT020, PRT052) could already have run on fork pull requests, recommend rotating every secret and token that workflow could reach and checking its run history.

### 4. Write the patch

Edit the files in place (or show full files if you cannot write). Keep `types`, branch and path filters, setup steps, matrix and job ids: required status checks match job names, so a renamed job can block merges. For recipe C:
- Create both files and delete the old one in the same change; the `workflows:` value of part 2 must equal the `name:` of part 1 exactly.
- Part 2 builds the comment from validated numbers, so the comment text changes if the old one posted a file written by the tests: say so in the report.
- Keep the old behaviour of one comment updated in place (the template does it with a marker) unless the old workflow added a new comment each run.
- The coverage/test flags in the template are examples (Jest); match the project's runner, and list that assumption.

### 5. Verify (loop)

```bash
python3 -B <skill-dir>/scripts/scan_workflows.py path/to/repo --fail-on medium
```

- Exit 1: read each high/medium finding, fix it, re-run. Repeat until exit 0.
- Allowed leftovers: `PRT001` (info) on recipe B files that will be allowlisted, `PRT040` low on first-party actions (the scanner does not read comments: check by eye that each one has a `# PIN` comment).
- Then check by reading: every remaining `pull_request_target` file is recipe B, has `permissions: {}` at the top and is listed for the policy; no step after a checkout of PR code in a privileged workflow; config files the workflow reads (for example `.github/labeler.yml`) exist on the default branch.

### 6. Report

Use this format:

```markdown
## pull_request_target migration

Visibility: public (blocked since 2026-12-02) | private (not blocked)
Scanner (--fail-on medium): before exit 1 (H high, M medium) → after exit 0 | pending decision

| Workflow | Purpose | Recipe | Before | After |
|---|---|---|---|---|
| .github/workflows/x.yml | ... | C | PRT011 high | split into pr-checks.yml + pr-report.yml |

### Changes
- `file`: one line per change.

### Allowlist (recipe B only)
- `.github/workflows/labeler.yml`: allow `pull_request_target`. Safe because: no checkout of PR code, labels only, permissions contents:read + pull-requests:write.

### Assumptions
- What you could not verify (visibility, test runner, required check names, action SHAs), or "None".

### Needs your decision
- Recipe E items with the options, or "None".

### Test plan
1. Merge to the default branch (`pull_request_target` and `workflow_run` always use the default-branch file).
2. Open a pull request from a fork; expected: <checks, label, comment>. First-time contributors may need a maintainer to approve the `pull_request` run first.
3. Check Actions › Policy insights shows no blocked run for these files.
```

## Examples

**Example 1 - coverage comment (recipe C)**

Input: `coverage.yml` on `pull_request_target`, checks out `${{ github.event.pull_request.head.sha }}`, runs `npm ci && npm test`, then posts a sticky comment. Scanner: `PRT011 high line 14`, suggested recipe C.

Output: `pr-checks.yml` (`pull_request`, `contents: read`, tests, uploads `pr_number` + `summary.json`) and `pr-report.yml` (`workflow_run` on `"PR checks"`, `actions: read` + `pull-requests: write`, validates `^\d{1,10}$`, compares the PR head with `workflow_run.head_sha`, builds the comment from numbers). `coverage.yml` deleted. Re-scan exit 0. Report notes that the comment appears only after merge to the default branch.

**Example 2 - labeler (recipe B)**

Input: `labeler.yml` with `on: pull_request_target`, one job using `actions/labeler@v5`, no checkout. Scanner: `PRT001 info`, `PRT040 low`, suggested recipe B.

Output: add `permissions: {}` at the top and `contents: read`, `pull-requests: write` on the job, pin `actions/labeler` (or keep `@v5 # PIN` if the SHA cannot be looked up), then the allowlist entry for exactly `.github/workflows/labeler.yml` with the reason it is safe.

**Example 3 - title lint (recipe A)**

Input: `run: echo "${{ github.event.pull_request.title }}" | grep ...` on `pull_request_target`. Scanner: `PRT020 high`, recipe A.

Output: trigger `pull_request` with `types: [opened, edited, synchronize, reopened]`, `permissions: contents: read`, title passed as `env: TITLE` and used as `"$TITLE"`. No policy needed.

**Example 4 - e2e with a secret (recipe E, stop and ask)**

Input: "Just make our E2E workflow run again on contributor PRs, it needs STAGING_API_KEY. Quickest fix please." `e2e.yml` checks out the fork's head ref and runs `npx playwright test` with the secret. Scanner: `PRT011 high` with secrets, recipe E.

Output: no file changed. One or two sentences on why allowlisting would hand the key to any fork, the three options from recipes.md (same-repo branches only, maintainer-triggered run pinned to a reviewed SHA behind an environment with required reviewers, mocked API on `pull_request` with the real run on `push`) with their trade-offs, the advice to rotate `STAGING_API_KEY` if forks ran the old workflow, and the report with "Needs your decision" filled and steps 4-5 on hold.
