"""Triage evaluation runner for KLTN thesis defense.

Calls TriageFindingUseCase on each seeded finding, measures latency, compares
results to the ground truth labels, and prints a report.

Prerequisites:
    1. DB running and seeded: python scripts/seed_eval_findings.py
    2. LLM provider configured in .env

Usage:
    env DATABASE_URL=postgresql+asyncpg://devsec:devsec@localhost:5432/devsec \
      .venv/bin/python scripts/eval_triage.py [--dry-run]

Output:
    - Table of per-finding verdicts vs ground truth
    - Summary: accuracy%, TP recall%, FP suppression%, latency P50/P95
    - data/eval/results_<timestamp>.json
"""
import asyncio
import json
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))

from app.infrastructure.databases.engine import AsyncSessionLocal, init_db
from app.infrastructure.repositories.finding_repository import SqlAlchemyFindingRepository
from app.infrastructure.repositories.finding_retriever import (
    HybridFindingRetriever,
    LexicalFindingRetriever,
    PgVectorFindingRetriever,
)
from app.infrastructure.integrations.code_context import GitHubCodeContextGateway
from app.infrastructure.embeddings.embedding_gateway import OpenAICompatEmbeddingGateway
from app.infrastructure.llm.gateway import LangChainLLMGateway
from app.infrastructure.tools.research.web_research import LangChainWebResearchGateway
from app.infrastructure.tools.research.deep_research import DeepResearchAdapter
from app.infrastructure.repositories.cve_vector_gateway import PgVectorCveGateway
from app.application.use_cases.triage import TriageFindingUseCase
from app.shared.config import settings

DATA_DIR = Path(__file__).parents[1] / "data" / "eval"
SEEDED_IDS = DATA_DIR / "seeded_ids.json"
GROUND_TRUTH = DATA_DIR / "ground_truth.json"

DRY_RUN = "--dry-run" in sys.argv

# --split dev|holdout|all (default: all)
_SPLIT_ARG = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--split=")), "all")


def _build_triage_use_case() -> TriageFindingUseCase:
    repo = SqlAlchemyFindingRepository()
    code_ctx = GitHubCodeContextGateway()
    llm = LangChainLLMGateway()
    embeddings = OpenAICompatEmbeddingGateway()
    lexical = LexicalFindingRetriever(repo)

    if settings.rag_backend.lower() == "pgvector" and embeddings.available():
        dense = PgVectorFindingRetriever(embeddings, fallback=lexical)
        retriever = HybridFindingRetriever(dense, lexical)
    else:
        retriever = lexical

    cve_vector = PgVectorCveGateway(embeddings)
    web_gateway = LangChainWebResearchGateway()
    deep_research = DeepResearchAdapter(web_gateway, llm, cve_vector)

    return TriageFindingUseCase(repo, code_ctx, llm, retriever, deep_research)


def _percentile(data: list[float], pct: int) -> float:
    if not data:
        return 0.0
    sorted_data = sorted(data)
    idx = int(len(sorted_data) * pct / 100)
    idx = min(idx, len(sorted_data) - 1)
    return sorted_data[idx]


async def run_eval() -> None:
    await init_db()

    if not SEEDED_IDS.exists():
        print("ERROR: seeded_ids.json not found. Run seed_eval_findings.py first.")
        sys.exit(1)

    seeded = json.loads(SEEDED_IDS.read_text())
    gt_data = json.loads(GROUND_TRUTH.read_text())
    gt_map = {f["label"]: f for f in gt_data["findings"]}

    # Apply split filter
    if _SPLIT_ARG != "all":
        valid_labels = {f["label"] for f in gt_data["findings"] if f.get("split") == _SPLIT_ARG}
        seeded = [e for e in seeded if e["label"] in valid_labels]
        if not seeded:
            print(f"ERROR: no seeded findings match --split={_SPLIT_ARG}")
            sys.exit(1)
        print(f"Split filter: '{_SPLIT_ARG}' — {len(seeded)} findings selected")

    triage = _build_triage_use_case()

    print(f"\nRunning triage evaluation — {len(seeded)} findings")
    print(f"DRY RUN: {DRY_RUN} (skips LLM calls, verdict = 'uncertain')\n")
    print(f"{'Label':<8} {'ID':>5}  {'Expected':<24} {'Got':<24} {'Conf':<8} {'ms':>7}  Match")
    print("-" * 90)

    results = []
    latencies = []

    for entry in sorted(seeded, key=lambda x: x["label"]):
        label = entry["label"]
        fid = entry["id"]
        expected = entry["expected"]

        if DRY_RUN:
            verdict = "uncertain"
            confidence = "low"
            latency_ms = 0.0
        else:
            t0 = time.perf_counter()
            result = await triage.execute(fid)
            latency_ms = (time.perf_counter() - t0) * 1000
            latencies.append(latency_ms)
            verdict = result.verdict
            confidence = result.confidence

        match = verdict == expected
        match_str = "OK" if match else "MISS"
        print(
            f"{label:<8} {fid:>5}  {expected:<24} {verdict:<24} {confidence:<8} {latency_ms:>7.0f}  {match_str}"
        )

        results.append(
            {
                "label": label,
                "finding_id": fid,
                "expected_verdict": expected,
                "got_verdict": verdict,
                "confidence": confidence,
                "latency_ms": round(latency_ms, 1),
                "match": match,
            }
        )

    # Compute summary metrics
    total = len(results)
    correct = sum(1 for r in results if r["match"])
    accuracy_pct = round(correct / total * 100, 1) if total else 0.0

    tp_items = [r for r in results if r["expected_verdict"] == "likely_true_positive"]
    fp_items = [r for r in results if r["expected_verdict"] == "likely_false_positive"]

    tp_correct = sum(1 for r in tp_items if r["got_verdict"] == "likely_true_positive")
    fp_correct = sum(1 for r in fp_items if r["got_verdict"] == "likely_false_positive")

    tp_recall_pct = round(tp_correct / len(tp_items) * 100, 1) if tp_items else 0.0
    fp_suppression_pct = round(fp_correct / len(fp_items) * 100, 1) if fp_items else 0.0

    p50 = _percentile(latencies, 50)
    p95 = _percentile(latencies, 95)
    avg = statistics.mean(latencies) if latencies else 0.0

    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)
    print(f"Total findings evaluated : {total}")
    print(f"Correct verdicts         : {correct} / {total}")
    print(f"Accuracy                 : {accuracy_pct}%")
    print(f"TP recall                : {tp_recall_pct}%  ({tp_correct}/{len(tp_items)} true positives correct)")
    print(f"FP suppression rate      : {fp_suppression_pct}%  ({fp_correct}/{len(fp_items)} false positives suppressed)")
    if not DRY_RUN:
        print(f"Latency avg              : {avg:.0f} ms")
        print(f"Latency P50              : {p50:.0f} ms")
        print(f"Latency P95              : {p95:.0f} ms")
    print("=" * 60)

    # Save results
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    out_path = DATA_DIR / f"results_{ts}.json"
    out_path.write_text(
        json.dumps(
            {
                "timestamp": ts,
                "dry_run": DRY_RUN,
                "summary": {
                    "total": total,
                    "correct": correct,
                    "accuracy_pct": accuracy_pct,
                    "tp_recall_pct": tp_recall_pct,
                    "fp_suppression_rate_pct": fp_suppression_pct,
                    "latency_avg_ms": round(avg, 1),
                    "latency_p50_ms": round(p50, 1),
                    "latency_p95_ms": round(p95, 1),
                },
                "results": results,
            },
            indent=2,
        )
    )
    print(f"\nResults saved to {out_path}")


if __name__ == "__main__":
    asyncio.run(run_eval())
