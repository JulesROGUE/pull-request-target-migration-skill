# Migration recipes

Pick one recipe per `pull_request_target` workflow. When a workflow has several jobs with different needs, split it into one file per recipe.

## Contents
- [A. Switch to pull_request](#a-switch-to-pull_request)
- [B. Keep, harden, allowlist this file](#b-keep-harden-allowlist-this-file)
- [C. Split into pull_request + workflow_run](#c-split-into-pull_request--workflow_run)
- [D. Dependabot-only automation](#d-dependabot-only-automation)
- [E. Secrets needed to run PR code](#e-secrets-needed-to-run-pr-code-needs-a-decision)
- [Common edits](#common-edits)

## A. Switch to pull_request

Use when the job needs no secret and no write token: linters, title checks, builds, tests whose only output is the check status.

Fork pull requests then get a read-only `GITHUB_TOKEN` and no repository secrets, which is exactly what the job needs.

Before:
```yaml
on:
  pull_request_target:
    types: [opened, edited]
jobs:
  lint:
    runs-on: ubuntu-latest
    steps:
      - run: |
          echo "${{ github.event.pull_request.title }}" | grep -Eq '^(feat|fix|docs|chore)(\(.+\))?: '
```
After:
```yaml
on:
  pull_request:
    types: [opened, edited, synchronize, reopened]
permissions:
  contents: read
jobs:
  lint:
    runs-on: ubuntu-latest
    steps:
      - env:
          TITLE: ${{ github.event.pull_request.title }}
        run: |
          printf '%s\n' "$TITLE" | grep -Eq '^(feat|fix|docs|chore)(\(.+\))?: '
```
Edits: rename the trigger and keep its `types`/`branches`/`paths` filters; add `synchronize` and `reopened` when the check is required or must re-run on new commits (almost always: a required check needs a status on each new head commit); drop `ref: ${{ github.event.pull_request.head.sha }}` from `actions/checkout` (the default merge ref is already the PR code); remove any `allow-unsafe-pr-checkout`.

Gotcha: on `pull_request` the workflow file comes from the pull request itself, so a contributor can edit the check in their PR. Protect `.github/workflows/` with CODEOWNERS and required reviews.

## B. Keep, harden, allowlist this file

Use when the workflow needs a write token or a secret but never runs pull request code: labels, triage, welcome comments, assigning reviewers, size labels, reading metadata through the API. Template: [assets/hardened-pr-target.yml](../assets/hardened-pr-target.yml).

Hardening checklist, all mandatory before allowlisting:
- `permissions: {}` at the top; each job lists only the scopes it uses.
- No `actions/checkout` of the head/merge ref, no `gh pr checkout`, no `git fetch ... pull/...`, no `allow-unsafe-pr-checkout`.
- No untrusted `${{ }}` inside `run:` or `script:`: pass values through `env:` and quote them.
- Third-party actions pinned to a full commit SHA, version kept as a comment.
- Only the secrets this job uses; never `secrets: inherit`.
- Config files the action reads (for example `.github/labeler.yml`) exist on the default branch.
Then allowlist the exact file: [policy-allowlist.md](policy-allowlist.md).

## C. Split into pull_request + workflow_run

Use when the workflow runs pull request code (install, build, test) and then writes something back (coverage comment, label from results, report upload). Templates: [assets/split-pr-checks.yml](../assets/split-pr-checks.yml) (part 1) and [assets/split-pr-report.yml](../assets/split-pr-report.yml) (part 2).

1. Part 1 runs on `pull_request` with `contents: read`, runs the code, writes the PR number and plain results (numbers, JSON) to a folder and uploads it with `actions/upload-artifact`.
2. Part 2 runs on `workflow_run` with `workflows: ["<exact name: of part 1>"]` and `types: [completed]`, `permissions: {}` at the top and only `actions: read` + the write scope it needs on the job. It has no checkout of PR code.
3. Part 2 downloads the artifact with `run-id: ${{ github.event.workflow_run.id }}` and `github-token: ${{ github.token }}`, validates every value (digits-only PR number, numbers in range), checks that the PR head SHA still equals `github.event.workflow_run.head_sha`, and builds the message itself instead of posting text written by part 1.
4. Delete the old `pull_request_target` file in the same pull request.

Gotchas:
- `workflow_run` only fires for a workflow file that exists on the default branch: the split works after merge, so test it on a fork PR opened after the merge.
- `github.event.workflow_run.pull_requests` is empty for pull requests from forks: get the PR number from the artifact.
- Part 1 is untrusted: anything in the artifact may be forged. Never execute it, never `eval` it, never use it as a path outside the download folder.

## D. Dependabot-only automation

Use when every job is limited to Dependabot pull requests (auto-merge, auto-approve, metadata labels). On `pull_request`, Dependabot runs get a read-only token by default; the `permissions` key can raise it for these runs, and Dependabot secrets are available.

```yaml
name: Dependabot auto-merge
on: pull_request
permissions: {}
jobs:
  automerge:
    if: github.event.pull_request.user.login == 'dependabot[bot]'
    runs-on: ubuntu-latest
    permissions:
      contents: write
      pull-requests: write
    steps:
      - id: meta
        uses: dependabot/fetch-metadata@v2 # PIN: full commit SHA
      - if: steps.meta.outputs.update-type == 'version-update:semver-patch'
        run: gh pr merge --auto --squash "$PR_URL"
        env:
          PR_URL: ${{ github.event.pull_request.html_url }}
          GH_TOKEN: ${{ github.token }}
```
Check the current behaviour in GitHub's "Automating Dependabot with GitHub Actions" page before relying on it; tell the user to verify on the next Dependabot pull request.

## E. Secrets needed to run PR code (needs a decision)

Use when the job must run pull request code with a real secret (end-to-end tests against a staging API, preview deployments with cloud credentials). There is no automatic safe path for forks: someone must review the code before it gets the secret. Present these options and let the user choose:

1. Same-repository branches only: run on `pull_request` with `if: github.event.pull_request.head.repo.full_name == github.repository`; fork PRs skip the job (say so in CONTRIBUTING).
2. Maintainer-triggered run: a `workflow_dispatch` with inputs `pr` and `sha`, validated (`^[0-9]+$`, `^[0-9a-f]{40}$`), a job bound to an `environment` that has required reviewers, and `actions/checkout` with `ref: ${{ inputs.sha }}` and `persist-credentials: false`. The maintainer reviews the diff at that exact SHA before starting it: approving means trusting that code with the environment's secrets.
3. Mocked service on pull requests: recipe A (`pull_request`, no secret) with the staging API mocked, and the real end-to-end run kept on `push` to the default branch.

Caveat for option 2: a `workflow_dispatch` run is not reported as a check on the PR head commit, so a required `e2e` check stays pending unless a maintainer marks it otherwise. Write nothing until the user has chosen; if forks ran the old workflow, recommend rotating the secret.

Never keep the original `pull_request_target` + head checkout + secrets shape, and never allowlist it.

## Common edits

- Untrusted contexts (attacker-controlled text): `github.event.pull_request.title`, `.body`, `.head.ref`, `.head.label`, `github.head_ref`, `github.event.comment.body`, `github.event.issue.title`/`.body`, `github.event.review.body`, `github.event.workflow_run.head_branch`, commit messages and author names. Numbers, SHAs, `html_url` and `author_association` are safe to pass through `env:`.
- Safe pattern: `env: { TITLE: ${{ github.event.pull_request.title }} }` then `"$TITLE"` in the script (or `process.env.TITLE` in `actions/github-script`).
- YAML trap: an unquoted value containing `: ` (for example a regex ending in `?: `) is invalid and GitHub rejects the file. Use a block scalar (`run: |`) for shell lines; the scanner reports it as PRT000.
- Caches: privileged runs only get read access to the default-branch cache; save caches from `push` workflows.
- `issue_comment` (`/deploy`, `/test` commands) is not blocked by the December 2026 change and has the same risks: check `author_association` is `OWNER`, `MEMBER` or `COLLABORATOR` before doing anything with the PR code, and pin to the reviewed SHA.
