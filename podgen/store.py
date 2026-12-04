"""Filesystem store: shows, their music, and generation jobs.

Layout under ``PODGEN_DATA_DIR`` (default ``./data``; use ``/data`` on a
Hugging Face Space with persistent storage):

    shows.json
    shows/<slug>/intro.mp3|interlude.mp3|outro.mp3
    jobs/<job_id>/script.txt, script_tagged.txt, chunks/NNN.mp3,
                  episode.mp3, job.json
"""
from __future__ import annotations

import json
import os
import threading
import uuid
from pathlib import Path

from .models import Show

_lock = threading.Lock()


def data_dir() -> Path:
    d = Path(os.environ.get("PODGEN_DATA_DIR", "data"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def _shows_file() -> Path:
    return data_dir() / "shows.json"


def list_shows() -> list[Show]:
    f = _shows_file()
    if not f.exists():
        return []
    return [Show(**s) for s in json.loads(f.read_text())]


def get_show(slug: str) -> Show | None:
    return next((s for s in list_shows() if s.slug == slug), None)


def save_show(show: Show) -> Show:
    with _lock:
        shows = [s for s in list_shows() if s.slug != show.slug] + [show]
        _shows_file().write_text(json.dumps([s.model_dump() for s in shows], indent=2))
    show_dir(show.slug).mkdir(parents=True, exist_ok=True)
    return show


def delete_show(slug: str) -> bool:
    with _lock:
        shows = list_shows()
        kept = [s for s in shows if s.slug != slug]
        if len(kept) == len(shows):
            return False
        _shows_file().write_text(json.dumps([s.model_dump() for s in kept], indent=2))
    return True


def show_dir(slug: str) -> Path:
    return data_dir() / "shows" / slug


def music_path(slug: str, kind: str) -> Path | None:
    show = get_show(slug)
    if not show:
        return None
    fname = {"intro": show.music.intro_file, "interlude": show.music.interlude_file,
             "outro": show.music.outro_file}.get(kind)
    if not fname:
        return None
    p = show_dir(slug) / fname
    return p if p.exists() else None


def new_job_id() -> str:
    return uuid.uuid4().hex[:12]


def job_dir(job_id: str) -> Path:
    d = data_dir() / "jobs" / job_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def write_job(job_id: str, meta: dict) -> None:
    job_dir(job_id).joinpath("job.json").write_text(json.dumps(meta, indent=2))


def read_job(job_id: str) -> dict | None:
    f = data_dir() / "jobs" / job_id / "job.json"
    return json.loads(f.read_text()) if f.exists() else None


def list_jobs(limit: int = 50) -> list[dict]:
    base = data_dir() / "jobs"
    if not base.exists():
        return []
    jobs = []
    for d in sorted(base.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]:
        j = read_job(d.name)
        if j:
            jobs.append(j)
    return jobs
