"""Seed evaluation findings into the database.

Reads data/eval/ground_truth.json and inserts findings that are not already
present (dedup_hash prevents duplicates). Prints the inserted ID mapping so
eval_triage.py can look them up.

Usage:
    env DATABASE_URL=postgresql+asyncpg://devsec:devsec@localhost:5432/devsec \
      .venv/bin/python scripts/seed_eval_findings.py
"""
import asyncio
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))

from app.infrastructure.databases.engine import AsyncSessionLocal, init_db
from app.domain.entities.finding import Finding

GROUND_TRUTH = Path(__file__).parents[1] / "data" / "eval" / "ground_truth.json"


def _dedup_hash(tool: str, rule_id: str, file_path: str, line_number) -> str:
    key = f"eval:{tool}:{rule_id}:{file_path or ''}:{line_number or 0}"
    return hashlib.sha256(key.encode()).hexdigest()[:64]


async def seed() -> None:
    await init_db()

    data = json.loads(GROUND_TRUTH.read_text())
    findings = data["findings"]

    inserted = []
    skipped = []

    async with AsyncSessionLocal() as session:
        for f in findings:
            dhash = _dedup_hash(
                f["tool"], f["rule_id"], f.get("file_path", ""), f.get("line_number")
            )

            from sqlalchemy import select
            existing = (
                await session.execute(
                    select(Finding.id).where(Finding.dedup_hash == dhash)
                )
            ).scalar_one_or_none()

            if existing is not None:
                skipped.append(
                    {"label": f["label"], "id": existing, "expected": f["expected_verdict"]}
                )
                continue

            row = Finding(
                rule_id=f["rule_id"],
                tool=f["tool"],
                severity=f["severity"],
                message=f["message"],
                file_path=f.get("file_path"),
                line_number=f.get("line_number"),
                cwe_id=f.get("cwe_id"),
                cvss_score=f.get("cvss_score"),
                status="pending_review",
                dedup_hash=dhash,
            )
            session.add(row)
            await session.flush()
            inserted.append(
                {"label": f["label"], "id": row.id, "expected": f["expected_verdict"]}
            )

        await session.commit()

    all_entries = sorted(inserted + skipped, key=lambda x: x["label"])

    print(f"\nSeeded {len(inserted)} findings, {len(skipped)} already existed.\n")
    print(f"{'Label':<8} {'ID':>6}  Expected verdict")
    print("-" * 42)
    for e in all_entries:
        print(f"{e['label']:<8} {e['id']:>6}  {e['expected']}")

    # Write id mapping for eval_triage.py
    mapping_path = GROUND_TRUTH.parent / "seeded_ids.json"
    mapping_path.write_text(json.dumps(all_entries, indent=2))
    print(f"\nID mapping written to {mapping_path}")


if __name__ == "__main__":
    asyncio.run(seed())
