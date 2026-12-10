"""Inbound system events that wake the agent (Alertmanager today; GitHub, email later)."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends

from cos_agent.api.deps import ContainerDep, require_webhook_token
from cos_agent.core.prompts import ALERT_TRIAGE
from cos_agent.utils.security import fence_untrusted
from cos_agent.utils.text import truncate

router = APIRouter(
    prefix="/webhooks", tags=["webhooks"], dependencies=[Depends(require_webhook_token)]
)


@router.post("/alertmanager", status_code=202)
async def alertmanager(
    payload: dict[str, Any], background: BackgroundTasks, container: ContainerDep
) -> dict[str, str]:
    alerts = [
        {
            "status": a.get("status"),
            "labels": a.get("labels", {}),
            "summary": a.get("annotations", {}).get("summary"),
            "startsAt": a.get("startsAt"),
        }
        for a in payload.get("alerts", [])
    ]
    if not alerts or all(a["status"] == "resolved" for a in alerts):
        return {"status": "ignored"}

    body = truncate(json.dumps(alerts, indent=1, sort_keys=True), 15_000)
    prompt = ALERT_TRIAGE.format(alerts=fence_untrusted("alertmanager", body))
    background.add_task(container.run_job, "alert-triage", prompt)
    return {"status": "accepted"}
