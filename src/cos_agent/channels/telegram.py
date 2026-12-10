"""Telegram Bot API client (plain HTTP, no framework) and the owner notifier."""

from __future__ import annotations

import contextlib
from typing import Any

import httpx

from cos_agent.log import get_logger
from cos_agent.storage.models import ApprovalRequest
from cos_agent.utils.text import chunk

log = get_logger(__name__)

APPROVE = "approve"
REJECT = "reject"


class TelegramClient:
    def __init__(self, token: str) -> None:
        self._base = f"https://api.telegram.org/bot{token}"
        self._file_base = f"https://api.telegram.org/file/bot{token}"
        self._http = httpx.AsyncClient(timeout=30)

    async def close(self) -> None:
        await self._http.aclose()

    async def _call(self, method: str, **payload: Any) -> Any:
        resp = await self._http.post(f"{self._base}/{method}", json=payload)
        data = resp.json()
        if not data.get("ok"):
            # Never log the URL: it contains the bot token.
            log.error(
                "telegram call failed", extra={"method": method, "error": data.get("description")}
            )
            raise RuntimeError(f"Telegram {method} failed: {data.get('description')}")
        return data["result"]

    async def send_message(self, chat_id: int, text: str, **extra: Any) -> None:
        parts = chunk(text)
        for i, part in enumerate(parts):
            # Attach buttons etc. only to the last chunk.
            kwargs = extra if i == len(parts) - 1 else {}
            await self._call("sendMessage", chat_id=chat_id, text=part, **kwargs)

    async def send_chat_action(self, chat_id: int, action: str = "typing") -> None:
        with contextlib.suppress(RuntimeError):  # cosmetic only
            await self._call("sendChatAction", chat_id=chat_id, action=action)

    async def answer_callback(self, callback_id: str, text: str = "") -> None:
        await self._call("answerCallbackQuery", callback_query_id=callback_id, text=text[:190])

    async def remove_buttons(self, chat_id: int, message_id: int) -> None:
        await self._call(
            "editMessageReplyMarkup",
            chat_id=chat_id,
            message_id=message_id,
            reply_markup={"inline_keyboard": []},
        )

    async def download_file(self, file_id: str, max_bytes: int = 20_000_000) -> bytes:
        info = await self._call("getFile", file_id=file_id)
        if info.get("file_size", 0) > max_bytes:
            raise ValueError("file too large")
        resp = await self._http.get(f"{self._file_base}/{info['file_path']}")
        resp.raise_for_status()
        return resp.content

    async def set_webhook(self, url: str, secret: str) -> None:
        await self._call(
            "setWebhook",
            url=url,
            secret_token=secret,
            allowed_updates=["message", "callback_query"],
            drop_pending_updates=True,
        )


class TelegramNotifier:
    """Sends everything to the single owner chat."""

    def __init__(self, client: TelegramClient, owner_chat_id: int) -> None:
        self._client = client
        self._chat_id = owner_chat_id

    async def send_text(self, text: str) -> None:
        await self._client.send_message(self._chat_id, text)

    async def send_approval(self, approval: ApprovalRequest) -> None:
        await self._client.send_message(
            self._chat_id,
            f"🔐 Approval needed\n\n{approval.summary}\n\nRequested by: "
            f"{approval.payload.get('requested_by', '?')}",
            reply_markup={
                "inline_keyboard": [
                    [
                        {"text": "✅ Approve", "callback_data": f"{APPROVE}:{approval.id}"},
                        {"text": "❌ Reject", "callback_data": f"{REJECT}:{approval.id}"},
                    ]
                ]
            },
        )
