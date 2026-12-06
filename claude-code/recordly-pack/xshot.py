#!/usr/bin/env python3
"""Screenshots X posts as they look in the X app on a phone: the post, its likes and replies,
and X's own top bar, in the black "Lights out" theme. Uses the owner's saved X login (read only;
the session file is never printed).

Run through `recordly.py shots` / `recordly.py swap`, which upload the result to Recordly Studio.
  xshot.py OUT_DIR URL [URL ...]
Writes OUT_DIR/<post id>.png for each post that loaded and prints one JSON line per URL:
  {"url": ..., "file": ... } or {"url": ..., "error": ...}
Exit 3 means the X login has expired.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

CONF = Path("~/.config/recordly/x").expanduser()
SESSION = CONF / "session.json"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1")
STATUS = re.compile(r"^https?://(www\.)?(x|twitter)\.com/([^/]+)/status/(\d+)")

# Hides X's pop-ups and nags (open-in-app, sign-up, notifications prompts), not page content.
TIDY_JS = """
() => {
  const nag = /open (in|the) app|get the app|turn on notifications|don.t miss what.s happening|sign up|log in|see what.s happening|unlock more|subscribe to premium|try premium|upgrade to premium|cookies/i;
  for (const b of document.querySelectorAll('button, [role=button]')) {
    if (/^(refuse non-essential cookies|reject all|refuse all)$/i.test((b.innerText || '').trim())) { try { b.click(); } catch (e) {} }
  }
  for (const sel of ['[data-testid="sheetDialog"]', '[role="dialog"]', '[data-testid="BottomBar"]',
                     '[data-testid="app-bar-close"]', '#layers [data-testid="mask"]',
                     '[data-testid="FloatingActionButtonBase"]', 'a[href="/compose/post"]']) {
    for (const el of document.querySelectorAll(sel)) {
      if (sel.includes('dialog') && !nag.test(el.innerText || '')) continue;
      (el.closest('[data-testid="FloatingActionButtonBase"]') || el).remove();
    }
  }
  for (const el of document.querySelectorAll('#layers > div')) {
    if (nag.test(el.innerText || '')) el.remove();
  }
  document.documentElement.style.overflow = 'auto';
  document.body.style.overflow = 'auto';
}
"""


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__); return 2
    out = Path(argv[0]); out.mkdir(parents=True, exist_ok=True)
    if not SESSION.exists():
        print("X_LOGIN_MISSING: no saved X session on the server.")
        return 3
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--disable-blink-features=AutomationControlled", "--lang=en-US"])
        ctx = browser.new_context(storage_state=str(SESSION), user_agent=UA, locale="en-US",
                                  viewport={"width": 440, "height": 894}, device_scale_factor=3,
                                  is_mobile=True, has_touch=True, color_scheme="dark",
                                  timezone_id="America/New_York")
        # X's theme: night_mode 2 is "Lights out" (black).
        ctx.add_cookies([{"name": "night_mode", "value": "2", "domain": ".x.com", "path": "/"}])
        page = ctx.new_page()
        for url in argv[1:]:
            m = STATUS.match(url)
            if not m:
                print(json.dumps({"url": url, "error": "not an X post link"})); continue
            pid = m.group(4)
            try:
                page.goto(f"https://x.com/{m.group(3)}/status/{pid}", wait_until="domcontentloaded", timeout=45000)
                try:
                    page.wait_for_selector('article[data-testid="tweet"]', timeout=20000)
                except Exception:
                    if "/login" in page.url or "/i/flow" in page.url:
                        print("X_LOGIN_EXPIRED: the saved X login no longer works.")
                        return 3
                    body = page.inner_text("body")[:300]
                    print(json.dumps({"url": url, "error": "post did not load: " + " ".join(body.split())[:160]}))
                    continue
                # Let images, the replies and the counts load.
                try:
                    page.wait_for_load_state("networkidle", timeout=8000)
                except Exception:
                    pass
                page.wait_for_timeout(2500)
                page.evaluate(TIDY_JS)
                page.wait_for_timeout(500)
                page.evaluate(TIDY_JS)
                page.evaluate("() => window.scrollTo(0, 0)")
                page.wait_for_timeout(600)
                f = out / f"{pid}.png"
                page.screenshot(path=str(f), type="png")
                print(json.dumps({"url": url, "file": str(f)}))
            except Exception as e:
                print(json.dumps({"url": url, "error": str(e).splitlines()[0][:200]}))
        ctx.storage_state(path=str(SESSION))   # keep the session fresh
        SESSION.chmod(0o600)
        browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
