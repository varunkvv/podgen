"""Show configuration models for podgen.

A *show* is the fixed identity of a podcast: its voices, model, tone and
its intro / interlude / outro music. Episodes are just scripts rendered
through a show.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

# Varun's standing rule (2026-11-28): stay below ElevenLabs' 2,000-char
# Text-to-Dialogue ceiling -- the vendor max is where quality falls off.
DEFAULT_CHUNK_CHARS = 1800

TagMode = Literal["off", "rules", "llm", "rules+llm"]


class Voice(BaseModel):
    speaker: str = Field(..., description="Speaker label used in scripts, e.g. HOST")
    voice_id: str = Field(..., description="ElevenLabs voice_id")
    stability: float = Field(0.5, ge=0.0, le=1.0)
    similarity_boost: float = Field(0.75, ge=0.0, le=1.0)
    style: float = Field(0.0, ge=0.0, le=1.0)
    use_speaker_boost: bool = True
    speed: float = Field(1.0, ge=0.7, le=1.2)


class TaggerConfig(BaseModel):
    """Auto expression-tagging.

    Tagging is a System-1 job (fast, cheap, low-judgment classification),
    so the LLM path is deliberately pointed at small/fast models -- a Jev
    style decision model, Claude Haiku, Gemini Flash, etc. -- through any
    OpenAI-compatible endpoint. The rule tagger always runs offline.
    """

    mode: TagMode = "rules"
    llm_base_url: str = "https://openrouter.ai/api/v1"
    llm_model: str = "anthropic/claude-haiku-4.5"
    llm_api_key_env: str = "TAGGER_API_KEY"  # env var *name*, never the key
    max_tags_per_100_words: float = 2.0


class MusicConfig(BaseModel):
    intro_file: Optional[str] = None      # filename under the show's dir
    interlude_file: Optional[str] = None
    outro_file: Optional[str] = None
    music_volume: float = Field(0.9, ge=0.0, le=1.0)
    intro_fade_out_s: float = 1.5
    outro_fade_in_s: float = 1.0
    interlude_max_s: float = 30.0
    interlude_between_sections: bool = True
    gap_after_intro_s: float = 0.4
    gap_between_chunks_s: float = 0.15


class Show(BaseModel):
    slug: str
    name: str
    description: str = ""
    model_id: str = Field(
        "eleven_v3",
        description="eleven_v3 (audio tags + dialogue), eleven_multilingual_v2, "
        "eleven_flash_v2_5, eleven_turbo_v2_5 ...",
    )
    language_code: Optional[str] = None
    voices: list[Voice] = Field(default_factory=list)
    tone: str = Field(
        "warm, conversational, dry humour",
        description="Free-text theme/tone used by the auto-tagger",
    )
    theme: str = ""
    chunk_chars: int = Field(DEFAULT_CHUNK_CHARS, ge=200, le=5000)
    seed: Optional[int] = None
    output_format: str = "mp3_44100_128"
    loudnorm: bool = True
    loudness_i: float = -17.0  # LUFS; matches the Earnings with Muse spec
    tagger: TaggerConfig = Field(default_factory=TaggerConfig)
    music: MusicConfig = Field(default_factory=MusicConfig)
    pronunciation_dictionaries: list[dict] = Field(default_factory=list)

    @field_validator("slug")
    @classmethod
    def _slug_ok(cls, v: str) -> str:
        v = v.strip().lower().replace(" ", "-")
        if not v or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789-_" for c in v):
            raise ValueError("slug must be [a-z0-9-_]")
        return v

    def voice_for(self, speaker: str) -> Voice:
        for v in self.voices:
            if v.speaker.upper() == speaker.upper():
                return v
        if len(self.voices) == 1:
            return self.voices[0]
        raise KeyError(f"no voice configured for speaker {speaker!r} in show {self.slug!r}")
