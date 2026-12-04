---
title: podgen
emoji: 🎙️
colorFrom: indigo
colorTo: purple
sdk: docker
app_port: 7860
---

# podgen

**Podcast text in → podcast audio out**, using the real ElevenLabs API.

**▶ Live: https://varunkvv.github.io/podgen/** — the browser edition
(`pages/index.html`, served from the `gh-pages` branch). It runs entirely
in your browser: paste your ElevenLabs key, configure a show, generate.
ElevenLabs' API allows cross-origin calls, your key is sent only to
`api.elevenlabs.io`, shows live in localStorage and music in IndexedDB.
The FastAPI server edition below is the same pipeline for API-driven /
self-hosted use.

A *show* is fixed once — voices, model, tone, and its intro / interlude /
outro music — in the configuration screen (or the JSON API). Every episode
is then just a script rendered through that show.

![flow](docs/flow.svg)

## What it does with ElevenLabs (beyond one TTS call)

- **Text-to-Dialogue** for multi-speaker scripts, **Text-to-Speech** for
  single-speaker shows (`eleven_v3` by default: audio tags + dialogue).
- **Chunking at 1,800 characters per request by default** — deliberately
  below ElevenLabs' 2,000-char dialogue ceiling, because the vendor max
  is where quality falls off. Splits land on speaker turns first, then
  sentence boundaries.
- **Request stitching**: each chunk is generated with the
  `previous_request_ids` of the chunks before it (up to 3, from the
  `request-id` response headers), plus `previous_text` / `future_text`
  (dialogue) or `previous_text` / `next_text` (TTS) text hints — so
  prosody continues across windows instead of restarting cold.
- Per-voice **voice settings** (stability, similarity, style, speaker
  boost, speed), **seed**, language code, pronunciation dictionaries,
  output format. Retries only on 429 / 5xx.

## Expression tags

Scripts may carry tags inline (`[laughs]`, `[whispers]`, `[curious]`…),
and podgen can add them automatically, driven by the show's theme/tone:

- **rules** — offline, deterministic cue/punctuation tagger (default).
- **llm** — a fast System-1 style model (a Jev-style decision model,
  Claude Haiku, Gemini Flash…) behind any OpenAI-compatible endpoint.
  Tagging is classification, not authorship, so a small model is the
  right tool. The LLM may only *insert* tags — output is validated by
  stripping tags and comparing words; any rewrite falls back to rules.
- **rules+llm**, or **off**.

Density is capped (default ≤ 2 tags / 100 words) — over-tagged audio
sounds theatrical, not expressive. Preview tags before generating.

## Music

Fixed per show, uploaded once in the config screen: **intro** (faded
out), **interlude** (at `[[music]]` markers and, if enabled, between
`# sections`), **outro** (faded in). The assembled episode is
loudness-normalised (default −17 LUFS, `dynaudnorm + loudnorm`).

## Script format

```
# Section title            <- not spoken; section break
HOST: Welcome back. [chuckles] Today we look at Nebius.
ALEX: And the number that matters is Token Factory revenue.

[[music]]                  <- interlude
HOST: Next segment...
```

## API

| Endpoint | What |
|---|---|
| `GET /` | Configuration screen + generator UI |
| `GET/POST /api/shows`, `GET/DELETE /api/shows/{slug}` | Show CRUD |
| `POST /api/shows/{slug}/music/{intro\|interlude\|outro}` | Upload fixed show music |
| `POST /api/tag-preview` | `{show, script}` → tagged script |
| `POST /api/generate` | `{show_slug, script, title?, apply_tags?}` → `{job_id}` |
| `GET /api/jobs/{id}` | Job status |
| `GET /api/jobs/{id}/audio` | The episode MP3 |
| `GET /api/jobs/{id}/script` | The tagged script used |
| `GET /api/elevenlabs/voices\|models\|subscription` | Your ElevenLabs account |
| `GET /health` | Liveness + whether a server key is configured |

The ElevenLabs key is **never stored**: it comes from the
`ELEVENLABS_API_KEY` environment variable / deployment secret, or per
request via the `X-ElevenLabs-Key` header.

## Run locally

```bash
pip install -r requirements.txt
export ELEVENLABS_API_KEY=sk_...
uvicorn podgen.main:app --port 7860   # open http://localhost:7860
# or: python -m podgen.cli generate --show my-show --script examples/script.txt --out ep.mp3
```

## Deploy (free)

See [DEPLOY.md](DEPLOY.md) — Hugging Face Spaces (recommended, free) or
Render's free tier, both from this repo with two clicks and one secret.

## Tests

```bash
pip install pytest && python -m pytest
```

The pipeline test runs end-to-end against a fake ElevenLabs client and
asserts the stitching contract (chunk caps, request-id chaining, text
hints) plus real ffmpeg assembly with show music.
