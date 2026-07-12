import asyncio
import hashlib
import hmac
import logging

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel

from app.shared.config import settings
from app.infrastructure.parsers.processor import process_run

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhook", tags=["webhook"])


class PipelineCompletePayload(BaseModel):
    run_id: int | str
    repository: str = ""
    pipeline_status: str = "unknown"
    sha: str = ""
    ref: str = ""
    actor: str = ""


def _verify_token(x_webhook_token: str = Header(default="")):
    if settings.ci_webhook_token and x_webhook_token != settings.ci_webhook_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid webhook token")


@router.post("/pipeline-complete", status_code=202, dependencies=[Depends(_verify_token)])
async def pipeline_complete(payload: PipelineCompletePayload):
    """
    Called by GitHub Actions (essay security.yml) after CI scan completes.
    Kicks off artifact processing in background so webhook returns immediately.
    """
    from app.interfaces.slack.events import notify_run_digest
    from ..slack.app import slack_app

    async def _digest(items: list[dict]):
        await notify_run_digest(slack_app, items, actor=payload.actor)

    asyncio.create_task(process_run(payload.run_id, digest_fn=_digest))

    logger.info("Queued processing for run %s (%s)", payload.run_id, payload.pipeline_status)
    return {"accepted": True, "run_id": payload.run_id}


@router.post("/github", status_code=202)
async def github_events(request: Request, x_hub_signature_256: str = Header(default="")):
    """
    Receives GitHub webhook events (pull_request opened/synchronize).
    Verifies HMAC-SHA256 signature when GITHUB_WEBHOOK_SECRET is set.
    """
    body = await request.body()

    # Signature verification
    if settings.github_webhook_secret:
        mac = hmac.new(settings.github_webhook_secret.encode(), body, hashlib.sha256)
        expected = "sha256=" + mac.hexdigest()
        if not hmac.compare_digest(expected, x_hub_signature_256):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid GitHub signature")

    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    event_type = request.headers.get("X-GitHub-Event", "")
    action = payload.get("action", "")

    if event_type == "pull_request" and action in ("opened", "synchronize", "reopened"):
        pr = payload.get("pull_request", {})
        pr_number = pr.get("number")
        pr_title = pr.get("title", "")
        pr_author = pr.get("user", {}).get("login", "unknown")
        repo_data = payload.get("repository", {})
        owner = repo_data.get("owner", {}).get("login", settings.github_owner)
        repo = repo_data.get("name", settings.github_repo)

        from app.infrastructure.integrations.pr_reviewer import review_pr
        asyncio.create_task(review_pr(
            pr_number=pr_number,
            pr_title=pr_title,
            pr_author=pr_author,
            owner=owner,
            repo=repo,
        ))
        logger.info("Queued PR review for PR #%d in %s/%s (%s)", pr_number, owner, repo, action)

    elif event_type == "pull_request" and action == "closed":
        pr = payload.get("pull_request", {})
        pr_url = pr.get("html_url", "")
        merged = pr.get("merged", False)
        new_fix_status = "pr_merged" if merged else "pr_closed"

        if pr_url:
            from app.infrastructure.repositories.finding_repository import SqlAlchemyFindingRepository
            repo_obj = SqlAlchemyFindingRepository()
            finding = await repo_obj.get_by_pr_url(pr_url)
            if finding is not None:
                await repo_obj.update_fields(finding.id, fix_status=new_fix_status)
                logger.info(
                    "Updated finding %d fix_status to %s (PR %s)",
                    finding.id, new_fix_status, pr_url,
                )

    return {"accepted": True, "event": event_type, "action": action}
