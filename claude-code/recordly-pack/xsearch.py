#!/usr/bin/env python3
"""Searches X in a background browser logged in with the owner's saved session. Read only.

Run through `recordly.py x "query"`, which adds the per-run limit and pacing.
  xsearch.py QUERY [--latest] [--max N]
Prints one JSON object per post. Exit 3 means the X login has expired.
The session file (~/.config/recordly/x/session.json) is used but never printed.
"""
from __future__ import annotations

import json
import sys
import urllib.parse
from pathlib import Path

from playwright.sync_api import sync_playwright

CONF = Path("~/.config/recordly/x").expanduser()
SESSION = CONF / "session.json"
UA_FILE = CONF / "user-agent.txt"
DEFAULT_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36")

EXTRACT = """() => [...document.querySelectorAll('article[data-testid="tweet"]')].map(a => {
  const link = [...a.querySelectorAll('a[href*="/status/"]')].find(l => l.querySelector('time'));
  const group = a.querySelector('[role="group"][aria-label]');
  return {
    url: link ? link.href : null,
    author: (a.querySelector('[data-testid="User-Name"]') || {}).innerText?.replace(/\\n/g, ' ') || '',
    time: a.querySelector('time')?.getAttribute('datetime') || '',
    text: (a.querySelector('[data-testid="tweetText"]') || {}).innerText || '',
    stats: group ? group.getAttribute('aria-label') : '',
    has_media: !!a.querySelector('[data-testid="tweetPhoto"], video'),
  };
})"""


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__); return 2
    query = argv[0]
    latest = "--latest" in argv
    limit = int(argv[argv.index("--max") + 1]) if "--max" in argv else 20
    if not SESSION.exists():
        print("X_LOGIN_MISSING: no saved X session on the server. The owner needs to run the X login script.")
        return 3
    ua = UA_FILE.read_text().strip() if UA_FILE.exists() else DEFAULT_UA
    url = "https://x.com/search?" + urllib.parse.urlencode({"q": query, "src": "typed_query", **({"f": "live"} if latest else {})})
    posts: dict[str, dict] = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--disable-blink-features=AutomationControlled"])
        ctx = browser.new_context(storage_state=str(SESSION), user_agent=ua, locale="en-US",
                                  viewport={"width": 1280, "height": 1000})
        page = ctx.new_page()
        response = page.goto(url, wait_until="domcontentloaded", timeout=45000)
        if response and response.status in (401, 403, 429, 503):
            print(f"X_SEARCH_UNAVAILABLE HTTP {response.status}")
            return 3
        try:
            page.wait_for_selector('article[data-testid="tweet"]', timeout=20000)
        except Exception:
            if "/login" in page.url or "/i/flow" in page.url or page.locator('a[href="/login"]').count():
                print("X_LOGIN_EXPIRED: the saved X login no longer works. The owner needs to run the X login script again.")
                return 3
            print("NO_RESULTS")
            return 0
        for _ in range(4):
            for post in page.evaluate(EXTRACT):
                if post["url"] and post["url"] not in posts:
                    posts[post["url"]] = post
            if len(posts) >= limit:
                break
            page.mouse.wheel(0, 2500)
            page.wait_for_timeout(1800)
        ctx.storage_state(path=str(SESSION))   # keep the session fresh
        SESSION.chmod(0o600)
        browser.close()
    for post in list(posts.values())[:limit]:
        print(json.dumps(post, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
