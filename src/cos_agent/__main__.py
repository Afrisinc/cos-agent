"""Command line entry point.

cos-agent serve                    run the web service (Telegram + webhooks)
cos-agent chat                     talk to the agent in your terminal (local dev)
cos-agent job morning-brief        run a scheduled job once (used by CronJobs)
cos-agent approve|reject <id>      decide a pending approval from the terminal
cos-agent set-webhook <url>        register the Telegram webhook
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Awaitable, Callable
from typing import TypeVar

from cos_agent.config import get_settings
from cos_agent.container import Container
from cos_agent.jobs import JOBS
from cos_agent.log import configure_logging

T = TypeVar("T")


async def _with_container[T](fn: Callable[[Container], Awaitable[T]]) -> T:
    container = await Container.build(get_settings())
    try:
        return await fn(container)
    finally:
        await container.close()


async def _chat(container: Container) -> None:
    print("AFRISINC Chief of Staff. Ctrl-D to quit, /reset for a fresh conversation.")
    while True:
        try:
            text = await asyncio.to_thread(input, "\nyou > ")
        except EOFError:
            return
        if text.strip() == "/reset":
            await container.sessions.reset("cli", "local")
            print("(reset)")
            continue
        if text.strip():
            result = await container.chat("cli", "local", text)
            print(f"\ncos > {result.text}\n   (${result.cost_usd:.4f}, tools: {result.tool_calls})")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cos-agent")
    sub = parser.add_subparsers(dest="cmd", required=True)
    serve = sub.add_parser("serve")
    serve.add_argument("--host", default="0.0.0.0")  # noqa: S104 - container networking
    serve.add_argument("--port", type=int, default=8080)
    sub.add_parser("chat")
    job = sub.add_parser("job")
    job.add_argument("name", choices=sorted(JOBS))
    job.add_argument("--dry-run", action="store_true", help="print instead of notifying")
    for verb in ("approve", "reject"):
        sub.add_parser(verb).add_argument("approval_id")
    hook = sub.add_parser("set-webhook")
    hook.add_argument("url", help="public https URL ending in /telegram/webhook")
    args = parser.parse_args(argv)

    settings = get_settings()
    configure_logging(settings.log_level)

    if args.cmd == "serve":
        import uvicorn

        from cos_agent.api.app import create_app

        uvicorn.run(create_app(settings), host=args.host, port=args.port, proxy_headers=True)
        return 0

    if args.cmd == "chat":
        asyncio.run(_with_container(_chat))
        return 0

    if args.cmd == "job":

        async def run_job(c: Container) -> None:
            result = await c.run_job(args.name, JOBS[args.name], notify=not args.dry_run)
            if args.dry_run:
                print(result.text)

        asyncio.run(_with_container(run_job))
        return 0

    if args.cmd in ("approve", "reject"):

        async def decide(c: Container) -> None:
            print(
                await c.approvals.decide(
                    args.approval_id, approved=args.cmd == "approve", decided_by="owner:cli"
                )
            )

        asyncio.run(_with_container(decide))
        return 0

    if args.cmd == "set-webhook":

        async def set_hook(c: Container) -> None:
            if c.telegram is None or settings.telegram_webhook_secret is None:
                sys.exit(
                    "Set COS_TELEGRAM_BOT_TOKEN, COS_TELEGRAM_OWNER_CHAT_ID and "
                    "COS_TELEGRAM_WEBHOOK_SECRET first."
                )
            await c.telegram.set_webhook(
                args.url, settings.telegram_webhook_secret.get_secret_value()
            )
            print("Webhook registered.")

        asyncio.run(_with_container(set_hook))
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
