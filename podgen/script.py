"""Podcast script parsing and chunking.

Script format (plain text, forgiving):

    # Section title            <- not spoken; marks a section break
    HOST: Welcome back. [laughs] Today we look at Nebius.
    ALEX: And the number that matters is Token Factory revenue.

    [[music]]                  <- interlude marker (also [[music:interlude]])
    HOST: Next segment...

Rules:
- ``SPEAKER: text`` starts a turn; following non-empty lines continue it.
- A line with no speaker in a single-voice show belongs to that voice.
- ``# headings`` and ``---`` are section breaks (interlude if configured).
- Existing [expression tags] are preserved verbatim.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

SPEAKER_RE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9 _\-']{0,40}?)\s*:\s+(.*)$")
MUSIC_RE = re.compile(r"^\s*\[\[\s*music(?::\s*(intro|interlude|outro))?\s*\]\]\s*$", re.I)
TAG_RE = re.compile(r"\[[^\[\]]{1,60}\]")


@dataclass
class Turn:
    speaker: str
    text: str


@dataclass
class Section:
    title: str = ""
    turns: list[Turn] = field(default_factory=list)


@dataclass
class Part:
    """One ordered piece of the episode timeline."""

    kind: str  # "section" | "music"
    section: Section | None = None
    music_kind: str = "interlude"


def parse_script(text: str, default_speaker: str = "HOST") -> list[Part]:
    parts: list[Part] = []
    section = Section()
    current: Turn | None = None

    def flush_turn():
        nonlocal current
        if current and current.text.strip():
            section.turns.append(current)
        current = None

    def flush_section():
        nonlocal section
        flush_turn()
        if section.turns:
            parts.append(Part(kind="section", section=section))
        section = Section()

    for raw in text.replace("\r\n", "\n").split("\n"):
        line = raw.rstrip()
        if MUSIC_RE.match(line):
            flush_section()
            parts.append(Part(kind="music", music_kind=(MUSIC_RE.match(line).group(1) or "interlude").lower()))
            continue
        if line.strip().startswith("#") or line.strip() == "---":
            title = line.lstrip("# ").strip()
            flush_section()
            section.title = title
            continue
        if not line.strip():
            flush_turn()
            continue
        m = SPEAKER_RE.match(line)
        # Heuristic: a "speaker:" prefix only counts if it is short and the
        # line is not obviously a sentence ("Note: ..." inside a paragraph
        # still counts -- podcast scripts want that behaviour).
        if m and len(m.group(1)) <= 40:
            flush_turn()
            current = Turn(speaker=m.group(1).strip().upper(), text=m.group(2).strip())
        elif current is not None:
            current.text += " " + line.strip()
        else:
            current = Turn(speaker=default_speaker.upper(), text=line.strip())
    flush_section()
    return parts


_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+(?=[A-Z0-9\"“\[])")


def split_long_text(text: str, max_chars: int) -> list[str]:
    """Split one turn's text at sentence, then clause, then hard boundaries."""
    if len(text) <= max_chars:
        return [text]
    out: list[str] = []
    buf = ""
    sentences = _SENTENCE_END.split(text)
    pieces: list[str] = []
    for s in sentences:
        if len(s) <= max_chars:
            pieces.append(s)
        else:  # split an over-long sentence at commas / semicolons
            sub, cur = [], ""
            for clause in re.split(r"(?<=[,;:])\s+", s):
                if len(clause) > max_chars:  # last resort: hard split on words
                    for word in clause.split(" "):
                        if len(cur) + len(word) + 1 > max_chars:
                            sub.append(cur.strip())
                            cur = word
                        else:
                            cur = (cur + " " + word).strip()
                    if cur:
                        sub.append(cur.strip())
                        cur = ""
                elif len(cur) + len(clause) + 1 > max_chars:
                    sub.append(cur.strip())
                    cur = clause
                else:
                    cur = (cur + " " + clause).strip()
            if cur:
                sub.append(cur.strip())
            pieces.extend(sub)
    for p in pieces:
        if len(buf) + len(p) + 1 > max_chars and buf:
            out.append(buf.strip())
            buf = p
        else:
            buf = (buf + " " + p).strip()
    if buf:
        out.append(buf.strip())
    return [o for o in out if o]


@dataclass
class Chunk:
    """One ElevenLabs request: a list of (speaker, text) inputs."""

    inputs: list[Turn]
    index: int = 0

    @property
    def char_count(self) -> int:
        return sum(len(t.text) for t in self.inputs)

    @property
    def plain_text(self) -> str:
        return " ".join(t.text for t in self.inputs)


def chunk_section(section: Section, max_chars: int) -> list[Chunk]:
    """Group turns into requests of at most ``max_chars`` total characters.

    Splitting happens at speaker-turn boundaries first; a single turn that
    is itself too long is split at sentence boundaries (the speaker simply
    continues -- ElevenLabs stitching keeps the prosody continuous).
    """
    chunks: list[Chunk] = []
    cur: list[Turn] = []
    cur_len = 0

    def flush():
        nonlocal cur, cur_len
        if cur:
            chunks.append(Chunk(inputs=cur))
            cur, cur_len = [], 0

    for turn in section.turns:
        pieces = split_long_text(turn.text.strip(), max_chars)
        for piece in pieces:
            t = Turn(speaker=turn.speaker, text=piece)
            if cur and cur_len + len(piece) > max_chars:
                flush()
            cur.append(t)
            cur_len += len(piece)
    flush()
    for i, c in enumerate(chunks):
        c.index = i
    return chunks


def strip_tags(text: str) -> str:
    return re.sub(r"\s+", " ", TAG_RE.sub("", text)).strip()
