from podgen.models import Show, Voice
from podgen.script import Turn, strip_tags
from podgen.tagging import rule_tag


def _show():
    return Show(slug="t", name="T", tone="warm, conversational, dry humour",
                voices=[Voice(speaker="HOST", voice_id="v1")])


def test_rule_tag_sparingly_and_preserves_words():
    turns = [Turn("HOST", " ".join(
        ["What actually changed this quarter?"] +
        ["Revenue grew again and the base compounded quietly."] * 12 +
        ["That is funny, honestly absurd."]))]
    tagged = rule_tag(turns, _show())
    assert strip_tags(tagged[0].text) == strip_tags(turns[0].text)
    n_tags = tagged[0].text.count("[")
    assert 1 <= n_tags <= 3  # sparse, not theatrical


def test_no_tag_when_budget_zero():
    show = _show()
    show.tagger.max_tags_per_100_words = 0
    turns = [Turn("HOST", "What changed? Everything changed!")]
    assert rule_tag(turns, show)[0].text == turns[0].text
