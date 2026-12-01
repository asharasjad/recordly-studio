"""The house script rules, checked in code so a bad script never reaches the phone."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

BANNED_WORDS = re.compile(r"\b(likes?|views|viral|tweets?|retweets?|reposts?)\b", re.I)
GH_HF = re.compile(r"https?://(www\.)?(github\.com|huggingface\.co)/", re.I)
CTA_REPO = 'Comment "{kw}" and I\'ll send you the repo.'
CTA_MODEL = 'Comment "{kw}" and I\'ll send you the link to the model.'
CTA_PATTERN = re.compile(r'Comment "([A-Z0-9]+)" and I\'ll send you (the repo|the link to the model)\.$')


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.?!])\s+", text.strip())
    return [p for p in parts if p]


@dataclass
class RuleReport:
    words: int
    longest_sentence: int
    digits: int
    dashes: int
    distinct_links: int
    has_question: bool
    problems: list[str] = field(default_factory=list)

    @property
    def passes(self) -> bool:
        return not self.problems


def check(beats: list[dict], link: str = "", cta: str = "") -> RuleReport:
    """beats: [{say, source_url}, ...]"""
    says = [b.get("say", "") for b in beats]
    joined = " ".join(says)
    words = len(joined.split())
    longest = max((len(s.split()) for s in split_sentences(joined)), default=0)
    digits = sum(c.isdigit() for c in joined)
    dashes = joined.count("—") + joined.count("–") + joined.count(" - ")
    links = len({b.get("source_url", "") for b in beats if b.get("source_url")})
    last = says[-1] if says else ""
    has_q = "?" in last
    problems: list[str] = []
    if len(beats) != 4:
        problems.append(f"needs exactly 4 beats, has {len(beats)}")
    if words < 95:
        problems.append(f"too short: {words} words (min 95)")
    if words > 125:
        problems.append(f"too long: {words} words (max 125)")
    if longest > 22:
        problems.append(f"a sentence has {longest} words (max 22)")
    if digits:
        problems.append(f"{digits} digit(s) in the Say lines; spell numbers out")
    if dashes:
        problems.append(f"{dashes} dash(es) in the Say lines")
    if not 2 <= links <= 3:
        problems.append(f"{links} different links (needs 2 to 3)")
    if not has_q:
        problems.append("beat 4 must contain one question")
    bad = sorted({m.group(0).lower() for m in BANNED_WORDS.finditer(joined)})
    if bad:
        problems.append("mentions " + ", ".join(bad) + " (never talk about posts, likes, views or going viral)")
    needs_cta = bool(link and GH_HF.match(link))
    if needs_cta:
        m = CTA_PATTERN.search(last.strip())
        if not m:
            problems.append('beat 4 must end with: Comment "KEYWORD" and I\'ll send you the repo. (or ...the link to the model.)')
        elif cta and cta.strip() != m.group(0):
            problems.append("the CTA field must match the CTA spoken at the end of beat 4")
    return RuleReport(words, longest, digits, dashes, links, has_q, problems)
