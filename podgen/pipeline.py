"""End-to-end generation pipeline: script -> tagged script -> chunked
ElevenLabs requests (stitched) -> assembled episode with show music.
"""
from __future__ import annotations

from pathlib import Path

from . import audio, store, tagging
from .elevenlabs import ElevenLabs
from .models import Show
from .script import Chunk, Turn, chunk_section, parse_script


def render_tagged_script(parts, show: Show) -> str:
    """Human-readable tagged script, for preview / record."""
    lines: list[str] = []
    for part in parts:
        if part.kind == "music":
            lines.append(f"[[music:{part.music_kind}]]")
        else:
            if part.section.title:
                lines.append(f"# {part.section.title}")
            for t in part.section.turns:
                lines.append(f"{t.speaker}: {t.text}")
            lines.append("")
    return "\n".join(lines).strip() + "\n"


def generate(
    show: Show,
    script_text: str,
    api_key: str,
    job_id: str,
    *,
    apply_tags: bool = True,
    client: ElevenLabs | None = None,
    progress=None,
) -> dict:
    """Run a full generation. ``progress(stage, detail)`` is optional."""
    def say(stage, detail=""):
        if progress:
            progress(stage, detail)

    jd = store.job_dir(job_id)
    (jd / "script.txt").write_text(script_text)
    parts = parse_script(script_text, default_speaker=(show.voices[0].speaker if show.voices else "HOST"))

    # Tagging happens per section, before chunking, so tags count toward
    # the per-request character budget.
    if apply_tags and show.tagger.mode != "off":
        say("tagging")
        for part in parts:
            if part.kind == "section":
                part.section.turns = tagging.auto_tag(part.section.turns, show)
    (jd / "script_tagged.txt").write_text(render_tagged_script(parts, show))

    el = client or ElevenLabs(api_key)
    multi = len({v.speaker.upper() for v in show.voices}) > 1 or len(
        {t.speaker for p in parts if p.kind == "section" for t in p.section.turns}) > 1

    # Flatten to an ordered timeline of chunks and music markers.
    timeline: list[tuple[str, object]] = []  # ("chunk", Chunk) | ("music", kind)
    for part in parts:
        if part.kind == "music":
            timeline.append(("music", part.music_kind))
        else:
            for ch in chunk_section(part.section, show.chunk_chars):
                timeline.append(("chunk", ch))
            if show.music.interlude_between_sections:
                timeline.append(("music", "interlude"))
    if timeline and timeline[-1][0] == "music":
        timeline.pop()  # no trailing interlude before the outro

    chunks_only = [c for kind, c in timeline if kind == "chunk"]
    say("generating", f"{len(chunks_only)} ElevenLabs request(s), "
                       f"{sum(c.char_count for c in chunks_only)} characters")

    chunks_dir = jd / "chunks"
    chunks_dir.mkdir(exist_ok=True)
    speech_files: list[Path] = []
    interludes_at: set[int] = set()
    request_ids: list[str] = []
    flat_texts = [c.plain_text for c in chunks_only]

    speech_idx = -1
    for kind, item in timeline:
        if kind == "music":
            interludes_at.add(speech_idx + 1)
            continue
        speech_idx += 1
        chunk: Chunk = item  # type: ignore[assignment]
        prev_text = flat_texts[speech_idx - 1] if speech_idx > 0 else ""
        next_text = flat_texts[speech_idx + 1] if speech_idx + 1 < len(flat_texts) else ""
        if multi:
            data, rid = el.dialogue_chunk(chunk, show, request_ids[-3:], prev_text, next_text)
        else:
            voice = show.voice_for(chunk.inputs[0].speaker)
            data, rid = el.tts_chunk(chunk.plain_text, voice, show, request_ids[-3:], prev_text, next_text)
        if rid:
            request_ids.append(rid)
        f = chunks_dir / f"{speech_idx:03d}.mp3"
        f.write_bytes(data)
        speech_files.append(f)
        say("generating", f"chunk {speech_idx + 1}/{len(chunks_only)} done")

    say("assembling")
    out = jd / "episode.mp3"
    audio.assemble(
        speech_files, out, jd / "assemble",
        intro=store.music_path(show.slug, "intro"),
        interludes_at=interludes_at,
        interlude=store.music_path(show.slug, "interlude"),
        outro=store.music_path(show.slug, "outro"),
        music_volume=show.music.music_volume,
        intro_fade_out_s=show.music.intro_fade_out_s,
        outro_fade_in_s=show.music.outro_fade_in_s,
        interlude_max_s=show.music.interlude_max_s,
        gap_after_intro_s=show.music.gap_after_intro_s,
        gap_between_chunks_s=show.music.gap_between_chunks_s,
        loudnorm=show.loudnorm,
        loudness_i=show.loudness_i,
    )
    return {
        "job_id": job_id,
        "chunks": len(chunks_only),
        "characters": sum(c.char_count for c in chunks_only),
        "request_ids": request_ids,
        "audio_file": str(out),
        "tagged_script_file": str(jd / "script_tagged.txt"),
    }
