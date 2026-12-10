"""Voice-note transcription via any OpenAI-compatible /v1/audio/transcriptions endpoint.

Point COS_STT_URL at a self-hosted faster-whisper server in the cluster so audio never
leaves AFRISINC infrastructure. Kinyarwanda accuracy is limited in today's open models;
English and French work well.
"""

from __future__ import annotations

import httpx


class Transcriber:
    def __init__(self, base_url: str, model: str) -> None:
        self._url = base_url.rstrip("/") + "/v1/audio/transcriptions"
        self._model = model

    async def transcribe(self, audio: bytes, filename: str = "voice.ogg") -> str:
        async with httpx.AsyncClient(timeout=120) as client:
            resp = await client.post(
                self._url,
                files={"file": (filename, audio, "audio/ogg")},
                data={"model": self._model},
            )
        resp.raise_for_status()
        return str(resp.json().get("text", "")).strip()
