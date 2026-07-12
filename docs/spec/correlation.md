# Spec 4 — Cross-Finding Correlation

## Summary

Group findings that share a root cause into a single logical issue, so a reviewer triages
one group instead of N near-duplicate rows. Grouping is deterministic; an optional LLM pass
names the root cause.

## Why

Dedup (`dedup_hash`) only collapses *identical* findings (same rule + file + message). It
does not collapse *related* ones: the same CWE across many files in one module, or one
tainted source feeding several sinks. Reviewers still see the volume. Correlation reduces N
rows to a handful of root-cause groups — a measurable noise-reduction contribution.

## Grouping model

Primary key is deterministic (no LLM, always available):

```
correlation_group = sha256( cwe_id | top-level dir of file_path | rule family )[:16]
```

where *rule family* is the `rule_id` with trailing rule-specific suffixes trimmed (e.g.
`python.lang.security.audit.dangerous-system-call` family = first 3 dotted segments). A
finding with no `cwe_id` and no `file_path` falls back to its `rule_id` as its own group.

`correlation_key(finding) -> str` is a pure function (unit-tested without a DB).

Optionally, for each group the use case asks `LLMGateway` for a one-line Vietnamese root-cause
label; this is presentation only and skipped if the LLM is unavailable.

## Behaviour

1. Load candidate findings (optionally filtered by severity / status / run).
2. Compute `correlation_key` for each; bucket.
3. Persist `correlation_group` on each finding (so future queries can `GROUP BY` it).
4. Return one `CorrelationGroupDTO` per bucket with size > 1 (singletons are not "groups"),
   ordered by max severity then size.

## Contracts

- Use case: `CorrelateFindingsUseCase.execute(severity=None, status=None, limit=200) -> list[CorrelationGroupDTO]`
- DTO `CorrelationGroupDTO`: `group_id`, `root_cause` (str), `finding_ids` (list[int]),
  `count` (int), `max_severity` (str), `cwe_id` (nullable), `sample_message` (str).
- Agent tool: `tool_correlate_findings(severity=None, limit=200) -> list[dict]` on Triage +
  Analysis agents.

## Acceptance criteria

- Two findings with the same CWE in the same module directory land in the same group.
- `correlation_key` is deterministic and pure.
- Only groups with `count > 1` are returned.
- `correlation_group` is persisted so a later query can reconstruct groups without recompute.
- Works with the LLM disabled (root-cause label degrades to a deterministic summary).
