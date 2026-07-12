"""
GitHub API client — fetch workflow run artifacts and download SARIF/JSON files.
"""
import base64
import io
import logging
import zipfile

import httpx

from app.shared.config import settings

logger = logging.getLogger(__name__)

GITHUB_API = "https://api.github.com"


def _headers() -> dict:
    return {
        "Authorization": f"Bearer {settings.github_token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


async def list_workflow_runs(workflow_name: str = "", branch: str = "main", per_page: int = 20) -> list[dict]:
    """List recent workflow runs. Filter by workflow_name if provided."""
    url = f"{GITHUB_API}/repos/{settings.github_owner}/{settings.github_repo}/actions/runs"
    params: dict = {"per_page": per_page, "branch": branch}
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.get(url, headers=_headers(), params=params)
        resp.raise_for_status()
        runs = resp.json().get("workflow_runs", [])
    if workflow_name:
        runs = [r for r in runs if r.get("name") == workflow_name or r.get("workflow_id") == workflow_name]
    return runs


async def list_artifacts(run_id: int | str) -> list[dict]:
    url = f"{GITHUB_API}/repos/{settings.github_owner}/{settings.github_repo}/actions/runs/{run_id}/artifacts"
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.get(url, headers=_headers())
        resp.raise_for_status()
        return resp.json().get("artifacts", [])


async def get_default_branch() -> str:
    url = f"{GITHUB_API}/repos/{settings.github_owner}/{settings.github_repo}"
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(url, headers=_headers())
        resp.raise_for_status()
        return resp.json()["default_branch"]


async def get_branch_sha(branch: str) -> str:
    url = f"{GITHUB_API}/repos/{settings.github_owner}/{settings.github_repo}/git/ref/heads/{branch}"
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(url, headers=_headers())
        resp.raise_for_status()
        return resp.json()["object"]["sha"]


async def create_branch(branch_name: str, from_sha: str) -> None:
    url = f"{GITHUB_API}/repos/{settings.github_owner}/{settings.github_repo}/git/refs"
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.post(url, headers=_headers(), json={
            "ref": f"refs/heads/{branch_name}",
            "sha": from_sha,
        })
        # Idempotent: a branch left over from a previous fix attempt is fine — reuse it
        # instead of aborting the whole flow with a 422 "Reference already exists".
        if resp.status_code == 422 and "already exists" in resp.text.lower():
            logger.info("Branch %s already exists — reusing it", branch_name)
            return
        resp.raise_for_status()


async def get_file(path: str, branch: str) -> dict:
    """Returns {content (decoded str), sha, encoding}"""
    url = f"{GITHUB_API}/repos/{settings.github_owner}/{settings.github_repo}/contents/{path}"
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(url, headers=_headers(), params={"ref": branch})
        resp.raise_for_status()
        data = resp.json()
        content = base64.b64decode(data["content"]).decode()
        return {"content": content, "sha": data["sha"]}


async def update_file(path: str, branch: str, content: str, file_sha: str, message: str) -> None:
    url = f"{GITHUB_API}/repos/{settings.github_owner}/{settings.github_repo}/contents/{path}"
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.put(url, headers=_headers(), json={
            "message": message,
            "content": base64.b64encode(content.encode()).decode(),
            "sha": file_sha,
            "branch": branch,
        })
        resp.raise_for_status()


async def create_pull_request(title: str, body: str, head: str, base: str) -> str:
    """Returns the PR URL. If a PR already exists for this head branch, returns that one."""
    url = f"{GITHUB_API}/repos/{settings.github_owner}/{settings.github_repo}/pulls"
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.post(url, headers=_headers(), json={
            "title": title,
            "body": body,
            "head": head,
            "base": base,
        })
        # Idempotent: re-running a fix that already has an open PR returns the existing one.
        if resp.status_code == 422 and "pull request already exists" in resp.text.lower():
            existing = await client.get(url, headers=_headers(), params={
                "head": f"{settings.github_owner}:{head}",
                "state": "open",
            })
            existing.raise_for_status()
            prs = existing.json()
            if prs:
                logger.info("PR already open for %s — returning existing", head)
                return prs[0]["html_url"]
        resp.raise_for_status()
        return resp.json()["html_url"]


async def get_pr_files(pr_number: int, owner: str = "", repo: str = "") -> list[dict]:
    """Return list of changed files in a PR. Each dict has: filename, status, additions, deletions, patch."""
    _owner = owner or settings.github_owner
    _repo = repo or settings.github_repo
    url = f"{GITHUB_API}/repos/{_owner}/{_repo}/pulls/{pr_number}/files"
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.get(url, headers=_headers(), params={"per_page": 100})
        resp.raise_for_status()
        return resp.json()


async def post_pr_comment(pr_number: int, body: str, owner: str = "", repo: str = "") -> str:
    """Post a comment on a PR/issue. Returns the comment HTML URL."""
    _owner = owner or settings.github_owner
    _repo = repo or settings.github_repo
    url = f"{GITHUB_API}/repos/{_owner}/{_repo}/issues/{pr_number}/comments"
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.post(url, headers=_headers(), json={"body": body})
        if resp.is_error:
            # Surface GitHub's reason (e.g. "Resource not accessible by personal access token")
            # — a 403 here usually means the token lacks write access to _owner/_repo.
            logger.error(
                "post_pr_comment %s/%s#%d failed: %d %s",
                _owner, _repo, pr_number, resp.status_code, resp.text,
            )
            resp.raise_for_status()
        return resp.json()["html_url"]


async def download_artifact_files(artifact: dict) -> list[tuple[str, bytes]]:
    """
    Download a zip artifact and return list of (filename, content) for parseable files.
    Only extracts .sarif and .json files; skips HTML/txt.
    """
    download_url = artifact["archive_download_url"]
    async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
        resp = await client.get(download_url, headers=_headers())
        if resp.status_code == 410:
            logger.warning("Artifact %s has expired (410 Gone) — skipping", artifact.get("name"))
            return []
        resp.raise_for_status()

    files = []
    try:
        with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
            for name in zf.namelist():
                if name.endswith((".sarif", ".json")):
                    # Zip bomb guard: skip files > 50 MB
                    info = zf.getinfo(name)
                    if info.file_size > 50 * 1024 * 1024:
                        logger.warning("Skipping oversized file %s (%d bytes)", name, info.file_size)
                        continue
                    files.append((name, zf.read(name)))
    except zipfile.BadZipFile:
        logger.exception("Bad zip for artifact %s", artifact.get("name"))
    return files
