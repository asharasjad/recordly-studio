#!/usr/bin/env python3
"""Log in to X once on your Mac so Recordly's research can search X on the server.

Opens a Chromium window on x.com. Log in yourself (use a second X account if you can).
As soon as you're logged in, the session is saved to ~/Recordly-X/ and the window closes.
Then copy that folder to the server with the command this prints. Nothing is sent anywhere else.
"""
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path("~/Recordly-X").expanduser()

with sync_playwright() as p:
    browser = p.chromium.launch(headless=False,
                                ignore_default_args=["--enable-automation"],
                                args=["--disable-blink-features=AutomationControlled"])
    ctx = browser.new_context(viewport={"width": 1200, "height": 900}, locale="en-US")
    page = ctx.new_page()
    page.goto("https://x.com/login")
    page.bring_to_front()
    print("Log in to X in the Chrome window. Waiting up to 10 minutes…")
    deadline = time.time() + 600
    while time.time() < deadline:
        # Logged in once X has set its sign-in cookie, whatever page or tab you end up on.
        if any(c["name"] == "auth_token" for c in ctx.cookies("https://x.com")):
            page.wait_for_timeout(5000)
            OUT.mkdir(mode=0o700, exist_ok=True)
            ctx.storage_state(path=str(OUT / "session.json"))
            (OUT / "session.json").chmod(0o600)
            (OUT / "user-agent.txt").write_text(page.evaluate("navigator.userAgent"))
            print("SAVED to ~/Recordly-X")
            break
        time.sleep(1)
    else:
        print("Timed out before the home timeline showed. Run it again.")
    browser.close()
