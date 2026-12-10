"""Delegation to specialist agents (tender, ops, inbox, products).

Specialists are separate services with their own credentials. The CoS only sends them a
task and reads back a result, so a compromised specialist can't use the CoS's access.
Register each one in SPECIALISTS when it is deployed.
"""

from __future__ import annotations

from typing import Any

import httpx

from cos_agent.tools.base import Tool, ToolContext, ToolError, schema

# name -> in-cluster URL. Empty until each specialist is built.
SPECIALISTS: dict[str, str] = {
    # "ops": "http://ops-agent.cos.svc:8080/tasks",
    # "tender": "http://tender-agent.cos.svc:8080/tasks",
}
PLANNED = ["ops", "tender", "inbox", "products"]


def tools() -> list[Tool]:
    async def delegate(args: dict[str, Any], ctx: ToolContext) -> str:
        agent, task = args["agent"], args["task"]
        url = SPECIALISTS.get(agent)
        if url is None:
            return (
                f"The {agent} agent is not deployed yet. Do the task yourself with the tools "
                "you have, or tell the owner it needs that agent."
            )
        async with httpx.AsyncClient(timeout=120) as client:
            resp = await client.post(url, json={"task": task, "requested_by": ctx.actor})
        if resp.status_code >= 400:
            raise ToolError(f"{agent} agent returned {resp.status_code}")
        return str(resp.json().get("result", ""))

    return [
        Tool(
            name="delegate_to_agent",
            description=(
                "Hand a task to a specialist agent: ops (cluster, alerts), tender (bids, RFPs), "
                "inbox (AFRISINC email), products (GitHub, releases). Returns its answer."
            ),
            input_schema=schema(
                {
                    "agent": {"type": "string", "enum": PLANNED},
                    "task": {"type": "string", "description": "Clear, self-contained instruction."},
                }
            ),
            handler=delegate,
            untrusted_output=True,
        )
    ]
