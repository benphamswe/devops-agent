"""
One-off script: sync fix_status for findings whose fix_pr_url points to a
GitHub PR that is no longer open.

Usage (from repo root, with DATABASE_URL pointing at the real DB):
    python scripts/sync_pr_statuses.py

Reads GITHUB_TOKEN, GITHUB_OWNER, GITHUB_REPO, DATABASE_URL from .env / env.
Dry-run by default — pass --apply to write changes.
"""
import asyncio
import re
import sys
import httpx
from sqlalchemy import select, update

# Bootstrap settings before any app import so DATABASE_URL is resolved.
import os
from dotenv import load_dotenv
load_dotenv()


async def _fetch_pr_state(token: str, owner: str, repo: str, pr_number: int) -> dict:
    url = f"https://api.github.com/repos/{owner}/{repo}/pulls/{pr_number}"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get(url, headers=headers)
        r.raise_for_status()
        return r.json()


async def main(apply: bool) -> None:
    from app.shared.config import settings
    from app.infrastructure.databases.engine import AsyncSessionLocal
    from app.domain.entities.finding import Finding

    async with AsyncSessionLocal() as db:
        rows = list(
            (
                await db.execute(
                    select(Finding).where(
                        Finding.fix_status == "pr_open",
                        Finding.fix_pr_url.is_not(None),
                    )
                )
            )
            .scalars()
            .all()
        )

    if not rows:
        print("No pr_open findings found.")
        return

    print(f"Found {len(rows)} finding(s) with fix_status=pr_open\n")

    changes: list[tuple[int, str, str]] = []

    for f in rows:
        m = re.search(r"/pull/(\d+)$", f.fix_pr_url or "")
        if not m:
            print(f"  finding {f.id}: cannot parse PR number from {f.fix_pr_url!r}, skip")
            continue

        pr_number = int(m.group(1))
        try:
            data = await _fetch_pr_state(
                settings.github_token, settings.github_owner, settings.github_repo, pr_number
            )
        except httpx.HTTPStatusError as e:
            print(f"  finding {f.id} PR#{pr_number}: GitHub error {e.response.status_code}, skip")
            continue

        state = data.get("state", "")       # "open" | "closed"
        merged = data.get("merged", False)

        if state == "open":
            print(f"  finding {f.id} PR#{pr_number}: still open, no change")
            continue

        new_status = "pr_merged" if merged else "pr_closed"
        print(f"  finding {f.id} PR#{pr_number}: {state} merged={merged} -> fix_status={new_status}")
        changes.append((f.id, f.fix_status, new_status))

    if not changes:
        print("\nAll open PRs are genuinely open — nothing to update.")
        return

    if not apply:
        print(f"\nDry-run: {len(changes)} record(s) would be updated. Pass --apply to write.")
        return

    async with AsyncSessionLocal() as db:
        for fid, old, new in changes:
            await db.execute(
                update(Finding).where(Finding.id == fid).values(fix_status=new)
            )
        await db.commit()

    print(f"\nApplied {len(changes)} update(s).")


if __name__ == "__main__":
    apply_flag = "--apply" in sys.argv
    asyncio.run(main(apply=apply_flag))
