"""LLM-as-judge standalone evaluator — scores triage reasoning quality.

LangSmith concept: 'LLM-as-Judge' (reference-based, offline evaluation).

This is SEPARATE from reflection.py which is an operational guardrail (blocks
execution when reasoning is weak). This script is a pure measurement evaluator:
  - Reads actual triage results from the DB (findings with ai_triage_reason set)
  - Asks an LLM to score the reasoning on 3 dimensions (1-5 each)
  - Produces a quality report with per-finding scores and aggregates

Dimensions scored:
  1. Evidence grounding  — does reasoning cite specific code location, CVE data, or precedent?
  2. Specificity         — does reasoning name the actual vulnerability pattern (not generic)?
  3. Verdict consistency — does the reasoning logically support the stated verdict?

Usage:
    env DATABASE_URL=postgresql+asyncpg://devsec:devsec@localhost:5432/devsec \
      .venv/bin/python scripts/eval_reasoning_quality.py [--limit=N] [--split=dev|holdout|all]

Prerequisites:
    - LLM configured in .env
    - Findings already triaged (ai_triage_reason is not null)
    - Optionally: seeded_ids.json from seed_eval_findings.py (to filter by split)
"""
import asyncio
import json
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))

from app.infrastructure.databases.engine import AsyncSessionLocal, init_db
from app.infrastructure.llm.gateway import LangChainLLMGateway
from app.domain.entities.finding import Finding
from sqlalchemy import select

DATA_DIR = Path(__file__).parents[1] / "data" / "eval"
GROUND_TRUTH = DATA_DIR / "ground_truth.json"
SEEDED_IDS = DATA_DIR / "seeded_ids.json"

_LIMIT = next(
    (int(a.split("=", 1)[1]) for a in sys.argv if a.startswith("--limit=")),
    20,
)
_SPLIT = next(
    (a.split("=", 1)[1] for a in sys.argv if a.startswith("--split=")),
    "holdout",  # default to holdout for final reported numbers
)

_JUDGE_PROMPT = """\
Bạn là chuyên gia đánh giá chất lượng phân tích bảo mật.

Dưới đây là thông tin một security finding và kết quả triage AI đưa ra:

Finding:
- Rule: {rule_id}
- Tool: {tool}
- Severity: {severity}
- Message: {message}
- File: {file_path}:{line_number}
- CWE: {cwe_id}

AI Triage Verdict: {verdict}
AI Reasoning:
{reasoning}

Đánh giá theo 3 tiêu chí, mỗi tiêu chí cho điểm 1-5:

1. evidence_grounding (1-5): Lý do có dẫn chứng cụ thể không?
   5 = dẫn chứng rõ ràng (code location, CVE data, precedent)
   3 = có một số dẫn chứng nhưng mơ hồ
   1 = hoàn toàn chung chung, không có dẫn chứng

2. specificity (1-5): Lý do có đặc tả đúng loại lỗ hổng không?
   5 = mô tả chính xác pattern tấn công (e.g. JNDI lookup, pickle.loads)
   3 = đúng category nhưng không chi tiết
   1 = mô tả quá chung chung

3. verdict_consistency (1-5): Lý do có logic nhất quán với verdict không?
   5 = lý do dẫn đến verdict một cách tất yếu
   3 = có liên quan nhưng không chặt
   1 = lý do và verdict mâu thuẫn hoặc không liên quan

Trả về DUY NHẤT JSON (không có text ngoài JSON):
{{
  "evidence_grounding": <1-5>,
  "specificity": <1-5>,
  "verdict_consistency": <1-5>,
  "overall_comment": "<1 câu nhận xét tổng thể>"
}}
"""


async def score_reasoning(
    llm: LangChainLLMGateway,
    finding: Finding,
) -> dict:
    prompt = _JUDGE_PROMPT.format(
        rule_id=finding.rule_id or "",
        tool=finding.tool or "",
        severity=finding.severity or "",
        message=(finding.message or "")[:300],
        file_path=finding.file_path or "N/A",
        line_number=finding.line_number or "?",
        cwe_id=finding.cwe_id or "N/A",
        verdict=finding.ai_triage_verdict or "uncertain",
        reasoning=(finding.ai_triage_reason or "")[:600],
    )
    try:
        result = await llm.generate_json(prompt)
        if not isinstance(result, dict):
            return {"evidence_grounding": 0, "specificity": 0, "verdict_consistency": 0, "error": "bad_json"}
        # Clamp scores to 1-5
        for key in ("evidence_grounding", "specificity", "verdict_consistency"):
            val = result.get(key, 0)
            result[key] = max(1, min(5, int(val))) if isinstance(val, (int, float)) else 0
        return result
    except Exception as exc:
        return {"evidence_grounding": 0, "specificity": 0, "verdict_consistency": 0, "error": str(exc)}


async def run_eval() -> None:
    await init_db()

    llm = LangChainLLMGateway()
    if not llm.available():
        print("ERROR: LLM not available — configure LLM_PROVIDER and API key in .env")
        sys.exit(1)

    # Determine which finding IDs to evaluate
    target_ids: set[int] | None = None
    if SEEDED_IDS.exists() and _SPLIT != "all":
        gt_data = json.loads(GROUND_TRUTH.read_text())
        valid_labels = {f["label"] for f in gt_data["findings"] if f.get("split") == _SPLIT}
        seeded = json.loads(SEEDED_IDS.read_text())
        target_ids = {e["id"] for e in seeded if e["label"] in valid_labels}

    async with AsyncSessionLocal() as session:
        q = select(Finding).where(Finding.ai_triage_reason.isnot(None))
        if target_ids:
            q = q.where(Finding.id.in_(target_ids))
        q = q.order_by(Finding.triaged_at.desc()).limit(_LIMIT)
        findings = (await session.execute(q)).scalars().all()

    if not findings:
        print("No triaged findings found. Run eval_triage.py first.")
        sys.exit(1)

    print(f"\nLLM-as-Judge evaluation — {len(findings)} findings (split={_SPLIT})\n")
    print(f"{'ID':>5}  {'Verdict':<24} {'EG':>3} {'SP':>3} {'VC':>3}  Comment")
    print("-" * 80)

    results = []
    for f in findings:
        scores = await score_reasoning(llm, f)
        eg = scores.get("evidence_grounding", 0)
        sp = scores.get("specificity", 0)
        vc = scores.get("verdict_consistency", 0)
        comment = scores.get("overall_comment", scores.get("error", ""))[:50]

        print(f"{f.id:>5}  {(f.ai_triage_verdict or 'none'):<24} {eg:>3} {sp:>3} {vc:>3}  {comment}")
        results.append({
            "finding_id": f.id,
            "rule_id": f.rule_id,
            "verdict": f.ai_triage_verdict,
            "scores": scores,
            "avg_score": round((eg + sp + vc) / 3, 2) if eg and sp and vc else 0,
        })

    # Aggregates
    valid = [r for r in results if r["avg_score"] > 0]
    if valid:
        avg_eg = statistics.mean(r["scores"]["evidence_grounding"] for r in valid)
        avg_sp = statistics.mean(r["scores"]["specificity"] for r in valid)
        avg_vc = statistics.mean(r["scores"]["verdict_consistency"] for r in valid)
        avg_overall = statistics.mean(r["avg_score"] for r in valid)

        print("\n" + "=" * 60)
        print("LLM-AS-JUDGE SUMMARY")
        print("=" * 60)
        print(f"Findings evaluated        : {len(valid)}/{len(results)}")
        print(f"Evidence grounding avg    : {avg_eg:.2f} / 5")
        print(f"Specificity avg           : {avg_sp:.2f} / 5")
        print(f"Verdict consistency avg   : {avg_vc:.2f} / 5")
        print(f"Overall quality score     : {avg_overall:.2f} / 5")
        print(f"Quality >= 3 (acceptable) : {sum(1 for r in valid if r['avg_score'] >= 3)}/{len(valid)}")
        print("=" * 60)

    # Save results
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    out_path = DATA_DIR / f"reasoning_quality_{ts}.json"
    out_path.write_text(json.dumps({
        "timestamp": ts,
        "split": _SPLIT,
        "limit": _LIMIT,
        "summary": {
            "total": len(results),
            "evaluated": len(valid),
            "avg_evidence_grounding": round(avg_eg, 2) if valid else 0,
            "avg_specificity": round(avg_sp, 2) if valid else 0,
            "avg_verdict_consistency": round(avg_vc, 2) if valid else 0,
            "avg_overall": round(avg_overall, 2) if valid else 0,
        } if valid else {"total": len(results), "evaluated": 0},
        "results": results,
    }, indent=2, ensure_ascii=False))
    print(f"\nResults saved to {out_path}")


if __name__ == "__main__":
    asyncio.run(run_eval())
