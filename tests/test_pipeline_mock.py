"""End-to-end pipeline test with a fake ElevenLabs client.

The fake returns a real (tiny, ffmpeg-generated) MP3 per request and
records the stitching arguments, so we can assert that chunk 2 was
conditioned on chunk 1's request id and neighbouring text.
"""
import subprocess
from pathlib import Path

import pytest

from podgen import pipeline, store
from podgen.models import Show, Voice


@pytest.fixture()
def tone_mp3(tmp_path):
    p = tmp_path / "tone.mp3"
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i",
                    "sine=frequency=440:duration=0.4", "-c:a", "libmp3lame",
                    str(p)], capture_output=True, check=True)
    return p.read_bytes()


class FakeElevenLabs:
    def __init__(self, audio: bytes):
        self.audio = audio
        self.calls = []

    def dialogue_chunk(self, chunk, show, previous_request_ids, previous_text, future_text):
        self.calls.append(dict(kind="dialogue", ids=list(previous_request_ids),
                               prev=previous_text, future=future_text,
                               chars=chunk.char_count))
        return self.audio, f"req-{len(self.calls)}"

    def tts_chunk(self, text, voice, show, previous_request_ids, previous_text, next_text):
        self.calls.append(dict(kind="tts", ids=list(previous_request_ids),
                               prev=previous_text, next=next_text, chars=len(text)))
        return self.audio, f"req-{len(self.calls)}"


def test_pipeline_stitches_and_assembles(tmp_path, monkeypatch, tone_mp3):
    monkeypatch.setenv("PODGEN_DATA_DIR", str(tmp_path / "data"))
    show = Show(slug="demo", name="Demo", chunk_chars=300,
                voices=[Voice(speaker="HOST", voice_id="v1"),
                        Voice(speaker="ALEX", voice_id="v2")])
    show.tagger.mode = "rules"
    store.save_show(show)
    # fixed show music: reuse the tone as intro/outro/interlude
    for kind in ("intro", "interlude", "outro"):
        (store.show_dir("demo") / f"{kind}.mp3").write_bytes(tone_mp3)
        setattr(show.music, f"{kind}_file", f"{kind}.mp3")
    store.save_show(show)

    script = ("HOST: " + "A long opening thought about compounding. " * 12 + "\n"
              "ALEX: " + "A reply that also runs on for a while. " * 12 + "\n\n"
              "# Second section\n"
              "HOST: A closing thought for the episode.")
    fake = FakeElevenLabs(tone_mp3)
    result = pipeline.generate(show, script, "fake-key", "jobtest", client=fake)

    assert result["chunks"] >= 2
    assert all(c["chars"] <= 300 for c in fake.calls)
    # stitching: chunk 2+ must carry earlier request ids, capped at 3
    assert fake.calls[0]["ids"] == []
    assert fake.calls[1]["ids"] == ["req-1"]
    assert all(len(c["ids"]) <= 3 for c in fake.calls)
    # text-form continuity hints were passed too
    assert fake.calls[1]["prev"]
    out = Path(result["audio_file"])
    assert out.exists() and out.stat().st_size > 1000
    tagged = Path(result["tagged_script_file"]).read_text()
    assert "HOST:" in tagged
