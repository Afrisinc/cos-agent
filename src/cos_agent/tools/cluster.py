"""Kubernetes tools (read-only). The ServiceAccount's RBAC is the real guarantee."""

from __future__ import annotations

import asyncio
from typing import Any

from cos_agent.tools.base import Tool, ToolContext, ToolError, schema

_BAD_REASONS = {"CrashLoopBackOff", "ImagePullBackOff", "ErrImagePull", "Error", "OOMKilled"}


def _core_api() -> Any:
    try:
        from kubernetes import client, config
    except ImportError as exc:  # optional dependency
        raise ToolError("kubernetes client not installed (pip install 'cos-agent[k8s]')") from exc
    try:
        config.load_incluster_config()  # type: ignore[no-untyped-call]
    except config.ConfigException:
        config.load_kube_config()  # type: ignore[no-untyped-call]
    return client.CoreV1Api()


def _unhealthy_pods(namespace: str | None) -> str:
    api = _core_api()
    pods = (
        api.list_namespaced_pod(namespace) if namespace else api.list_pod_for_all_namespaces()
    ).items
    problems: list[str] = []
    for pod in pods:
        phase = pod.status.phase
        for cs in pod.status.container_statuses or []:
            waiting = cs.state.waiting.reason if cs.state and cs.state.waiting else None
            terminated = (
                cs.last_state.terminated.reason
                if cs.last_state and cs.last_state.terminated
                else None
            )
            if (
                waiting in _BAD_REASONS
                or cs.restart_count >= 5
                or phase not in ("Running", "Succeeded")
            ):
                problems.append(
                    f"- {pod.metadata.namespace}/{pod.metadata.name} [{cs.name}] phase={phase} "
                    f"waiting={waiting} last_exit={terminated} restarts={cs.restart_count}"
                )
    return "\n".join(problems) if problems else f"All {len(pods)} pods look healthy."


def _warning_events(namespace: str | None, limit: int = 25) -> str:
    api = _core_api()
    kwargs = {"field_selector": "type=Warning"}
    events = (
        api.list_namespaced_event(namespace, **kwargs)
        if namespace
        else api.list_event_for_all_namespaces(**kwargs)
    ).items
    events.sort(
        key=lambda e: e.last_timestamp or e.event_time or e.metadata.creation_timestamp,
        reverse=True,
    )
    lines = [
        f"- {e.involved_object.namespace}/{e.involved_object.name}: {e.reason} - {e.message}"
        for e in events[:limit]
    ]
    return "\n".join(lines) if lines else "No warning events."


def tools() -> list[Tool]:
    async def health(args: dict[str, Any], _: ToolContext) -> str:
        return await asyncio.to_thread(_unhealthy_pods, args.get("namespace"))

    async def events(args: dict[str, Any], _: ToolContext) -> str:
        return await asyncio.to_thread(_warning_events, args.get("namespace"))

    ns = {"namespace": {"type": ["string", "null"], "description": "null = all namespaces"}}
    return [
        Tool(
            name="cluster_unhealthy_pods",
            description=(
                "List failing, crash-looping or frequently restarting pods on the Rancher cluster."
            ),
            input_schema=schema(ns),
            handler=health,
            untrusted_output=True,
        ),
        Tool(
            name="cluster_warning_events",
            description=(
                "Recent Kubernetes warning events, newest first. Use to explain why pods fail."
            ),
            input_schema=schema(ns),
            handler=events,
            untrusted_output=True,
        ),
    ]
