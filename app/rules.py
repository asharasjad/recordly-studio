"""The house script rules, checked in code so a bad script never reaches the phone."""
from __future__ import annotations

import re
from .editorial import voice_errors
from dataclasses import dataclass, field

BANNED_WORDS = re.compile(r"\b(likes|views|viral|tweets?|retweets?|reposts?)\b", re.I)
# Hype that replaces facts; the channel's energy comes from what happened, not these.
HYPE = re.compile(r"\b(game ?changer|game ?changing|revolutionary|revolutioni[sz]e[sd]?|insane(ly)?|mind ?blowing|buckle up|let'?s dive in|you won'?t believe|in a world where)\b", re.I)
# @ashar.vc's banned startup-guru words, on top of HYPE.
VC_HYPE = re.compile(r"\b(delv(e|es|ed|ing)|landscape|unleash(es|ed|ing)?|seamless(ly)?|robust|cutting[ -]edge|"
                     r"disrupt(s|ed|ing|ion|ive)?|in today'?s world|the future of|10x your|ten x your)\b", re.I)
# Words a punchy opening never starts with.
FILLER_OPENER = re.compile(r"^\s*(so|okay|ok|hey|today|welcome|in today'?s)\b", re.I)
YOU = re.compile(r"\b(you|your|you're|you'll|you've|yours)\b", re.I)
FIRST_SENTENCE_MAX = 14
HOOK_MAX = 60
GH_HF = re.compile(r"https?://(www\.)?(github\.com|huggingface\.co)/", re.I)
CTA_REPO = 'Comment "{kw}" and I\'ll send you the repo.'
CTA_MODEL = 'Comment "{kw}" and I\'ll send you the link to the model.'
CTA_PATTERN = re.compile(r'Comment "([A-Z0-9]+)" and I\'ll send you (the repo|the link to the model)\.$')
CTA_LINK = 'Comment "{kw}" and I\'ll send you the link.'
CTA_LINK_PATTERN = re.compile(r'Comment "([A-Z]+)" and I\'ll send you the link\.$')
WEB = re.compile(r"https://\S+$")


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


def _compile_word_list(words: list[str] | None, fallback: re.Pattern) -> re.Pattern:
    if words is None:
        return fallback
    cleaned = [re.escape(w.strip()) for w in words if isinstance(w, str) and w.strip()]
    if not cleaned:
        return re.compile(r"(?!x)x")
    return re.compile(r"\b(?:" + "|".join(cleaned) + r")\b", re.I)


def _compile_opener_list(words: list[str] | None, fallback: re.Pattern) -> re.Pattern:
    if words is None:
        return fallback
    cleaned = [re.escape(w.strip()) for w in words if isinstance(w, str) and w.strip()]
    if not cleaned:
        return re.compile(r"(?!x)x")
    return re.compile(r"^\s*(?:" + "|".join(cleaned) + r")\b", re.I)


def check(beats: list[dict], link: str = "", cta: str = "", hook: str = "", caption: str = "",
          channel: str = "ai", rule_cfg: dict | None = None) -> RuleReport:
    """beats: [{say, source_url}, ...]; hook: the on-screen hook (checked when given).
    channel "vc" (@ashar.vc) bans the startup-guru words too, and its link can be any page viewers can
    open or apply to, offered with 'Comment "KEYWORD" and I'll send you the link.'
    Optional rule_cfg overrides thresholds and word lists from BrainStore."""
    cfg = rule_cfg or {}
    beats_count = int(cfg.get("beats_count", 4))
    min_words = int(cfg.get("min_words", 95))
    max_words = int(cfg.get("max_words", 125))
    max_sentence = int(cfg.get("max_sentence_words", 22))
    first_max = int(cfg.get("first_sentence_max", FIRST_SENTENCE_MAX))
    hook_max = int(cfg.get("hook_max", HOOK_MAX))
    min_links = int(cfg.get("min_links", 2))
    max_links = int(cfg.get("max_links", 4))
    req_q = bool(cfg.get("require_question_beat4", True))
    req_you = bool(cfg.get("require_second_person", True))
    forbid_digits = bool(cfg.get("forbid_digits", True))
    forbid_dashes = bool(cfg.get("forbid_dashes", True))
    check_cues = bool(cfg.get("check_editorial_cues", True))
    check_pivots = bool(cfg.get("check_contrast_pivots", True))

    banned_re = _compile_word_list(cfg.get("banned_words"), BANNED_WORDS)
    hype_re = _compile_word_list(cfg.get("hype_words"), HYPE)
    vc_hype_re = _compile_word_list(cfg.get("vc_hype_words"), VC_HYPE)
    filler_re = _compile_opener_list(cfg.get("filler_openers"), FILLER_OPENER)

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
    for field_name, text in [("Hook",hook),("Caption",caption), *[(f"Beat {i}",t) for i,t in enumerate(says,1)]]:
        problems.extend(f"{field_name} · {issue}" for issue in voice_errors(text, check_cues=check_cues, check_pivots=check_pivots))
    if not any("Rewrite" in problem for problem in problems):
        problems.extend(voice_errors(joined, check_cues=check_cues, check_pivots=check_pivots))
    if len(beats) != beats_count:
        problems.append(f"needs exactly {beats_count} beats, has {len(beats)}")
    if words < min_words:
        problems.append(f"too short: {words} words (min {min_words})")
    if words > max_words:
        problems.append(f"too long: {words} words (max {max_words})")
    if longest > max_sentence:
        problems.append(f"a sentence has {longest} words (max {max_sentence})")
    if forbid_digits and digits:
        problems.append(f"{digits} digit(s) in the Say lines; spell numbers out")
    if forbid_dashes and dashes:
        problems.append(f"{dashes} dash(es) in the Say lines")
    if not min_links <= links <= max_links:
        problems.append(f"{links} different links (needs {min_links} to {max_links})")
    if req_q and (not has_q or joined.count("?") != 1):
        problems.append(f"beat {beats_count} must contain one question")
    first = split_sentences(says[0])[0] if says and says[0].strip() else ""
    if len(first.split()) > first_max:
        problems.append(f"beat 1's first sentence has {len(first.split())} words (max {first_max}): lead with the hook")
    if filler_re.match(first):
        problems.append("beat 1 opens with a filler word (So, Okay, Hey, Today, Welcome): start on the news")
    if req_you and joined.strip() and not YOU.search(joined):
        problems.append('never talks to the viewer: say "you" or "your" at least once')
    hype = sorted({m.group(0).lower() for m in hype_re.finditer(joined)}
                  | ({m.group(0).lower() for m in vc_hype_re.finditer(f"{hook} {joined} {caption}")} if channel == "vc" else set()))
    if hype:
        problems.append("hype words: " + ", ".join(hype) + " (use the concrete fact instead)")
    if hook and len(hook) > hook_max:
        problems.append(f"the on-screen hook is {len(hook)} characters (max {hook_max})")
    bad = sorted({m.group(0).lower() for m in banned_re.finditer(joined)})
    if bad:
        problems.append("mentions " + ", ".join(bad) + " (never talk about posts, likes, views or going viral)")
    needs_cta = bool(link and GH_HF.match(link))
    if channel == "vc":
        if link:
            m = CTA_LINK_PATTERN.search(last.strip())
            if not WEB.match(link):
                problems.append("the link must be one full https:// page")
            elif not m:
                problems.append('beat 4 must end with: Comment "KEYWORD" and I\'ll send you the link.')
            elif (cta or "").strip() != m.group(0):
                problems.append("the CTA field must match the CTA spoken at the end of beat 4")
            elif caption and not caption.strip().endswith(m.group(0)):
                problems.append("End the caption with the exact CTA from beat four.")
        elif cta or re.search(r"""\bcomment\s+["'“]""", joined + " " + caption, re.I):
            problems.append("Leave CTA empty unless the approved story has a link viewers can open or apply to.")
    elif needs_cta:
        m = CTA_PATTERN.search(last.strip())
        if not m:
            problems.append('beat 4 must end with: Comment "KEYWORD" and I\'ll send you the repo. (or ...the link to the model.)')
        elif (cta or "").strip() != m.group(0):
            problems.append("the CTA field must match the CTA spoken at the end of beat 4")
        elif caption and not caption.strip().endswith(m.group(0)):
            problems.append("End the caption with the exact CTA from beat four.")
        elif ("github.com/" in link.lower()) != (m.group(2) == "the repo"):
            problems.append("Match the comment offer to the approved repo or model.")
    elif cta or link or re.search(r"""\bcomment\s+["'“]""", joined + " " + caption, re.I):
        problems.append("Leave CTA and link empty unless the brief provides a repo or model.")
    return RuleReport(words, longest, digits, dashes, links, has_q, problems)
