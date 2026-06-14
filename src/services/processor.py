"""
End-to-end artifact pipeline:
  GitHub run_id → list artifacts → download → parse → dedup → store → notify Slack
"""
import logging
import tempfile
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ..core.db import AsyncSessionLocal
from ..core.guardrails import scrubber
from ..models.entities import Finding
from ..repositories.finding_retriever import finding_embedding_text
from .embedding_gateway import OpenAICompatEmbeddingGateway
from .enricher import enrich
from .github_client import download_artifact_files, list_artifacts
from .normalizer import parse_file

logger = logging.getLogger(__name__)

# Embed findings on ingest so RAG retrieval has vectors ready. Best-effort: if no
# embedding provider is configured, ingest proceeds without an embedding.
_embedder = OpenAICompatEmbeddingGateway()

# Artifact name prefixes we care about (case-insensitive prefix match)
PARSEABLE_PREFIXES = ("trivy", "semgrep", "codeql", "spotbugs", "dependency-check", "snyk")


async def process_run(run_id: int | str, notify_fn=None) -> dict:
    """
    Pull all SARIF/JSON artifacts for a GitHub Actions run, parse them, and
    store new findings. Returns a summary dict.

    notify_fn: optional async callable(finding_dict) called for each new critical/high finding.
    """
    run_id = str(run_id)
    logger.info("Processing run %s", run_id)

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
                new, is_dup = await _store_finding(raw)
                if is_dup:
                    total_dup += 1
                else:
                    total_new += 1
                    if notify_fn and new:
                        try:
                            await notify_fn(new)
                        except Exception:
                            logger.exception("Slack notify failed for finding %s", new.get("id"))

    logger.info("Run %s done: %d new, %d duplicates", run_id, total_new, total_dup)
    return {"run_id": run_id, "new": total_new, "duplicates": total_dup}


async def _store_finding(raw: dict) -> tuple[dict | None, bool]:
    """Insert finding if dedup_hash not seen. Returns (finding_dict, is_duplicate)."""
    async with AsyncSessionLocal() as db:
        existing = (
            await db.execute(select(Finding).where(Finding.dedup_hash == raw["dedup_hash"]))
        ).scalar_one_or_none()

        if existing:
            return None, True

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

        return {
            "id": finding.id,
            "rule_id": finding.rule_id,
            "tool": finding.tool,
            "severity": finding.severity,
            "message": finding.message,
            "file_path": finding.file_path,
            "line_number": finding.line_number,
            "github_run_id": finding.github_run_id,
        }, False
