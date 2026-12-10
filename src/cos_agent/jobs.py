"""Scheduled jobs. Each is a prompt run once by a Kubernetes CronJob (`cos-agent job <name>`)."""

from __future__ import annotations

from cos_agent.core import prompts

JOBS: dict[str, str] = {
    "morning-brief": prompts.MORNING_BRIEF,
    "weekly-review": prompts.WEEKLY_REVIEW,
}
