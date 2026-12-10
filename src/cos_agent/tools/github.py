"""GitHub tools: read open work across the org; open issues only with approval."""

from __future__ import annotations

import re
from typing import Any

import httpx

from cos_agent.config import Settings
from cos_agent.tools.base import Risk, Tool, ToolContext, ToolError, schema

API = "https://api.github.com"

# GitHub repository names: letters, digits, '.', '-', '_' (max 100). No slashes, so the name
# can't change which API endpoint is called, and no search qualifiers (spaces, ':').
_REPO_NAME = re.compile(r"^[A-Za-z0-9._-]{1,100}$")


def validate_repo(args: dict[str, Any]) -> None:
    repo = args.get("repo")
    if repo is None:
        return
    if not isinstance(repo, str) or not _REPO_NAME.fullmatch(repo) or repo in {".", ".."}:
        raise ToolError(
            f"invalid repository name {repo!r}: use the bare repo name, e.g. 'cos-agent'"
        )


def tools(settings: Settings) -> list[Tool]:
    assert settings.github_token is not None
    headers = {
        "Authorization": f"Bearer {settings.github_token.get_secret_value()}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "cos-agent",
    }
    org = settings.github_org

    async def _get(path: str, params: dict[str, Any]) -> Any:
        async with httpx.AsyncClient(base_url=API, headers=headers, timeout=20) as client:
            resp = await client.get(path, params=params)
        if resp.status_code >= 400:
            raise ToolError(f"GitHub API {resp.status_code}: {resp.text[:200]}")
        return resp.json()

    async def open_items(args: dict[str, Any], _: ToolContext) -> str:
        scope = f"repo:{org}/{args['repo']}" if args.get("repo") else f"org:{org}"
        kind = args["kind"]
        data = await _get(
            "/search/issues",
            {"q": f"{scope} is:open is:{kind}", "sort": "updated", "per_page": 20},
        )
        items = data.get("items", [])
        if not items:
            return f"No open {kind}s."
        lines = [
            f"- {i['repository_url'].rsplit('/', 1)[-1]}#{i['number']} {i['title']} "
            f"(by {i['user']['login']}, updated {i['updated_at'][:10]})"
            for i in items
        ]
        return f"{data.get('total_count', len(items))} open {kind}s (latest 20):\n" + "\n".join(
            lines
        )

    async def create_issue(args: dict[str, Any], _: ToolContext) -> str:
        async with httpx.AsyncClient(base_url=API, headers=headers, timeout=20) as client:
            resp = await client.post(
                f"/repos/{org}/{args['repo']}/issues",
                json={"title": args["title"], "body": args["body"]},
            )
        if resp.status_code >= 400:
            raise ToolError(f"GitHub API {resp.status_code}: {resp.text[:200]}")
        return f"Created {resp.json()['html_url']}"

    return [
        Tool(
            name="github_open_items",
            description=f"List open pull requests or issues in the {org} GitHub org.",
            input_schema=schema(
                {
                    "kind": {"type": "string", "enum": ["pr", "issue"]},
                    "repo": {
                        "type": ["string", "null"],
                        "description": "Repo name only; null for the whole org.",
                    },
                }
            ),
            handler=open_items,
            untrusted_output=True,
            validate=validate_repo,
        ),
        Tool(
            name="github_create_issue",
            description=(
                "Open a GitHub issue. Requires the owner's approval; the call only queues it."
            ),
            input_schema=schema(
                {
                    "repo": {"type": "string"},
                    "title": {"type": "string"},
                    "body": {"type": "string"},
                }
            ),
            handler=create_issue,
            risk=Risk.EXTERNAL,
            validate=validate_repo,
            summarize=lambda a: f"Open GitHub issue in {org}/{a['repo']}: “{a['title']}”",
        ),
    ]
