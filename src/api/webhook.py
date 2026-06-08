import asyncio
import logging

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel

from ..core.config import settings
from ..services.processor import process_run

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
    from ..slack.events import notify_new_finding
    from ..slack.app import slack_app

    async def _notify(finding: dict):
        await notify_new_finding(slack_app, finding)

    asyncio.create_task(process_run(payload.run_id, notify_fn=_notify))

    logger.info("Queued processing for run %s (%s)", payload.run_id, payload.pipeline_status)
    return {"accepted": True, "run_id": payload.run_id}
