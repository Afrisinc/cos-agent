"""Telegram webhook: the owner's text, voice notes, commands and approval buttons."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request, status

from cos_agent.api.deps import ContainerDep
from cos_agent.channels.telegram import APPROVE, REJECT
from cos_agent.container import Container
from cos_agent.log import get_logger
from cos_agent.utils.security import constant_time_equals

log = get_logger(__name__)
router = APIRouter(prefix="/telegram", tags=["telegram"])

HELP = (
    "I'm your AFRISINC Chief of Staff. Just write or send a voice note.\n\n"
    "/pending: approvals waiting for you\n"
    "/budget: AI spend today\n"
    "/reset: start a fresh conversation (memory is kept)"
)


@router.post("/webhook", status_code=status.HTTP_200_OK)
async def webhook(
    request: Request,
    background: BackgroundTasks,
    container: ContainerDep,
    x_telegram_bot_api_secret_token: Annotated[str | None, Header()] = None,
) -> dict[str, bool]:
    secret = container.settings.telegram_webhook_secret
    if secret is None or not constant_time_equals(
        x_telegram_bot_api_secret_token, secret.get_secret_value()
    ):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED)

    update: dict[str, Any] = await request.json()
    # Answer Telegram immediately; do the work in the background.
    background.add_task(_handle_update, container, update)
    return {"ok": True}


async def _handle_update(container: Container, update: dict[str, Any]) -> None:
    try:
        if "callback_query" in update:
            await _handle_callback(container, update["callback_query"])
        elif "message" in update:
            await _handle_message(container, update["message"])
    except Exception:
        log.exception("failed to handle telegram update")
        await container.notifier.send_text("Something went wrong on my side. It's logged.")


def _is_owner(container: Container, chat_id: int | None) -> bool:
    owner = container.settings.telegram_owner_chat_id
    return owner is not None and chat_id == owner


async def _handle_message(container: Container, message: dict[str, Any]) -> None:
    chat_id = message.get("chat", {}).get("id")
    if not _is_owner(container, chat_id):
        # Silently ignore strangers; record the attempt.
        await container.audit.record(
            actor=f"telegram:{chat_id}", action="message_in", target="unknown_chat", status="denied"
        )
        return
    tg = container.telegram
    assert tg is not None

    text = (message.get("text") or message.get("caption") or "").strip()
    if voice := message.get("voice") or message.get("audio"):
        if container.transcriber is None:
            await tg.send_message(
                chat_id, "Voice notes aren't enabled yet (COS_STT_URL). Please type."
            )
            return
        audio = await tg.download_file(voice["file_id"])
        text = await container.transcriber.transcribe(audio)
        await tg.send_message(chat_id, f"🎙️ “{text}”")

    if not text:
        return
    if text.startswith("/"):
        await _handle_command(container, chat_id, text)
        return

    await tg.send_chat_action(chat_id)
    result = await container.chat("telegram", str(chat_id), text)
    await tg.send_message(chat_id, result.text or "(no reply)")


async def _handle_command(container: Container, chat_id: int, text: str) -> None:
    tg = container.telegram
    assert tg is not None
    command = text.split()[0].split("@")[0].lower()
    if command in ("/start", "/help"):
        reply = HELP
    elif command == "/reset":
        await container.sessions.reset("telegram", str(chat_id))
        reply = "Fresh conversation started. Memory is kept."
    elif command == "/budget":
        spent = await container.budget.spent_today()
        reply = f"AI spend today: ${spent:.2f} of ${container.settings.daily_budget_usd:.2f}"
    elif command == "/pending":
        pending = await container.approvals_repo.list_pending()
        if not pending:
            reply = "Nothing waiting for approval."
        else:
            for approval in pending:
                await container.notifier.send_approval(approval)
            return
    else:
        reply = f"Unknown command. {HELP}"
    await tg.send_message(chat_id, reply)


async def _handle_callback(container: Container, callback: dict[str, Any]) -> None:
    tg = container.telegram
    assert tg is not None
    message = callback.get("message", {})
    chat_id = message.get("chat", {}).get("id")
    if not _is_owner(container, chat_id) or callback.get("from", {}).get("id") != chat_id:
        await tg.answer_callback(callback["id"], "Not allowed.")
        return

    verb, _, approval_id = (callback.get("data") or "").partition(":")
    if verb not in (APPROVE, REJECT) or not approval_id:
        await tg.answer_callback(callback["id"], "Unknown action.")
        return

    await tg.answer_callback(callback["id"], "Working…")
    await tg.remove_buttons(chat_id, message["message_id"])
    outcome = await container.approvals.decide(approval_id, approved=verb == APPROVE)
    await tg.send_message(chat_id, outcome)
