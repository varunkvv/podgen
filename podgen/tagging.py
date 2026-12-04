"""Automatic expression tags for ElevenLabs v3-style models.

Two layers:

1. **Rule tagger** (offline, deterministic). Reads punctuation and cue
   words, plus the show's tone, and inserts a *sparse* set of audio tags
   such as ``[laughs]``, ``[curious]``, ``[sighs]``, ``[whispers]``.
   Existing tags in the script are always respected and never duplicated.

2. **LLM tagger** (optional). Tagging is a System-1 task -- fast, cheap,
   low-judgment classification -- so this is built for small decision /
   classifier models (a Jev-style model, Claude Haiku, Gemini Flash)
   behind any OpenAI-compatible endpoint. The LLM may only *insert* tags:
   its output is validated by stripping tags and comparing with the
   original text; any rewrite falls back to the rule tagger's output.

Density is capped (default: at most 2 tags per 100 words). Over-tagged
audio sounds theatrical, not expressive.
"""
from __future__ import annotations

import os
import re

import httpx

from .models import Show
from .script import TAG_RE, Turn, strip_tags

# Tags ElevenLabs v3 understands reliably.
ALLOWED_TAGS = {
    "laughs", "chuckles", "giggles", "sighs", "gasps", "whispers",
    "excited", "curious", "surprised", "sarcastic", "mischievously",
    "pauses", "hesitates", "emphasis", "sad", "angry", "nervous",
    "calmly", "warmly", "seriously", "thoughtfully",
}

_LAUGH = re.compile(r"\b(ha(ha)+|funny|hilarious|absurd|ridiculous)\b", re.I)
_WOW = re.compile(r"\b(wow|incredible|unbelievable|remarkable|extraordinary)\b", re.I)
_SIGH = re.compile(r"\b(unfortunately|sadly|alas|the hard part|the problem is)\b", re.I)
_SECRET = re.compile(r"\b(between us|confidentially|off the record|quietly)\b", re.I)
_SERIOUS = re.compile(r"\b(importantly|let me be clear|the truth is|seriously)\b", re.I)

TONE_BASE = [
    (re.compile(r"dry|deadpan|sardonic", re.I), "mischievously"),
    (re.compile(r"energetic|upbeat|excited", re.I), "excited"),
    (re.compile(r"serious|grave|solemn", re.I), "seriously"),
    (re.compile(r"warm|gentle|calm", re.I), "warmly"),
    (re.compile(r"thoughtful|reflective", re.I), "thoughtfully"),
]


def _tag_for_sentence(sentence: str, tone: str, is_first: bool) -> str | None:
    s = sentence.strip()
    if TAG_RE.search(s[:40]):  # author already tagged the opening
        return None
    if _LAUGH.search(s):
        return "chuckles"
    if _SECRET.search(s):
        return "whispers"
    if _SIGH.search(s):
        return "sighs"
    if s.endswith("?"):
        return "curious"
    if _WOW.search(s) or (s.endswith("!") and len(s) > 12):
        return "excited"
    if _SERIOUS.search(s):
        return "seriously"
    if is_first:
        for pat, tag in TONE_BASE:
            if pat.search(tone):
                return tag
    if s.endswith("...") or s.endswith("…"):
        return "pauses"
    return None


def rule_tag_turn(text: str, tone: str, max_tags: int) -> str:
    if max_tags <= 0:
        return text
    sentences = re.split(r"(?<=[.!?…])\s+", text)
    out, used = [], 0
    for i, sent in enumerate(sentences):
        if used < max_tags:
            tag = _tag_for_sentence(sent, tone, is_first=(i == 0))
            if tag and tag in ALLOWED_TAGS:
                out.append(f"[{tag}] {sent}")
                used += 1
                continue
        out.append(sent)
    return " ".join(out)


def rule_tag(turns: list[Turn], show: Show) -> list[Turn]:
    tagged = []
    for t in turns:
        words = len(strip_tags(t.text).split())
        if show.tagger.max_tags_per_100_words <= 0:
            n = 0
        elif words < 10:
            n = 0
        else:
            # density cap, with a floor of 1 so short turns with a clear
            # cue (a question, a laugh) still get their one tag
            n = max(1, int(words * show.tagger.max_tags_per_100_words / 100))
        tagged.append(Turn(speaker=t.speaker, text=rule_tag_turn(t.text, show.tone, n)))
    return tagged


_SYSTEM = """You add ElevenLabs audio expression tags to podcast dialogue.
Rules:
- Insert ONLY tags from this list, in square brackets, at the start of the
  sentence they colour: [laughs] [chuckles] [sighs] [gasps] [whispers]
  [excited] [curious] [surprised] [sarcastic] [mischievously] [pauses]
  [hesitates] [warmly] [seriously] [thoughtfully] [calmly]
- Never change, add, remove or reorder any word. Never remove existing tags.
- Be sparse: at most {max_tags} tags in the whole reply.
- Show tone/theme: {tone} / {theme}
Return only the tagged text, nothing else."""


def llm_tag(turns: list[Turn], show: Show) -> list[Turn]:
    """Tag via an OpenAI-compatible endpoint; fall back to rules on any doubt."""
    key = os.environ.get(show.tagger.llm_api_key_env, "")
    if not key:
        return rule_tag(turns, show)
    joined = "\n".join(f"{t.speaker}: {t.text}" for t in turns)
    words = len(strip_tags(joined).split())
    max_tags = max(1, int(words * show.tagger.max_tags_per_100_words / 100))
    try:
        r = httpx.post(
            f"{show.tagger.llm_base_url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": show.tagger.llm_model,
                "messages": [
                    {"role": "system", "content": _SYSTEM.format(
                        max_tags=max_tags, tone=show.tone, theme=show.theme)},
                    {"role": "user", "content": joined},
                ],
                "temperature": 0.2,
            },
            timeout=60,
        )
        r.raise_for_status()
        content = r.json()["choices"][0]["message"]["content"].strip()
    except Exception:
        return rule_tag(turns, show)
    # Validation: tags may be inserted, words may not change.
    if strip_tags(content) != strip_tags(joined):
        return rule_tag(turns, show)
    bad = {t.strip("[]").lower() for t in TAG_RE.findall(content)} - ALLOWED_TAGS
    if bad:
        return rule_tag(turns, show)
    out: list[Turn] = []
    for line in content.split("\n"):
        if ": " in line:
            spk, txt = line.split(": ", 1)
            out.append(Turn(speaker=spk.strip().upper(), text=txt.strip()))
    return out if len(out) == len(turns) else rule_tag(turns, show)


def auto_tag(turns: list[Turn], show: Show) -> list[Turn]:
    mode = show.tagger.mode
    if mode == "off":
        return turns
    if mode == "rules":
        return rule_tag(turns, show)
    if mode == "llm":
        return llm_tag(turns, show)
    # rules+llm: rules first (cheap, deterministic), LLM refines if configured
    return llm_tag(rule_tag(turns, show), show)
