# Eval Metrics Spec — Thesis Defense

Provides reproducible, quantitative evidence for the KLTN defense covering three
measurement domains: triage accuracy, end-to-end latency, and system coverage.

## Components

| Component | File | Purpose |
|---|---|---|
| Latency logging | `app/infrastructure/graph/agent.py` | Logs `run_latency_ms` per agent invocation |
| Metrics API | `app/interfaces/api/metrics.py` | `GET /metrics` — DB-level aggregate stats |
| Ground truth fixture | `data/eval/ground_truth.json` | 20 labeled findings (10 TP + 10 FP) |
| Seed script | `scripts/seed_eval_findings.py` | Inserts ground truth findings into DB |
| Eval runner | `scripts/eval_triage.py` | Runs triage on seeded findings, prints report |

## How to run

```fish
# 1. Start DB only
docker compose up -d db
docker compose stop app migrate

# 2. Start app locally
env DATABASE_URL=postgresql+asyncpg://devsec:devsec@localhost:5432/devsec \
  uvicorn app.main:app --reload --reload-dir app --port 8000

# 3. In a separate shell — seed findings
env DATABASE_URL=postgresql+asyncpg://devsec:devsec@localhost:5432/devsec \
  .venv/bin/python scripts/seed_eval_findings.py

# 4. Run evaluation (takes ~2-5 min; calls LLM for each finding)
env DATABASE_URL=postgresql+asyncpg://devsec:devsec@localhost:5432/devsec \
  .venv/bin/python scripts/eval_triage.py

# 5. Check system metrics
curl -s http://localhost:8000/metrics | python -m json.tool
```

## Metrics reported

### Triage accuracy (from eval_triage.py)

- **Accuracy %** — (correct verdicts / total) * 100
  - Correct = `ai_triage_verdict` matches `expected_verdict` in ground truth
  - `uncertain` counts as incorrect for accuracy (the LLM must pick a side)
- **TP recall %** — among true-positive findings, % correctly labeled `likely_true_positive`
- **FP suppression rate %** — among false-positive findings, % correctly labeled `likely_false_positive`
- **Latency per finding** — P50, P95 of `TriageFindingUseCase.execute()` wall time in ms

### Agent latency (from logs)

Logged as `run_latency_ms=<N>` in app stdout for every `DevSecAgent.run()` call.

```fish
# Extract from logs after a session
grep run_latency_ms /tmp/app.log | awk '{print $NF}' | sort -n
```

### System metrics (from GET /metrics)

```json
{
  "total": 25,
  "by_severity": {"critical": 5, "high": 10, "medium": 7, "low": 3},
  "by_status": {"pending_review": 3, "ai_analyzed": 12, "approved": 8, "revoked": 2},
  "by_verdict": {
    "likely_true_positive": 14,
    "likely_false_positive": 6,
    "uncertain": 2,
    "untriaged": 3
  },
  "triage_coverage_pct": 88.0,
  "fp_suppression_rate_pct": 30.0
}
```

## Thesis defense thresholds (targets)

| Metric | Target | How to cite in thesis |
|---|---|---|
| Triage accuracy | >= 75% | "System achieved X% accuracy on a test set of 20 findings" |
| TP recall | >= 80% | "X% of true positives correctly identified" |
| FP suppression | >= 70% | "X% of false positives successfully suppressed" |
| Agent P50 latency | < 15s | "Average response time X seconds" |
| Agent P95 latency | < 30s | "P95 latency X seconds" |

## Ground truth design

10 True Positives — real, exploitable vulnerabilities in production code paths:

- Log4Shell (CVE-2021-44228) in log4j dependency
- Apache Commons Text RCE (CVE-2022-42889)
- SQL injection via string concatenation
- Hardcoded AWS secret key in source
- Path traversal via user-supplied filename
- XSS via unescaped template variable
- XXE via external entity processing
- Insecure deserialization (pickle.loads)
- Command injection via os.system
- Server-Side Request Forgery

10 False Positives — noise from test code and dev configs:

- Hardcoded password in test fixture file
- SQL string in unit test assertion
- Mock admin credential in conftest.py
- CVE in dev-only optional dependency
- HTTP URL in documentation example
- Test database credential (tests/conftest.py)
- Sample malicious URL inside unit test
- Deprecated flag in one-off migration script
- Secret-looking string in auto-generated mock
- "admin" string in UI copy / label constant
