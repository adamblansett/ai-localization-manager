import base64
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.config import Settings


async def fetch_github_file(
    *,
    repository: str,
    branch: str,
    path: str,
    settings: Settings,
) -> tuple[str, str]:
    """Fetch UTF-8 file content and blob SHA from GitHub Contents API."""
    clean_repo = repository.strip().strip("/")
    clean_path = path.strip().lstrip("/")
    url = f"{settings.github_api_base_url.rstrip('/')}/repos/{clean_repo}/contents/{clean_path}"
    headers: dict[str, str] = {"Accept": "application/vnd.github+json"}
    if settings.github_token.strip():
        headers["Authorization"] = f"Bearer {settings.github_token.strip()}"

    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(url, params={"ref": branch}, headers=headers)
        resp.raise_for_status()
        data = resp.json()

    encoded = str(data.get("content", "")).replace("\n", "")
    decoded = base64.b64decode(encoded).decode("utf-8")
    sha = str(data.get("sha") or "")
    return decoded, sha


async def open_github_localization_pr(
    *,
    repository: str,
    base_branch: str,
    head_branch: str,
    title: str,
    body: str,
    files: list[dict[str, Any]],
    settings: Settings,
) -> str:
    """Create a branch, commit exported bundles, and open a PR on GitHub."""
    if not settings.github_token.strip():
        raise ValueError("GITHUB_TOKEN is required when dry_run=false.")

    clean_repo = repository.strip().strip("/")
    api_base = settings.github_api_base_url.rstrip("/")
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {settings.github_token.strip()}",
    }

    async with httpx.AsyncClient(timeout=20.0) as client:
        ref_resp = await client.get(
            f"{api_base}/repos/{clean_repo}/git/ref/heads/{base_branch}",
            headers=headers,
        )
        ref_resp.raise_for_status()
        base_sha = str(ref_resp.json()["object"]["sha"])

        branch_resp = await client.post(
            f"{api_base}/repos/{clean_repo}/git/refs",
            headers=headers,
            json={"ref": f"refs/heads/{head_branch}", "sha": base_sha},
        )
        if branch_resp.status_code not in (201, 422):
            branch_resp.raise_for_status()

        for item in files:
            file_path = str(item["path"]).lstrip("/")
            existing_sha: str | None = None
            probe = await client.get(
                f"{api_base}/repos/{clean_repo}/contents/{file_path}",
                params={"ref": head_branch},
                headers=headers,
            )
            if probe.status_code == 200:
                existing_sha = str(probe.json().get("sha") or "")

            put_payload: dict[str, Any] = {
                "message": f"chore(l10n): update {item['locale']} bundle",
                "content": base64.b64encode(str(item["content"]).encode("utf-8")).decode("ascii"),
                "branch": head_branch,
            }
            if existing_sha:
                put_payload["sha"] = existing_sha

            up_resp = await client.put(
                f"{api_base}/repos/{clean_repo}/contents/{file_path}",
                headers=headers,
                json=put_payload,
            )
            up_resp.raise_for_status()

        pr_resp = await client.post(
            f"{api_base}/repos/{clean_repo}/pulls",
            headers=headers,
            json={
                "title": title,
                "body": body,
                "head": head_branch,
                "base": base_branch,
            },
        )
        pr_resp.raise_for_status()
        return str(pr_resp.json()["html_url"])


def default_pr_branch_name() -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    return f"l10n/sync-{stamp}"
