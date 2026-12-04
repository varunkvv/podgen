"""Audio assembly with ffmpeg.

Timeline: [intro music] gap [speech chunks / interlude music ...] [outro].
Every part is first normalised to a common format (44.1 kHz stereo MP3),
music parts get fades and a configured volume, speech parts are joined
with a short gap, and the finished episode is loudness-normalised
(single-pass loudnorm, default -17 LUFS) so voices sit at a consistent
level across chunks and episodes.
"""
from __future__ import annotations

import subprocess
from pathlib import Path


def _run(cmd: list[str]) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {' '.join(cmd[:3])}... :: {r.stderr[-500:]}")


def _duration(path: Path) -> float:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def _norm_speech(src: Path, dst: Path) -> None:
    _run(["ffmpeg", "-y", "-i", str(src), "-ar", "44100", "-ac", "2",
          "-c:a", "libmp3lame", "-b:a", "128k", str(dst)])


def _norm_music(src: Path, dst: Path, volume: float, fade_in: float,
                fade_out: float, max_s: float | None) -> None:
    dur = _duration(src)
    if max_s:
        dur = min(dur, max_s)
    af = [f"volume={volume}"]
    if fade_in > 0:
        af.append(f"afade=t=in:st=0:d={fade_in}")
    if fade_out > 0 and dur > fade_out:
        af.append(f"afade=t=out:st={dur - fade_out:.2f}:d={fade_out}")
    cmd = ["ffmpeg", "-y", "-i", str(src)]
    if max_s:
        cmd += ["-t", str(max_s)]
    cmd += ["-af", ",".join(af), "-ar", "44100", "-ac", "2",
            "-c:a", "libmp3lame", "-b:a", "128k", str(dst)]
    _run(cmd)


def _silence(dst: Path, seconds: float) -> None:
    _run(["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
          "-t", str(seconds), "-c:a", "libmp3lame", "-b:a", "128k", str(dst)])


def assemble(
    speech_files: list[Path],
    out_path: Path,
    workdir: Path,
    *,
    intro: Path | None = None,
    interludes_at: set[int] | None = None,
    interlude: Path | None = None,
    outro: Path | None = None,
    music_volume: float = 0.9,
    intro_fade_out_s: float = 1.5,
    outro_fade_in_s: float = 1.0,
    interlude_max_s: float = 30.0,
    gap_after_intro_s: float = 0.4,
    gap_between_chunks_s: float = 0.15,
    loudnorm: bool = True,
    loudness_i: float = -17.0,
) -> Path:
    """``interludes_at`` holds speech indexes *before which* an interlude goes."""
    workdir.mkdir(parents=True, exist_ok=True)
    parts: list[Path] = []
    n = 0

    def add(p: Path) -> None:
        parts.append(p)

    if intro and intro.exists():
        dst = workdir / f"part{n:03d}.mp3"; n += 1
        _norm_music(intro, dst, music_volume, 0.0, intro_fade_out_s, None)
        add(dst)
        if gap_after_intro_s > 0:
            dst = workdir / f"part{n:03d}.mp3"; n += 1
            _silence(dst, gap_after_intro_s)
            add(dst)

    interludes_at = interludes_at or set()
    for i, sf in enumerate(speech_files):
        if i in interludes_at and interlude and interlude.exists():
            dst = workdir / f"part{n:03d}.mp3"; n += 1
            _norm_music(interlude, dst, music_volume, 0.8, 1.2, interlude_max_s)
            add(dst)
        dst = workdir / f"part{n:03d}.mp3"; n += 1
        _norm_speech(sf, dst)
        add(dst)
        if gap_between_chunks_s > 0 and i < len(speech_files) - 1:
            dst = workdir / f"part{n:03d}.mp3"; n += 1
            _silence(dst, gap_between_chunks_s)
            add(dst)

    if outro and outro.exists():
        dst = workdir / f"part{n:03d}.mp3"; n += 1
        _norm_music(outro, dst, music_volume, outro_fade_in_s, 2.0, None)
        add(dst)

    concat_list = workdir / "concat.txt"
    concat_list.write_text("".join(f"file '{p.resolve()}'\n" for p in parts))
    joined = workdir / "joined.mp3"
    _run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list),
          "-c", "copy", str(joined)])
    if loudnorm:
        _run(["ffmpeg", "-y", "-i", str(joined),
              "-af", f"dynaudnorm,loudnorm=I={loudness_i}:TP=-1.5:LRA=11",
              "-ar", "44100", "-ac", "2", "-c:a", "libmp3lame", "-b:a", "128k",
              str(out_path)])
    else:
        joined.replace(out_path)
    return out_path
