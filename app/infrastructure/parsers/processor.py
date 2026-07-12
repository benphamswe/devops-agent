"""
End-to-end artifact pipeline:
  GitHub run_id → list artifacts → download → parse → dedup → store → notify Slack
"""
import logging
import tempfile
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.infrastructure.databases.engine import AsyncSessionLocal
from app.shared.guardrails import scrubber
from app.domain.entities.finding import Finding
from app.infrastructure.repositories.finding_retriever import finding_embedding_text
from app.infrastructure.embeddings.embedding_gateway import OpenAICompatEmbeddingGateway
from app.infrastructure.parsers.enricher import enrich
from app.infrastructure.integrations.github_client import download_artifact_files, list_artifacts
from app.infrastructure.parsers.normalizer import parse_file

logger = logging.getLogger(__name__)

# Embed findings on ingest so RAG retrieval has vectors ready. Best-effort: if no
# embedding provider is configured, ingest proceeds without an embedding.
_embedder = OpenAICompatEmbeddingGateway()

# Artifact name prefixes we care about (case-insensitive prefix match)
PARSEABLE_PREFIXES = ("trivy", "semgrep", "codeql", "spotbugs", "dependency-check", "snyk")


async def process_run(run_id: int | str, digest_fn=None) -> dict:
    """
    Pull all SARIF/JSON artifacts for a GitHub Actions run, parse them, and
    store new findings. Returns a summary dict.

    digest_fn: optional async callable(items) called once at the end with the list of
    critical/high findings seen in this run (new + still-unfixed duplicates). Each item
    is a finding dict plus an "is_new" flag. The caller decides how to present it.
    """
    run_id = str(run_id)
    logger.info("Processing run %s", run_id)

    # Critical/high findings seen this run, keyed by id to dedupe repeats across artifacts.
    digest_items: dict[int, dict] = {}

    artifacts = await list_artifacts(run_id)
    parseable = [
        a for a in artifacts
        if any(a["name"].lower().startswith(p) for p in PARSEABLE_PREFIXES)
    ]
    logger.info("Run %s: %d total artifacts, %d parseable", run_id, len(artifacts), len(parseable))

    total_new = 0
    total_dup = 0

    for artifact in parseable:
        try:
            files = await download_artifact_files(artifact)
        except Exception:
            logger.exception("Failed to download artifact %s", artifact["name"])
            continue

        for filename, content in files:
            with tempfile.NamedTemporaryFile(suffix=Path(filename).suffix, delete=False) as tmp:
                tmp.write(content)
                tmp_path = tmp.name

            try:
                raw_findings = parse_file(tmp_path)
            except Exception:
                logger.exception("Failed to parse %s from artifact %s", filename, artifact["name"])
                continue
            finally:
                Path(tmp_path).unlink(missing_ok=True)

            for raw in raw_findings:
                raw["github_run_id"] = run_id
                # Enrich with CVSS score + OWASP Top 10 category
                enrich(raw)
                # Scrub PII / secrets from message field before storing
                if raw.get("message"):
                    raw["message"] = scrubber.scrub(raw["message"])
                finding, is_dup = await _store_finding(raw)
                if is_dup:
                    total_dup += 1
                else:
                    total_new += 1
                if finding and finding["severity"] in ("critical", "high"):
                    digest_items.setdefault(finding["id"], {**finding, "is_new": not is_dup})

    logger.info("Run %s done: %d new, %d duplicates", run_id, total_new, total_dup)

    if digest_fn and digest_items:
        try:
            await digest_fn(list(digest_items.values()))
        except Exception:
            logger.exception("Run digest notify failed for run %s", run_id)

    return {"run_id": run_id, "new": total_new, "duplicates": total_dup}


def _finding_to_dict(f: Finding) -> dict:
    return {
        "id": f.id,
        "rule_id": f.rule_id,
        "tool": f.tool,
        "severity": f.severity,
        "message": f.message,
        "file_path": f.file_path,
        "line_number": f.line_number,
        "github_run_id": f.github_run_id,
        "status": f.status,
    }


async def _store_finding(raw: dict) -> tuple[dict | None, bool]:
    """Insert finding if dedup_hash not seen. Returns (finding_dict, is_duplicate).

    On duplicate, returns the EXISTING finding's data (so callers can surface
    still-unfixed findings re-seen in this run), not None.
    """
    async with AsyncSessionLocal() as db:
        existing = (
            await db.execute(select(Finding).where(Finding.dedup_hash == raw["dedup_hash"]))
        ).scalar_one_or_none()

        if existing:
            return _finding_to_dict(existing), True

        finding = Finding(**{k: v for k, v in raw.items() if hasattr(Finding, k)})
        # Best-effort embedding for RAG retrieval; never blocks ingest on failure.
        try:
            if _embedder.available():
                vec = await _embedder.embed(finding_embedding_text(finding))
                if vec:
                    finding.embedding = vec
        except Exception:
            logger.exception("Embedding failed for finding %s", raw.get("dedup_hash"))
        db.add(finding)
        try:
            await db.commit()
            await db.refresh(finding)
        except IntegrityError:
            await db.rollback()
            return None, True

        return _finding_to_dict(finding), False
