# Spec 2 — Fix-PR Verification Loop

## Summary

After `create_fix_pr` opens a PR, close the loop: confirm the fix actually addresses the
finding before anyone treats it as resolved. Verification reuses GitHub + existing findings
data (no new scan) and records a `fix_status` on the finding.

## Why

The Remediation agent generates a branch + PR but nothing ever checks the result. A bumped
dependency might not be the vulnerable one; an AI code patch might not touch the flagged
line. Verification gives the reviewer a confidence signal on the PR.

## Verification strategy (layered, best-effort)

`create_fix_pr` now persists `fix_pr_url`, `fix_pr_branch`, `fix_status="pr_open"`. The
verify use case then applies, in order:

1. **Dependency findings** (`trivy` / `dependencycheck` / `snyk`): read `package.json` on
   the fix branch, parse the installed version of the affected package, compare against the
   fixed version parsed from the finding message. `>=` fixed -> `verified_resolved`.
2. **Code findings**: compare the flagged file on the fix branch vs the base branch. If the
   region around `line_number` changed -> `verified_resolved` (best-effort: a content change
   at the flagged location is treated as the fix landing). No change -> `still_present`.
3. **Rescan cross-check (if available)**: if a `github_run_id` newer than the fix exists and
   the finding's `dedup_hash` is absent from it, that is authoritative -> `verified_resolved`.
   This is opportunistic; it is skipped when no newer run is present.

Any GitHub/parse error -> `verification_failed` with a detail string (never throws to the
agent).

## Contracts

- Use case: `VerifyFixUseCase.execute(finding_id: int) -> FixVerificationDTO`
- DTO `FixVerificationDTO`: `finding_id`, `fix_status`, `detail` (human-readable),
  `pr_url` (nullable), `method` (`dependency` | `code_diff` | `rescan` | `none`).
- Agent tool: `tool_verify_fix(finding_id) -> dict` on the RemediationAgent.

## Acceptance criteria

- Running verify before any PR exists returns `fix_status` reflecting "no PR to verify"
  (`verification_failed`, detail says no fix branch), never an exception.
- `verified_resolved` / `still_present` / `verification_failed` is persisted to `fix_status`
  and `fix_verified_at`.
- Verification performs no scan and creates no commit.

## Limitation (documented for the thesis)

Code-finding verification is heuristic — it confirms the flagged location changed, not that
the vulnerability class is provably gone. Definitive proof requires the next CI scan; the
rescan cross-check (step 3) is the authoritative path when that run is available.
