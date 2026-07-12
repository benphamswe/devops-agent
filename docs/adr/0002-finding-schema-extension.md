# ADR-0002 — Extend the Finding entity instead of new tables

Status: Accepted
Date: 2026-06-14

## Context

Triage, verification, and correlation all produce data attached to a single finding:
a verdict, a fix outcome, a group key. The options were (a) separate tables
(`triage`, `fix_verification`, `correlation`) joined to `findings`, or (b) new nullable
columns on `findings`.

## Decision

Add nullable columns to `findings` (migration `0003`):

- Triage: `ai_triage_verdict`, `ai_triage_reason`, `triaged_at`
- Verification: `fix_pr_url`, `fix_pr_branch`, `fix_status`, `fix_verified_at`
- Correlation: `correlation_group` (indexed)

These are 1:1 with a finding and follow the existing `ai_*` / `approved_*` column convention
already on the entity. All nullable, so the migration is additive and safe on existing rows.

## Rationale

- 1:1 cardinality — a finding has at most one current verdict and one fix outcome. A join
  table would add no flexibility, only joins.
- Consistency — `ai_explanation` / `ai_confidence` / `approved_by` already live on
  `findings`; the new fields are the same shape.
- Query simplicity — correlation needs `GROUP BY correlation_group`; an indexed column on
  the same table is the cheapest path.

## Consequences

- Triage history is not retained (only the latest verdict). Acceptable; an audit/history
  table can be added later if longitudinal triage data is needed.
- `correlation_group` is recomputed by the correlation use case and persisted, so grouping
  survives without recompute and across runs.
