"""Phone-sized screenshots of each beat's page (1320 x 2868, 186 px top strip).

Rules: never bypass paywalls, logins or bot checks. Cookie banners are refused (reject or
essential-only, in any language) and any banner left over is removed, since it is not page
content. Pages load in US English. A page showing a bot check ("verify you are human"), an error,
a cookie wall that won't go away, or a non-English page is not used: the beat falls back to the
story's next source (its X post first). Ad slots and pinned notices (ad choices, newsletter, app
prompts) are hidden. X posts are captured here only as a fallback, from their public embed card
restyled to X's black theme: Claude Code re-shoots them in the logged-in X app (claude-code/
recordly-pack/xshot.py) and uploads those through the swap endpoint.
"""
from __future__ import annotations

import io
import os
import re
import signal
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from PIL import Image, ImageDraw, ImageFont

WIDTH, HEIGHT, TOP = 1320, 2868, 186
VIEW_W, VIEW_H, SCALE = 440, 894, 3
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1")

# Reject / essential-only buttons, in English and the languages a European server IP tends to get.
DECLINE = re.compile(
    r"^(reject all|reject|reject all cookies|decline|decline all|do not consent|i do not accept|only necessary|"
    r"necessary only|necessary cookies only|use necessary cookies only|essential cookies only|only essential cookies|"
    r"reject non-essential|reject optional cookies|refuse all|deny all|deny|continue without accepting|no thanks|"
    r"avvisa alla|avvisa|neka alla|endast nödvändiga|alle ablehnen|ablehnen|nur notwendige|tout refuser|refuser tout|"
    r"refuser|continuer sans accepter|rechazar todo|rechazar|rifiuta tutto|rifiuta|alles weigeren|weigeren|"
    r"afvis alle|avvis alle|hylkää kaikki|odrzuć wszystkie|rejeitar tudo|recusar tudo)$", re.I)
# Known consent-manager reject buttons.
DECLINE_SELECTORS = ["#onetrust-reject-all-handler", "button.reject-all", "button[name=reject]",
                     "#didomi-notice-disagree-button", ".didomi-continue-without-agreeing",
                     "[data-testid=uc-deny-all-button]", "#CybotCookiebotDialogBodyButtonDecline",
                     ".qc-cmp2-summary-buttons button[mode=secondary]", "button.sp_choice_type_REJECT_ALL",
                     ".fc-cta-do-not-consent", "#truste-consent-required"]
# Bot checks and error pages: never bypassed; the beat falls back to another source.
BLOCKED = re.compile(
    r"verify (that )?you are (a )?human|are you a robot|could not be verified|couldn.t be verified|"
    r"checking (if the site connection is secure|your browser)|just a moment\.\.\.|attention required|"
    r"access (is )?denied|request (was )?blocked|you have been blocked|unusual traffic|"
    r"enable javascript and cookies|press (&|and) hold|pardon our interruption|security check|"
    r"403 forbidden|404 not found|page not found|this page (could not|can.t) be found|site can.t be reached", re.I)
# A cookie or consent box.
CONSENT_WORDS = re.compile(
    r"cookie|consent|gdpr|onetrust|didomi|sp_message|truste|qc-cmp|usercentrics|cookiebot|evidon|osano|iubenda|"
    r"integritet|datenschutz|kakor|privacy (settings|choices|preferences)|we value your privacy|your privacy (is|matters)",
    re.I)
# Notices pinned over the page that aren't its content: ad-choice notices, newsletter and app prompts.
NOTICE_WORDS = re.compile(
    r"personali[sz]ed ads|choice for ads|ad choices|your choices|pay to remove|subscribe|newsletter|sign up|"
    r"sign in to|create (a free )?account|download (the|our) app|open in (the )?app|get the app|turn on notifications|"
    r"allow notifications|we use cookies|privacy policy|terms of (use|service)|continue reading|reader mode",
    re.I)
X_STATUS = re.compile(r"^https?://(www\.)?(x|twitter)\.com/[^/]+/status/(\d+)")

Log = Callable[[str], None]


OWN_SHOTS = "Waiting for your own screenshot"


class Blocked(Exception):
    """The page can't be used as a screenshot (bot check, error, cookie wall, not English)."""


def capture_url(url: str, x_theme: str = "dark", prefer_x_embed: bool = True) -> str:
    m = X_STATUS.match(url)
    if m and prefer_x_embed:
        theme = "light" if x_theme == "light" else "dark"
        return f"https://platform.twitter.com/embed/Tweet.html?id={m.group(3)}&theme={theme}&dnt=true&lang=en"
    return url


def slug(text: str, n: int = 36) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:n] or "image"


def is_x(url: str) -> bool:
    return bool(X_STATUS.match(url))


def compose(png: bytes, top_strip: int = TOP) -> Image.Image:
    top = max(0, min(int(top_strip), 600))
    shot = Image.open(io.BytesIO(png)).convert("RGB")
    if shot.width != WIDTH:
        shot = shot.resize((WIDTH, round(shot.height * WIDTH / shot.width)), Image.LANCZOS)
    bg = shot.getpixel((6, 6))
    canvas = Image.new("RGB", (WIDTH, HEIGHT), bg)
    canvas.paste(shot.crop((0, 0, WIDTH, max(1, HEIGHT - top))), (0, top))
    return canvas


def as_is(data: bytes) -> Image.Image:
    """The owner's own picture, kept as it is (only turned upright and capped in size)."""
    from PIL import ImageOps
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    img.thumbnail((WIDTH * 2, HEIGHT * 2))
    return img


def blank_top(png: bytes) -> int:
    """How many pixel rows at the top of a screenshot are one flat colour (an empty ad slot or gap)."""
    img = Image.open(io.BytesIO(png)).convert("L")
    w, h = img.size
    small = img.resize((max(1, w // 4), h), Image.BILINEAR)
    px = small.load()
    sw = small.size[0]
    for y in range(h):
        row = [px[x, y] for x in range(0, sw, 2)]
        if max(row) - min(row) > 12:
            return y
    return h


def placeholder(url: str, reason: str) -> Image.Image:
    img = Image.new("RGB", (WIDTH, HEIGHT), (24, 24, 28))
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 48)
    except OSError:
        font = ImageFont.load_default()
    d.multiline_text((80, 900), f"Screenshot failed\n\n{reason[:120]}\n\n{url[:60]}", fill=(230, 230, 235), font=font, spacing=18)
    return img


def save_jpeg(img: Image.Image, path: Path, taken: datetime, quality: int = 88) -> None:
    exif = Image.Exif()
    stamp = taken.strftime("%Y:%m:%d %H:%M:%S")
    exif[306] = stamp
    sub = exif.get_ifd(0x8769)
    sub[0x9003] = stamp
    sub[0x9004] = stamp
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "JPEG", quality=max(50, min(int(quality), 100)), exif=exif)


DECLINE_JS = """
() => {
  const re = new RegExp(%s, 'i');
  const sels = %s;
  let n = 0;
  for (const s of sels) { for (const b of document.querySelectorAll(s)) { try { b.click(); n++; } catch (e) {} } }
  for (const b of document.querySelectorAll('button, a, [role=button], input[type=button], input[type=submit]')) {
    const t = (b.innerText || b.value || b.getAttribute('aria-label') || '').trim();
    if (t.length < 50 && re.test(t)) { try { b.click(); n++; } catch (e) {} }
  }
  return n;
}
""" % (repr(DECLINE.pattern), repr(DECLINE_SELECTORS))

# Removes cookie/consent overlays still showing (they are not page content), the dimmer behind
# them, and the scroll lock they put on the page.
UNBLOCK_JS = """
() => {
  const kw = new RegExp(%s, 'i');
  const notice = new RegExp(%s, 'i');
  let removed = 0;
  for (const el of Array.from(document.querySelectorAll('body *'))) {
    if (!el.isConnected) continue;
    const cs = getComputedStyle(el);
    if (cs.position !== 'fixed' && cs.position !== 'sticky') continue;
    const sig = [el.id, typeof el.className === 'string' ? el.className : '', el.getAttribute('aria-label') || '',
                 el.getAttribute('src') || '', (el.innerText || '').slice(0, 600)].join(' ');
    if (kw.test(sig)) { el.remove(); removed++; continue; }
    const r = el.getBoundingClientRect();
    // Pinned notices in the lower half (sticky headers at the top are kept).
    if (r.top > innerHeight * 0.4 && r.height < innerHeight * 0.6 && notice.test((el.innerText || '').slice(0, 600))) {
      el.remove(); removed++; continue;
    }
    if (r.width >= innerWidth * 0.9 && r.height >= innerHeight * 0.9 && (el.innerText || '').trim().length < 20) {
      el.remove(); removed++;
    }
  }
  for (const f of Array.from(document.querySelectorAll('iframe'))) {
    if (kw.test((f.id || '') + ' ' + (f.src || '') + ' ' + (f.title || ''))) { f.remove(); removed++; }
  }
  for (const n of [document.documentElement, document.body]) {
    if (!n) continue;
    n.style.setProperty('overflow', 'auto', 'important');
    if (getComputedStyle(n).position === 'fixed') n.style.setProperty('position', 'static', 'important');
  }
  return removed;
}
""" % (repr(CONSENT_WORDS.pattern), repr(NOTICE_WORDS.pattern))

# Hides ad slots (empty or not): ad iframes and the boxes around them, ad containers, and the
# "Advertisement" placeholders they leave. Ads aren't the story and leave blank bands.
ADS_JS = r"""
() => {
  const adFrame = /google_ads|doubleclick|googlesyndication|amazon-adsystem|adnxs|taboola|outbrain|criteo|adsafeprotected|moatads/i;
  const adName = /(^|[\s_-])(ad|ads|advert|adverts|advertisement|adslot|adunit|ad-slot|ad-unit|ad-container|ad-wrapper|gpt-ad|dfp|sponsored|taboola|outbrain)([\s_-]|$)|google_ads|div-gpt-ad|adsbygoogle|sdaContainer|AdContainer|adWrapper/;
  const adText = /^(advertisement|advertising|ad|ads|sponsored|sponsored content|story continues below( this ad| advertisement)?|scroll to continue( with content)?)$/i;
  let n = 0;
  const hide = el => { if (el && el !== document.body && el.style) { el.style.setProperty('display', 'none', 'important'); n++; } };
  const box = el => {
    // Climb to the biggest wrapper that holds nothing but the ad.
    let cur = el;
    while (cur.parentElement && cur.parentElement !== document.body) {
      const p = cur.parentElement, r = p.getBoundingClientRect();
      if ((p.innerText || '').replace(adText, '').trim().length > 20 || r.height > innerHeight * 0.7) break;
      cur = p;
    }
    return cur;
  };
  for (const f of document.querySelectorAll('iframe')) {
    if (adFrame.test((f.id || '') + ' ' + (f.src || '') + ' ' + (f.name || ''))) hide(box(f));
  }
  for (const el of document.querySelectorAll('ins.adsbygoogle, [id^="google_ads"], [id*="div-gpt-ad"], [data-ad], [data-ad-slot], [data-adunit]')) hide(box(el));
  for (const el of document.querySelectorAll('body div, body aside, body section, body span')) {
    const sig = (el.id || '') + ' ' + (typeof el.className === 'string' ? el.className : '');
    const t = (el.innerText || '').trim();
    if ((adName.test(sig) && t.length < 40) || (adText.test(t) && el.getBoundingClientRect().height < 400)) hide(box(el));
  }
  return n;
}
"""

# What is on screen: title, page language, visible text, and any big consent box still visible.
INSPECT_JS = """
() => {
  const kw = new RegExp(%s, 'i');
  const text = (document.body ? document.body.innerText : '') || '';
  let consent = '';
  for (const el of Array.from(document.querySelectorAll('body *'))) {
    const cs = getComputedStyle(el);
    if (cs.position !== 'fixed' || cs.display === 'none' || cs.visibility === 'hidden') continue;
    const r = el.getBoundingClientRect();
    if (r.width * r.height < innerWidth * innerHeight * 0.2) continue;
    const t = (el.innerText || '').slice(0, 600);
    if (kw.test(t)) { consent = t.slice(0, 120); break; }
  }
  return {title: document.title || '', lang: (document.documentElement.lang || '').toLowerCase(),
          text: text.slice(0, 3000), length: text.length, consent};
}
""" % repr(CONSENT_WORDS.pattern)

X_MOBILE_JS = Path(__file__).with_name("x_mobile.js").read_text(encoding="utf-8")


def problem(info: dict) -> str | None:
    """Why a loaded page can't be used, or None."""
    title = info.get("title", "")
    head = title + "\n" + info.get("text", "")[:1500]
    if BLOCKED.search(title) or (info.get("length", 0) < 2500 and BLOCKED.search(head)):
        return "bot check or error page"
    if info.get("consent"):
        return "cookie banner still showing"
    lang = info.get("lang", "")
    if lang and not lang.startswith("en"):
        return f"page is not in English ({lang})"
    if info.get("length", 0) < 80:
        return "page is blank"
    return None


PAGE_LIMIT = 150   # seconds one page may take in all


def kill_renderers(proc: Path = Path("/proc")) -> int:
    """Ends the page processes of our own headless Chromium. Playwright can't time out a script on a
    page whose own code never stops; ending the page's process makes that call fail instead."""
    parents, renderers = {}, []
    for d in proc.glob("[0-9]*"):
        try:
            parents[int(d.name)] = int((d / "stat").read_text().rsplit(")", 1)[1].split()[1])
            if b"--type=renderer" in (d / "cmdline").read_bytes():
                renderers.append(int(d.name))
        except (OSError, ValueError, IndexError):
            continue
    killed = 0
    for pid in renderers:
        up = pid
        while up in parents and up != os.getpid():
            up = parents[up]
        if up == os.getpid():
            try:
                os.kill(pid, signal.SIGKILL)
                killed += 1
            except OSError:
                pass
    return killed


class Screenshotter:
    """Wraps one headless Chromium for a batch of captures."""

    def __init__(self):
        self._pw = None
        self._browser = None

    def __enter__(self):
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        try:
            self._browser = self._pw.chromium.launch(args=["--disable-dev-shm-usage", "--no-sandbox", "--lang=en-US"])
        except Exception:
            self._pw.stop()
            raise
        return self

    def __exit__(self, *exc):
        try:
            if self._browser:
                self._browser.close()
        finally:
            if self._pw:
                self._pw.stop()

    def capture(self, url: str, shot_cfg: dict | None = None) -> bytes:
        """A PNG of the page. Raises Blocked when the page can't be used or never settles."""
        stuck = threading.Event()

        def give_up():
            stuck.set()
            kill_renderers()

        timer = threading.Timer(PAGE_LIMIT, give_up)
        timer.daemon = True
        timer.start()
        try:
            return self._capture(url, shot_cfg)
        except Exception as e:
            if stuck.is_set():
                raise Blocked(f"the page was still busy after {PAGE_LIMIT} seconds") from e
            raise
        finally:
            timer.cancel()

    def _capture(self, url: str, shot_cfg: dict | None = None) -> bytes:
        cfg = shot_cfg or {}
        extra_domains = [d.strip().lower() for d in (cfg.get("extra_blocked_domains") or []) if isinstance(d, str) and d.strip()]
        if extra_domains:
            from urllib.parse import urlsplit
            host = (urlsplit(url).hostname or "").lower()
            if any(host == d or host.endswith("." + d) for d in extra_domains):
                raise Blocked(f"domain {host} is in your blocked domains list")
        x_theme = "light" if cfg.get("x_theme") == "light" else "dark"
        prefer_x = bool(cfg.get("prefer_x_embed", True))
        decline_cookies = bool(cfg.get("decline_cookies", True))
        hide_notices = bool(cfg.get("hide_notices", True))
        extra_sels = [s.strip() for s in (cfg.get("extra_decline_selectors") or []) if isinstance(s, str) and s.strip()]

        ctx = self._browser.new_context(viewport={"width": VIEW_W, "height": VIEW_H}, device_scale_factor=SCALE,
                                        is_mobile=not is_x(url), has_touch=True, user_agent=UA, color_scheme=x_theme,
                                        locale="en-US", timezone_id="Europe/London" if is_x(url) else "America/New_York",
                                        extra_http_headers={"Accept-Language": "en-US,en;q=0.9"})
        try:
            page = ctx.new_page()
            resp = page.goto(capture_url(url, x_theme=x_theme, prefer_x_embed=prefer_x), wait_until="domcontentloaded", timeout=45000)
            if resp is not None and resp.status >= 400:
                raise Blocked(f"the site answered {resp.status}")
            if is_x(url) and prefer_x:
                # Render the public post at the phone viewport width.
                card = page.locator("article").first
                try:
                    card.wait_for(timeout=15000)
                except Exception:
                    raise Blocked("the X post did not load (deleted or private?)")
                page.wait_for_timeout(1500)
                if not page.evaluate(X_MOBILE_JS):
                    raise Blocked("X post could not fit a readable phone layout")
                return page.screenshot(type="png")
            try:
                page.wait_for_load_state("networkidle", timeout=8000)
            except Exception:
                pass
            if decline_cookies:
                for _ in range(3):
                    clicked = 0
                    for frame in list(page.frames):
                        try:
                            clicked += frame.evaluate(DECLINE_JS)
                            if extra_sels:
                                clicked += frame.evaluate(
                                    "(sels) => { let n = 0; for (const s of sels) for (const b of document.querySelectorAll(s)) { try { b.click(); n++; } catch {} } return n; }",
                                    extra_sels,
                                )
                        except Exception:
                            pass
                    page.wait_for_timeout(1500)
                    if not clicked:
                        break
            try:
                page.wait_for_load_state("domcontentloaded", timeout=8000)
            except Exception:
                pass
            # Declining can reload the page, and some notices only show up once it settles.
            try:
                page.wait_for_load_state("networkidle", timeout=6000)
            except Exception:
                pass
            page.wait_for_timeout(1500)
            if hide_notices:
                for _ in range(2):
                    page.evaluate(UNBLOCK_JS)
                    page.evaluate(ADS_JS)
                    page.wait_for_timeout(1200)
            why = problem(page.evaluate(INSPECT_JS))
            if why:
                raise Blocked(why)
            page.evaluate("() => window.scrollTo(0, 0)")
            page.wait_for_timeout(500)
            png = page.screenshot(type="png")
            band = blank_top(png) / SCALE
            if 30 <= band < VIEW_H * 0.6:
                # Start below the empty band so the page's own header sits at the top.
                png = page.screenshot(type="png", full_page=True,
                                      clip={"x": 0, "y": band, "width": VIEW_W, "height": VIEW_H})
            return png
        finally:
            ctx.close()


def capture_beats(items: list[dict], images_dir: Path, base_time: datetime, log: Log,
                  shooter_factory=Screenshotter, save_failed: bool = True,
                  shot_cfg: dict | None = None, skip: Callable[[], bool] = lambda: False) -> list[str]:
    """items: [{order, video, beat, label, url, fallbacks?: [{url, label}]}] in final order.

    Tries each beat's url, then its fallbacks, until one gives a usable screenshot. Sets on each
    item: used_url / used_label (what was captured) and problem (why the first choice failed, or
    why every source failed). Returns the saved file names. Once skip() is true, no more pages are
    opened: the beats left get a placeholder until the owner's own screenshots replace them.
    """
    cfg = shot_cfg or {}
    top_strip = int(cfg.get("top_strip_px", TOP))
    quality = int(cfg.get("jpeg_quality", 88))
    cache: dict[str, Image.Image | Exception] = {}
    names: list[str] = []
    with shooter_factory() as shooter:
        def shot(url: str):
            if url not in cache:
                if skip():
                    return Blocked(OWN_SHOTS)
                try:
                    try:
                        png = shooter.capture(url, shot_cfg=cfg)
                    except TypeError:
                        png = shooter.capture(url)
                    cache[url] = compose(png, top_strip=top_strip)
                    log(f"Captured {url[:80]}")
                except Exception as e:  # Blocked or a load error: try the next source
                    cache[url] = e
                    log(f"Skipped {url[:80]}: {str(e)[:120]}")
            return cache[url]

        for it in items:
            name = f"{it['order']:02d}-video{it['video']:02d}-beat{it['beat']}-{slug(it['label'])}.jpg"
            tries = [{"url": it["url"], "label": it["label"]}] + [
                f for f in it.get("fallbacks") or [] if f.get("url") and f["url"] != it["url"]]
            first_problem, img = None, None
            for t in tries:
                got = shot(t["url"])
                if isinstance(got, Exception):
                    first_problem = first_problem or str(got)[:160]
                    continue
                img = got
                it["used_url"], it["used_label"] = t["url"], t.get("label") or it["label"]
                break
            if img is None:
                it["used_url"], it["used_label"] = it["url"], it["label"]
                it["failed"] = True
                it["problem"] = first_problem
                if not save_failed:   # keep whatever image is there now
                    names.append(name)
                    continue
                img = placeholder(it["url"], first_problem or "unknown error")
            it["problem"] = first_problem
            save_jpeg(img, images_dir / name, base_time + timedelta(minutes=it["order"]), quality=quality)
            names.append(name)
    return names
