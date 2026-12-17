"""Human-readable copies of a pack, in the same format as the hand-made daily files
(so the iPhone app's markdown importer reads them too)."""
from __future__ import annotations

from pathlib import Path

from .config import CATEGORIES, CHANNELS
from .rules import check

SECTION = {"top": "TOP STORIES", "hack": "HACKS", "repo": "REPOS", "model": "OPEN MODELS",
           "workstation": "WORKSTATION AND LOCAL AI SETUPS", "funding": "FUNDING & VC",
           "exit": "EXITS & SHAKEUPS", "growth": "GROWTH OPPORTUNITIES", "playbook": "FOUNDER PLAYBOOKS & PROGRAMS"}


def _who(pack: dict) -> str:
    return CHANNELS["vc" if pack["date"].endswith("-vc") else "ai"]


def _flags(v: dict) -> str:
    return "".join(f" ({f})" for f in v.get("status_flags") or [])


def news_md(pack: dict) -> str:
    out = [f"# News list, {pack['date'][:10]}, {_who(pack)} ({len(pack['videos'])} stories)", ""]
    if pack.get("notes"):
        out += [pack["notes"], ""]
    if pack.get("skipped"):
        out += ["**Skipped:** " + "; ".join(pack["skipped"]), ""]
    current = None
    for v in pack["videos"]:
        cat = v.get("category", "top")
        if cat != current:
            out += ["---", "", f"## {SECTION.get(cat, cat.upper())}", ""]
            current = cat
        r = v.get("research", {})
        out += [f"### {v['number']}. {v['title']}{_flags(v)}"]
        if not v.get("approved", True):
            out += ["- **Dropped in review.**"]
        out += [f"- **Traction:** {r.get('traction', '')}", f"- **What happened:** {r.get('summary', '')}",
                f"- **Caveats:** {r.get('caveats', '')}"]
        links = ", ".join(f"[{s['label']}]({s['url']})" for s in r.get("sources", []))
        out += [f"- **Links:** {links}", ""]
    return "\n".join(out)


def scripts_md(pack: dict) -> str:
    out = [f"# Video scripts, {pack['date'][:10]}, {_who(pack)} ({len(pack['videos'])} stories)", ""]
    for v in pack["videos"]:
        if not v.get("approved", True) or not v.get("beats"):
            continue
        out += ["---", "", f"### {v['number']}. {v['title']}{_flags(v)}", f"**On-screen hook:** {v['hook']}", ""]
        for b in v["beats"]:
            out += [f"**{b['n']} — Say:** \"{b['say']}\"",
                    f"**Put behind:** [{b.get('source_label', '')}]({b.get('source_url', '')})", ""]
    return "\n".join(out)


def list_md(pack: dict) -> str:
    out = [f"# {pack['date'][:10]} video list, {_who(pack)}", ""]
    for v in pack["videos"]:
        if not v.get("approved", True) or not v.get("beats"):
            continue
        out += [f"### {v['number']}. {v['title']}{_flags(v)}", f"**OPENER:** {v.get('opener', 'BREAKING')}",
                f"**ON SCREEN TEXT HOOK:** {v['hook']}"]
        if v.get("link"):
            out += [f"**LINK:** {v['link']}", f"**CTA:** {v.get('cta', '')}"]
        out += [f"**CAPTION:** {v.get('caption', '')}"]
        rep = check(v["beats"], v.get("link", ""), v.get("cta", ""), v.get("hook", ""),
                    channel="vc" if pack["date"].endswith("-vc") else "ai")
        if rep.problems:
            out += [f"**RULE CHECK:** {'; '.join(rep.problems)}"]
        out += [""]
    return "\n".join(out)


def captions_txt(pack: dict) -> str:
    return "\n".join(f"#{v['number']} {v['title']}\n{v.get('caption', '')}\n" for v in pack["videos"]
                     if v.get("approved", True) and v.get("beats"))


def write_all(pack: dict, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "news.md").write_text(news_md(pack))
    if any(v.get("beats") for v in pack["videos"]):
        (folder / "scripts.md").write_text(scripts_md(pack))
        (folder / "list.md").write_text(list_md(pack))
        (folder / "captions.txt").write_text(captions_txt(pack))


__all__ = ["write_all", "news_md", "scripts_md", "list_md", "captions_txt", "CATEGORIES"]
