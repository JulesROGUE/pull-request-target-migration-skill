# Scanner findings

Rule IDs printed by `scripts/scan_workflows.py`, why they matter and the fix. Use this list to review a workflow by hand when the script cannot run.

| Rule | Severity | Meaning | Fix |
|---|---|---|---|
| PRT000 | high | File cannot be parsed or read. | Fix the YAML (GitHub would reject it too) or review by hand. |
| PRT001 | info | `pull_request_target` trigger: blocked by default in public repositories since 2026-12-02 unless an Actions event policy allows this file. | Choose recipe A-E. |
| PRT010 | medium | Privileged workflow checks out pull request code but nothing seems to execute it. | Confirm the files are only read as data, or remove the checkout. |
| PRT011 | high | Pull request code is checked out and then executed (install, build, test, local action) in a privileged workflow: "pwn request". | Recipe C, or E when the code needs secrets. |
| PRT012 | high | `allow-unsafe-pr-checkout: true` turns off the checkout guard against fork code. | Remove; keep only with a written reason when files are read as data. |
| PRT020 | high in privileged or comment workflows, medium elsewhere | Attacker-controlled `${{ }}` value pasted into `run:` or a `github-script` script: command/script injection. | Pass through `env:` and quote. |
| PRT030 | medium | Privileged workflow without `permissions`: the token gets the repository default, which can be read/write. | `permissions: {}` at the top, minimal scopes per job. |
| PRT031 | medium | Write scopes at workflow level in a privileged workflow. | Move them to the one job that needs them. |
| PRT032 | low | Privileged workflow without top-level `permissions` (jobs set their own). | Add `permissions: {}` at the top. |
| PRT040 | medium (third-party) / low (actions, github, dependabot) | Action referenced by tag or branch in a privileged workflow. | Pin to the 40-character commit SHA, keep `# vX.Y.Z`. |
| PRT041 | medium | Privileged trigger calls a reusable workflow. | Scan the called file; pass named secrets instead of `secrets: inherit`. |
| PRT051 | medium | `workflow_run` job uses an artifact without visible validation. | Validate each value before use (regex, ranges, SHA match). |
| PRT052 | high | A file from a downloaded artifact may be executed. | Artifacts are data: parse, never run. |
| PRT060 | info | `issue_comment` trigger: privileged and not covered by the block. | Gate on `author_association` and the reviewed SHA. |
| PRT070 | low | `actions/checkout` keeps the token in `.git/config` in a privileged workflow. | `persist-credentials: false`. |
| PRT080 | medium | `workflow_run` lists a workflow name that no scanned file has: it never triggers. | Use the exact `name:` of the triggering workflow. |
| PRT081 | medium | Uses `workflow_run.pull_requests`, which is empty for fork pull requests. | Read the PR number from the artifact, verify `head_sha`. |

## Limits of the scanner

- Static and heuristic: it reads YAML, not the actions' code. A third-party action that runs PR code internally is not detected; read its README when in doubt.
- Execution after checkout is detected from common commands (npm, make, dotnet, pip, ./script...). An unusual build command can be missed: review every step that runs after a PR checkout.
- Repository visibility and existing Actions policies are not visible offline: ask the user or check Settings.
- `secrets.X` in comments is counted as a used secret; confirm by reading the file.
