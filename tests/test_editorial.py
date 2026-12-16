import pytest
from app.editorial import voice_errors, independent_page, source_errors
from app.rules import check

@pytest.mark.parametrize("line", [
    "Here's what happened.", "Here is the catch", "The catch?", "Why does that matter to you?",
    "Why should you care?", "This is the best part", "Here’s the good news.", "Here’s where it gets messy",
    "Here's the scale", "It’s a tool, not a toy.", "It's not a demo. It's a product.",
    "The kicker is the price.", "Here’s why it matters", "One catch.", "It’s local not cloud.",
    "A release, not a rumour", "Let that sink in.", "Delve into the landscape.",
])
def test_rejects_framing(line):
    assert voice_errors(line)

@pytest.mark.parametrize("line", [
    "It’s free and does not need a card.", "Tests catch bugs.", "NVIDIA says the rewrite can halve the code.",
    "Your agent reads fewer lines each time it opens the project.", "The company has not confirmed a date.",
])
def test_facts_survive(line):
    assert not voice_errors(line)

def test_sources():
    posts = [f"https://x.com/dev/status/{n}" for n in range(3)]
    proof = "https://example.org/release"
    assert not source_errors(posts+[proof], posts+[proof])
    assert source_errors([proof]+posts, posts+[proof])
    assert source_errors([posts[0]]*3+[proof], posts)
    assert source_errors(posts, posts)
    assert not independent_page("https://x.com/team")
    assert not independent_page("https://news.ycombinator.com/item?id=5")

def test_cta_and_voice_checks():
    assert any("CTA" in p for p in check([], "", "Comment NANO").problems)
    assert any("Rewrite" in p for p in check([], caption="Here's the catch.").problems)
