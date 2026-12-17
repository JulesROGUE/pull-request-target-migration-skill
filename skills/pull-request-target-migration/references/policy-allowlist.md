# The December 2026 block and file-scoped allowlisting

Facts as published by GitHub and reported in November-December 2026. UI labels change: tell the user to verify them on screen.

## What changed

- Since 2026-12-02, GitHub Actions blocks `pull_request_target` events by default in public repositories on GitHub Free, Team and Enterprise Cloud, unless an applicable Actions event policy explicitly allows them.
- Not affected: private and internal repositories, GitHub Enterprise Server.
- The rule ran in evaluate mode first (from 2026-09-17), with two enforcement brownouts on 2026-11-09 and 2026-11-16, 16:00-18:00 UTC. Enforcement was first planned for 2026-11-02, then postponed.
- A blocked run is created and marked as failed with an error annotation; its jobs do not start, so there are no logs.
- A policy you created yourself takes precedence over the default one.
- GitHub made Actions policies (including evaluate mode and policy insights) available on all plans in November 2026.
- Since mid-2026, recent `actions/checkout` versions refuse to check out fork pull request code in `pull_request_target` and `workflow_run` runs unless `allow-unsafe-pr-checkout: true` is set. Older or SHA-pinned versions may not enforce it.

## Allowlist one file (recipe B only)

Prerequisite: the workflow passes the recipe B hardening checklist and the re-scan shows no high or medium finding for it.

1. Repository (or organization) **Settings** → **Actions** → **Policies** → new policy.
2. Name it after the workflow (for example `allow-labeler-pr-target`) and set enforcement to active.
3. Target workflows: the exact path only, for example `.github/workflows/labeler.yml`. Never a glob such as `.github/workflows/*.yml`.
4. Event restriction: allow `pull_request_target` (add `workflow_dispatch` or `schedule` only if the same file uses them).
5. Save, then open a test pull request from a fork and check that the workflow runs.

Organizations can do the same through the REST API for Actions policies; check the current endpoint in GitHub's "Control workflow execution" documentation.

## Find what is or would be blocked

- Offline: `python3 scripts/scan_workflows.py <repo>`; every PRT001 is affected if the repository is public.
- Across an organization: search code for `pull_request_target` in `.github/workflows` paths.
- In GitHub: **Policy insights** under the Actions policies page lists runs that were blocked or would have been.
- Symptoms: fork pull requests no longer get labels, comments or a required check; failed runs with an annotation and no job logs since 2026-12-02.

## Sources

- GitHub changelog, "pull_request_target blocked by default December 2" (2026-11-02): https://github.blog/changelog/2026-11-02-pull_request_target-blocked-by-default-december-2
- GitHub Docs, "Securely using pull_request_target": https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target
- Socket, "GitHub to Block pull_request_target Workflows by Default Starting December 2" (2026-11-05, updated 2026-11-18): https://socket.dev/blog/github-to-block-pull-request-target
