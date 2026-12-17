"""Editorial checks for creator-written surfaces and source selection."""
from __future__ import annotations

import re
import unicodedata
from urllib.parse import urlsplit

# Match framing devices, not ordinary factual negation or verbs like "catch".
_CUES = re.compile(r"""\b(?:
    here(?:'s|\s+(?:is|are))\s+(?:what|how|why|where|when|the|a|an|your|some|one)\b
  | (?:the|one|a|there's\s+(?:a|one)|there\s+is\s+(?:a|one))\s+(?:(?:big|real|only|little|small|major|important)\s+)?(?:catch|kicker|twist|caveat|plot\s+twist)\b(?=\s*(?:[?!.:,]|is\b|though\b|$))
  | (?:what's|what\s+is)\s+the\s+(?:catch|takeaway|big\s+deal)
  | (?:why\s+(?:does|should|would|do)\s+(?:this|that|it|you|we|anyone)\s+(?:even\s+|really\s+)?(?:matter|care)|why\s+(?:this|that|it)\s+matters)
  | what\s+does\s+(?:this|that|it)\s+mean\s+for\s+you
  | (?:(?:this|that|it)(?:'s|\s+is)\s+)?the\s+(?:best|crazy|wild|weird|scary|interesting|surprising|worst|cool|fun|messy|exciting)\s+(?:bit|part)(?=\s*(?:[?!.:,]|is\b|$))
  | (?:this\s+is\s+where\s+)?(?:it|things|this|that)\s+gets?\s+(?:messy|interesting|wild|weird|crazy|worse|better|complicated|tricky)
  | (?:the\s+)?(?:good|bad)\s+news(?=\s*(?:[?!.:,]|is\b|$))
  | (?:to\s+(?:give\s+you\s+(?:an\s+idea|a\s+sense)\s+of\s+the\s+scale|put\s+(?:this|that|it)\s+(?:in|into)\s+perspective)|let\s+that\s+sink\s+in|let's\s+(?:break\s+(?:this|it)\s+down|unpack|dive)|there's\s+more|wait\s+until\s+you\s+see|that's\s+huge)
  | (?:for\s+context|to\s+give\s+you\s+(?:some\s+)?context|think\s+about\s+that|but\s+wait|plot\s+twist|and\s+it\s+gets\s+(?:better|worse)|so\s+what|the\s+scale)(?=\s*[.:?!,])
  | (?:delv(?:e|ing)\s+into|ever\s+evolving\s+landscape|in\s+today's\s+fast\s+paced|at\s+the\s+end\s+of\s+the\s+day|only\s+time\s+will\s+tell|it\s+remains\s+to\s+be\s+seen|a\s+testament\s+to|underscores\s+the\s+importance|a\s+paradigm\s+shift|the\s+bottom\s+line|the\s+real\s+question\s+is)
)\b""", re.I | re.X)
_PIVOT = re.compile(r"""(?:
    \b(?:it|this|that|they)(?:'s|'re|\s+is|\s+are)\s+[^.!?;\n]{1,95}?(?:[,;:]\s*|[.!?]\s+|(?<!does)(?<!do)(?<!can)(?<!will)(?<!is)(?<!are)(?<!has)(?<!was)\s+)not\s+(?!yet\b|currently\b|available\b|confirmed\b)
  | \b(?:(?:it|this|that|they)\s+(?:isn't|aren't)|(?:it|this|that|they)(?:'s|'re|\s+is|\s+are)\s+not)\s+[^!?;\n]{1,90}?[.,;:]\s*(?:but\s+)?(?:it|this|that|they)(?:'s|'re|\s+is|\s+are)\b
  | \bnot\s+(?:just|only)\s+[^.!?;\n]{1,80}?(?:,\s*|\s+but\s+)
  | \b(?:it|this|that)\s+isn't\s+(?:just|about)\b
  | [,;:]\s*not\s+(?!yet\b|currently\b|available\b|confirmed\b)\w+
)""", re.I | re.X)


def voice_errors(text: str, check_cues: bool = True, check_pivots: bool = True) -> list[str]:
    normal = unicodedata.normalize("NFKC", text).translate(str.maketrans("’‘ʼ‐‑–—", "'''    "))
    normal = re.sub(r"\s+", " ", normal).strip()
    problems = []
    checks = []
    if check_cues:
        checks.append((_CUES, "Start with the fact, person, number or action"))
    if check_pivots:
        checks.append((_PIVOT, "State the fact directly without a contrast formula"))
    for pattern, hint in checks:
        hit = pattern.search(normal)
        if hit:
            problems.append(f'{hint}. Rewrite “{hit.group().strip()}”.')
    return problems


def post_id(url: str) -> str:
    m = re.fullmatch(r"https://(?:www\.)?(?:x|twitter)\.com/[a-z0-9_]{1,15}/status/([0-9]+)(?:/)?(?:[?#].*)?", url, re.I)
    return m.group(1) if m else ""


def independent_page(url: str) -> bool:
    page = urlsplit(url)
    host = (page.hostname or "").lower().rstrip(".")
    return page.scheme in ("https", "http") and bool(host) and not any(
        host == domain or host.endswith("." + domain)
        for domain in ("x.com", "twitter.com", "news.ycombinator.com"))


def is_hn(url: str) -> bool:
    return (urlsplit(url).hostname or "").lower().rstrip(".") in {"news.ycombinator.com", "www.news.ycombinator.com"}


def source_errors(urls: list[str], sources: list[str], min_posts: int = 3) -> list[str]:
    ids = [post_id(u) for u in urls if post_id(u)]
    available = {post_id(u) for u in sources if post_id(u)}
    issues = []
    if len(ids) != len(set(ids)):
        issues.append("Use each X post once per video. Choose a different post or primary source.")
    if available and urls and not post_id(urls[0]):
        issues.append("Open on a verified X post from this story.")
    if len(set(ids)) < min(min_posts, len(available)):
        issues.append(f"Show {min(min_posts,len(available))} distinct X posts already sourced for this story.")
    if not any(independent_page(u) for u in urls):
        issues.append("Show a primary document or original reporting alongside social posts.")
    if any(i not in available for i in ids):
        issues.append("Use verified X status links from the approved research.")
    return issues
