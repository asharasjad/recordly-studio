#!/usr/bin/env python3
"""Phone recaptures always use the same mobile template as Studio, independent of search."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import xpublic
from playwright.sync_api import sync_playwright


def public_shots(browser,out,urls):
    # Studio and the installed standalone helper share one mobile layout.
    js=Path(__file__).with_name("x_mobile.js")
    if not js.exists():
        js=Path(__file__).resolve().parents[2]/"app"/"x_mobile.js"
    layout=js.read_text(encoding="utf-8")
    ctx=browser.new_context(viewport={"width":440,"height":894},device_scale_factor=3,locale="en-US",color_scheme="dark",timezone_id="Europe/London")
    try:
        for url in urls:
            match=xpublic.POST.fullmatch(url)
            if not match:
                print(json.dumps({"url":url,"error":"invalid post URL"}))
                continue
            page=ctx.new_page()
            try:
                pid=match[2]
                page.goto(f"https://platform.twitter.com/embed/Tweet.html?id={pid}&theme=dark&dnt=true&lang=en",
                          wait_until="domcontentloaded",timeout=18000)
                card=page.locator("article").first
                card.wait_for(timeout=12000)
                page.wait_for_timeout(1500)
                target=out/(pid+".png")
                if not page.evaluate(layout):
                    raise ValueError("No readable mobile layout")
                page.screenshot(path=str(target),type="png",timeout=8000)
                print(json.dumps({"url":url,"file":str(target)}))
            except Exception:
                print(json.dumps({"url":url,"error":"Mobile X view unavailable. Keep the existing image."}))
            finally:
                page.close()
    finally:
        ctx.close()
    return 0


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__); return 2
    out = Path(argv[0]); out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        return public_shots(browser,out,argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
