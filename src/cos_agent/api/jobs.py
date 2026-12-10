"""Internal job trigger. CronJobs call this so jobs run inside the single service instance
(one writer for memory and the logbook). Not exposed by the Ingress."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException

from cos_agent.api.deps import ContainerDep, require_webhook_token
from cos_agent.jobs import JOBS

router = APIRouter(
    prefix="/internal/jobs", tags=["jobs"], dependencies=[Depends(require_webhook_token)]
)


@router.post("/{name}", status_code=202)
async def trigger(
    name: str, background: BackgroundTasks, container: ContainerDep
) -> dict[str, str]:
    prompt = JOBS.get(name)
    if prompt is None:
        raise HTTPException(404, f"unknown job {name!r}")
    background.add_task(container.run_job, name, prompt)
    return {"status": "accepted", "job": name}
