"""podgen HTTP service: configuration screen + JSON API.

Run:  uvicorn podgen.main:app --host 0.0.0.0 --port 7860

The ElevenLabs key is never stored on disk. It comes from the
``ELEVENLABS_API_KEY`` environment variable (set it as a Space / Render
secret), or per request via the ``X-ElevenLabs-Key`` header.
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

from fastapi import FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel

from . import pipeline, store
from .elevenlabs import ElevenLabs, ElevenLabsError
from .models import Show
from .script import parse_script
from .tagging import auto_tag

app = FastAPI(title="podgen", version="0.1.0")
UI = Path(__file__).with_name("ui.html")


def _key(header_key: str | None) -> str:
    key = header_key or os.environ.get("ELEVENLABS_API_KEY", "")
    if not key:
        raise HTTPException(400, "No ElevenLabs API key: set ELEVENLABS_API_KEY "
                                 "on the server or send X-ElevenLabs-Key")
    return key


# ---------------------------------------------------------------- UI
@app.get("/", response_class=HTMLResponse)
def index():
    return UI.read_text()


@app.get("/health")
def health():
    return {"ok": True, "elevenlabs_key_configured": bool(os.environ.get("ELEVENLABS_API_KEY"))}


# ---------------------------------------------------------------- shows
@app.get("/api/shows")
def shows():
    return [s.model_dump() for s in store.list_shows()]


@app.get("/api/shows/{slug}")
def show_get(slug: str):
    s = store.get_show(slug)
    if not s:
        raise HTTPException(404, "show not found")
    return s.model_dump()


@app.post("/api/shows")
def show_save(show: Show):
    return store.save_show(show).model_dump()


@app.delete("/api/shows/{slug}")
def show_delete(slug: str):
    if not store.delete_show(slug):
        raise HTTPException(404, "show not found")
    return {"deleted": slug}


@app.post("/api/shows/{slug}/music/{kind}")
async def music_upload(slug: str, kind: str, file: UploadFile = File(...)):
    if kind not in ("intro", "interlude", "outro"):
        raise HTTPException(400, "kind must be intro|interlude|outro")
    show = store.get_show(slug)
    if not show:
        raise HTTPException(404, "show not found")
    ext = Path(file.filename or "music.mp3").suffix.lower() or ".mp3"
    if ext not in (".mp3", ".wav", ".m4a", ".ogg"):
        raise HTTPException(400, "music must be mp3/wav/m4a/ogg")
    fname = f"{kind}{ext}"
    dest = store.show_dir(slug) / fname
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(await file.read())
    setattr(show.music, f"{kind}_file", fname)
    store.save_show(show)
    return {"show": slug, "kind": kind, "file": fname}


# ---------------------------------------------------------------- elevenlabs
@app.get("/api/elevenlabs/voices")
def el_voices(x_elevenlabs_key: str | None = Header(default=None)):
    try:
        return ElevenLabs(_key(x_elevenlabs_key)).voices()
    except ElevenLabsError as e:
        raise HTTPException(e.status, e.body[:300])


@app.get("/api/elevenlabs/models")
def el_models(x_elevenlabs_key: str | None = Header(default=None)):
    try:
        return ElevenLabs(_key(x_elevenlabs_key)).models()
    except ElevenLabsError as e:
        raise HTTPException(e.status, e.body[:300])


@app.get("/api/elevenlabs/subscription")
def el_subscription(x_elevenlabs_key: str | None = Header(default=None)):
    try:
        return ElevenLabs(_key(x_elevenlabs_key)).subscription()
    except ElevenLabsError as e:
        raise HTTPException(e.status, e.body[:300])


# ---------------------------------------------------------------- tagging preview
class TagPreviewIn(BaseModel):
    show: Show
    script: str


@app.post("/api/tag-preview")
def tag_preview(body: TagPreviewIn):
    parts = parse_script(body.script, default_speaker=(body.show.voices[0].speaker if body.show.voices else "HOST"))
    for part in parts:
        if part.kind == "section":
            part.section.turns = auto_tag(part.section.turns, body.show)
    return {"tagged_script": pipeline.render_tagged_script(parts, body.show)}


# ---------------------------------------------------------------- generation
class GenerateIn(BaseModel):
    show_slug: str
    script: str
    title: str = ""
    apply_tags: bool = True


@app.post("/api/generate")
def generate(body: GenerateIn, x_elevenlabs_key: str | None = Header(default=None)):
    show = store.get_show(body.show_slug)
    if not show:
        raise HTTPException(404, "show not found")
    if not show.voices:
        raise HTTPException(400, "show has no voices configured")
    key = _key(x_elevenlabs_key)
    job_id = store.new_job_id()
    meta = {"job_id": job_id, "show": show.slug, "title": body.title,
            "status": "queued", "stage": "", "created_at": time.time()}
    store.write_job(job_id, meta)

    def run():
        meta.update(status="running")
        store.write_job(job_id, meta)

        def progress(stage, detail=""):
            meta.update(stage=stage, detail=detail)
            store.write_job(job_id, meta)

        try:
            result = pipeline.generate(show, body.script, key, job_id,
                                       apply_tags=body.apply_tags, progress=progress)
            meta.update(status="done", result=result, finished_at=time.time())
        except Exception as e:  # surfaced on the job, not swallowed
            meta.update(status="error", error=str(e), finished_at=time.time())
        store.write_job(job_id, meta)

    threading.Thread(target=run, daemon=True).start()
    return {"job_id": job_id, "status": "queued"}


@app.get("/api/jobs")
def jobs():
    return store.list_jobs()


@app.get("/api/jobs/{job_id}")
def job_get(job_id: str):
    j = store.read_job(job_id)
    if not j:
        raise HTTPException(404, "job not found")
    return j


@app.get("/api/jobs/{job_id}/audio")
def job_audio(job_id: str):
    f = store.job_dir(job_id) / "episode.mp3"
    if not f.exists():
        raise HTTPException(404, "audio not ready")
    return FileResponse(f, media_type="audio/mpeg", filename=f"podgen-{job_id}.mp3")


@app.get("/api/jobs/{job_id}/script")
def job_script(job_id: str, tagged: bool = True):
    f = store.job_dir(job_id) / ("script_tagged.txt" if tagged else "script.txt")
    if not f.exists():
        raise HTTPException(404, "script not found")
    return FileResponse(f, media_type="text/plain")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "7860")))
