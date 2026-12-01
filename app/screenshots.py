"""Phone-sized screenshots of each beat's page (1320 x 2868, 186 px top strip).

Rules: never bypass paywalls and never hide page content; only click a cookie banner's
reject / essential-only button. X posts are captured from their public embed page,
which shows the post (with its images and username) and no replies.
"""
from __future__ import annotations

import io
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from PIL import Image, ImageDraw, ImageFont

WIDTH, HEIGHT, TOP = 1320, 2868, 186
VIEW_W, VIEW_H, SCALE = 440, 894, 3
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1")
DECLINE = re.compile(r"^(reject all|reject|decline|decline all|do not consent|only necessary|necessary only|"
                     r"essential cookies only|only essential cookies|reject non-essential|refuse all|deny all|"
                     r"continue without accepting|no thanks)$", re.I)
X_STATUS = re.compile(r"^https?://(www\.)?(x|twitter)\.com/[^/]+/status/(\d+)")

Log = Callable[[str], None]


def capture_url(url: str) -> str:
    m = X_STATUS.match(url)
    if m:
        return f"https://platform.twitter.com/embed/Tweet.html?id={m.group(3)}&theme=dark&dnt=true"
    return url


def slug(text: str, n: int = 36) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:n] or "image"


X_DARK = (21, 32, 43)


def is_x(url: str) -> bool:
    return bool(X_STATUS.match(url))


def compose_card(png: bytes) -> Image.Image:
    """An X post card, scaled up and centred under the top strip on X's dark background."""
    card = Image.open(io.BytesIO(png)).convert("RGB")
    w = WIDTH - 80
    card = card.resize((w, round(card.height * w / card.width)), Image.LANCZOS)
    if card.height > HEIGHT - TOP - 80:
        card = card.crop((0, 0, w, HEIGHT - TOP - 80))
    canvas = Image.new("RGB", (WIDTH, HEIGHT), X_DARK)
    canvas.paste(card, (40, TOP + 60))
    return canvas


def compose(png: bytes) -> Image.Image:
    shot = Image.open(io.BytesIO(png)).convert("RGB")
    if shot.width != WIDTH:
        shot = shot.resize((WIDTH, round(shot.height * WIDTH / shot.width)), Image.LANCZOS)
    bg = shot.getpixel((6, 6))
    canvas = Image.new("RGB", (WIDTH, HEIGHT), bg)
    canvas.paste(shot.crop((0, 0, WIDTH, HEIGHT - TOP)), (0, TOP))
    return canvas


def placeholder(url: str, reason: str) -> Image.Image:
    img = Image.new("RGB", (WIDTH, HEIGHT), (24, 24, 28))
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 48)
    except OSError:
        font = ImageFont.load_default()
    d.multiline_text((80, 900), f"Screenshot failed\n\n{reason[:120]}\n\n{url[:60]}", fill=(230, 230, 235), font=font, spacing=18)
    return img


def save_jpeg(img: Image.Image, path: Path, taken: datetime) -> None:
    exif = Image.Exif()
    stamp = taken.strftime("%Y:%m:%d %H:%M:%S")
    exif[306] = stamp
    sub = exif.get_ifd(0x8769)
    sub[0x9003] = stamp
    sub[0x9004] = stamp
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "JPEG", quality=88, exif=exif)


DECLINE_JS = """
() => {
  const re = new RegExp(%s, 'i');
  let n = 0;
  for (const b of document.querySelectorAll('button, a, [role=button]')) {
    if (re.test((b.innerText || '').trim())) { try { b.click(); n++; } catch (e) {} }
  }
  return n;
}
""" % repr(DECLINE.pattern)


class Screenshotter:
    """Wraps one headless Chromium for a batch of captures."""

    def __init__(self):
        self._pw = None
        self._browser = None

    def __enter__(self):
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(args=["--disable-dev-shm-usage", "--no-sandbox"])
        return self

    def __exit__(self, *exc):
        try:
            if self._browser:
                self._browser.close()
        finally:
            if self._pw:
                self._pw.stop()

    def capture(self, url: str) -> bytes:
        ctx = self._browser.new_context(viewport={"width": VIEW_W, "height": VIEW_H}, device_scale_factor=SCALE,
                                        is_mobile=True, has_touch=True, user_agent=UA, color_scheme="dark",
                                        locale="en-GB")
        try:
            page = ctx.new_page()
            page.goto(capture_url(url), wait_until="domcontentloaded", timeout=45000)
            try:
                page.wait_for_load_state("networkidle", timeout=8000)
            except Exception:
                pass
            for _ in range(2):
                try:
                    page.evaluate(DECLINE_JS)
                except Exception:
                    pass
                page.wait_for_timeout(1200)
            if is_x(url):
                # The embed is a small card: wait for it (and its images), then shoot just the card.
                page.evaluate("() => { document.documentElement.style.background = document.body.style.background = '#15202b'; }")
                card = page.locator("article").first
                card.wait_for(timeout=15000)
                page.wait_for_timeout(1500)
                return card.screenshot(type="png")
            page.evaluate("() => window.scrollTo(0, 0)")
            page.wait_for_timeout(500)
            return page.screenshot(type="png")
        finally:
            ctx.close()


def capture_beats(items: list[dict], images_dir: Path, base_time: datetime, log: Log,
                  shooter_factory=Screenshotter) -> list[str]:
    """items: [{order, video, beat, label, url}] in final order. Returns the saved file names."""
    cache: dict[str, Image.Image] = {}
    names: list[str] = []
    with shooter_factory() as shooter:
        for it in items:
            name = f"{it['order']:02d}-video{it['video']:02d}-beat{it['beat']}-{slug(it['label'])}.jpg"
            url = it["url"]
            if url not in cache:
                try:
                    png = shooter.capture(url)
                    cache[url] = compose_card(png) if is_x(url) else compose(png)
                    log(f"Captured {url[:80]}")
                except Exception as e:  # keep going; the phone shows a recapture button
                    log(f"Capture failed for {url[:80]}: {str(e)[:120]}")
                    cache[url] = placeholder(url, str(e))
            save_jpeg(cache[url], images_dir / name, base_time + timedelta(minutes=it["order"]))
            names.append(name)
    return names
