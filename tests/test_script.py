from podgen.script import chunk_section, parse_script, split_long_text

SCRIPT = """# Cold open
HOST: Welcome back. Today we look at Nebius.
ALEX: And the number that matters is Token Factory revenue.

[[music]]
HOST: Next segment starts here.
"""


def test_parse_sections_and_music():
    parts = parse_script(SCRIPT)
    kinds = [p.kind for p in parts]
    assert kinds == ["section", "music", "section"]
    assert parts[0].section.title == "Cold open"
    assert [t.speaker for t in parts[0].section.turns] == ["HOST", "ALEX"]


def test_chunk_cap_and_turn_boundaries():
    long_turn = " ".join(f"Sentence number {i} is here to stay." for i in range(120))
    parts = parse_script(f"HOST: {long_turn}\nALEX: Short reply.")
    chunks = chunk_section(parts[0].section, 1800)
    assert chunks, "expected chunks"
    assert all(c.char_count <= 1800 for c in chunks)
    assert chunks[-1].inputs[-1].text == "Short reply."


def test_split_long_text_never_exceeds():
    text = "word " * 2000
    pieces = split_long_text(text.strip(), 1800)
    assert all(len(p) <= 1800 for p in pieces)
    assert " ".join(pieces).split() == text.split()


def test_existing_tags_preserved():
    parts = parse_script("HOST: [laughs] That is the whole story.")
    assert parts[0].section.turns[0].text.startswith("[laughs]")
