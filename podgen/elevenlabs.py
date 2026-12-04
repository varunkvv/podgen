"""ElevenLabs API client -- the parts that matter for long podcasts.

Features used, deliberately:

- **Text-to-Dialogue** (``POST /v1/text-to-dialogue``) for multi-speaker
  scripts and **Text-to-Speech** (``POST /v1/text-to-speech/{voice_id}``)
  for single-speaker scripts.
- **Request stitching**: every chunk is generated with
  ``previous_request_ids`` (up to 3, from the ``request-id`` response
  headers of the chunks before it) so prosody continues across the
  1,800-character windows instead of restarting cold each time.
- **previous_text / future_text** (dialogue) and **previous_text /
  next_text** (TTS) as the text-form continuity hint, used for the first
  chunk and whenever a request id is unavailable. Dialogue caps these at
  100 chars; TTS gets a longer window.
- **seed** for best-effort reproducibility, per-voice **voice_settings**
  (stability / similarity / style / speaker boost / speed), language code,
  pronunciation dictionary locators, and a chosen ``output_format``.
- Retries with backoff on 429 / 5xx only; a 4xx is reported, not retried.
"""
from __future__ import annotations

import time

import httpx

from .models import Show, Voice
from .script import Chunk

BASE = "https://api.elevenlabs.io/v1"


class ElevenLabsError(RuntimeError):
    def __init__(self, status: int, body: str):
        super().__init__(f"ElevenLabs HTTP {status}: {body[:400]}")
        self.status = status
        self.body = body


class ElevenLabs:
    def __init__(self, api_key: str, timeout: float = 300.0, client: httpx.Client | None = None):
        if not api_key:
            raise ValueError("ElevenLabs API key is required (ELEVENLABS_API_KEY)")
        self._client = client or httpx.Client(timeout=timeout)
        self._headers = {"xi-api-key": api_key, "Content-Type": "application/json"}

    # -- catalogue ------------------------------------------------------
    def voices(self) -> dict:
        return self._get("/voices")

    def models(self) -> dict:
        return self._get("/models")

    def subscription(self) -> dict:
        return self._get("/user/subscription")

    def _get(self, path: str) -> dict:
        r = self._client.get(f"{BASE}{path}", headers=self._headers)
        if r.status_code >= 400:
            raise ElevenLabsError(r.status_code, r.text)
        return r.json()

    # -- generation -----------------------------------------------------
    def _post_audio(self, path: str, payload: dict, params: dict) -> tuple[bytes, str | None]:
        last: ElevenLabsError | None = None
        for attempt in range(3):
            r = self._client.post(f"{BASE}{path}", headers=self._headers,
                                  json=payload, params=params)
            if r.status_code < 400:
                return r.content, r.headers.get("request-id")
            last = ElevenLabsError(r.status_code, r.text)
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(2 ** attempt * 2)
                continue
            raise last
        assert last is not None
        raise last

    def dialogue_chunk(
        self, chunk: Chunk, show: Show,
        previous_request_ids: list[str], previous_text: str, future_text: str,
    ) -> tuple[bytes, str | None]:
        """One Text-to-Dialogue request (<= show.chunk_chars characters)."""
        inputs = []
        for t in chunk.inputs:
            v: Voice = show.voice_for(t.speaker)
            inputs.append({
                "text": t.text,
                "voice_id": v.voice_id,
                "voice_settings": {
                    "stability": v.stability,
                    "similarity_boost": v.similarity_boost,
                    "style": v.style,
                    "use_speaker_boost": v.use_speaker_boost,
                    "speed": v.speed,
                },
            })
        payload: dict = {"inputs": inputs, "model_id": show.model_id}
        if show.language_code:
            payload["language_code"] = show.language_code
        if show.seed is not None:
            payload["seed"] = show.seed
        if previous_request_ids:
            payload["previous_request_ids"] = previous_request_ids[-3:]
        if previous_text:
            payload["previous_text"] = previous_text[-100:]
        if future_text:
            payload["future_text"] = future_text[:100]
        if show.pronunciation_dictionaries:
            payload["pronunciation_dictionary_locators"] = show.pronunciation_dictionaries
        return self._post_audio("/text-to-dialogue", payload,
                                {"output_format": show.output_format})

    def tts_chunk(
        self, text: str, voice: Voice, show: Show,
        previous_request_ids: list[str], previous_text: str, next_text: str,
    ) -> tuple[bytes, str | None]:
        """One Text-to-Speech request for a single-speaker show."""
        payload: dict = {
            "text": text,
            "model_id": show.model_id,
            "voice_settings": {
                "stability": voice.stability,
                "similarity_boost": voice.similarity_boost,
                "style": voice.style,
                "use_speaker_boost": voice.use_speaker_boost,
                "speed": voice.speed,
            },
        }
        if show.language_code:
            payload["language_code"] = show.language_code
        if show.seed is not None:
            payload["seed"] = show.seed
        if previous_request_ids:
            payload["previous_request_ids"] = previous_request_ids[-3:]
        if previous_text:
            payload["previous_text"] = previous_text[-1000:]
        if next_text:
            payload["next_text"] = next_text[:1000]
        if show.pronunciation_dictionaries:
            payload["pronunciation_dictionary_locators"] = show.pronunciation_dictionaries
        return self._post_audio(f"/text-to-speech/{voice.voice_id}", payload,
                                {"output_format": show.output_format})
