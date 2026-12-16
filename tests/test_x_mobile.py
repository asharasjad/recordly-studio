"""Offline browser regression tests for the approved mobile X view."""
from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.sync_api")
LAYOUT = (Path(__file__).resolve().parents[1] / "app/x_mobile.js").read_text()
FIXTURE = """<article>
<div><div data-testid="UserAvatar-Container-test">Author @test</div></div>
<div><div data-testid="tweetText">A sample post.</div></div>
<div><time datetime="2026-12-10T19:32:00Z">7:32 PM</time></div>
<div><a>Read 12 replies</a></div></article>"""


def test_mobile_render():
    with pw.sync_playwright() as api:
        if not Path(api.chromium.executable_path).exists():
            pytest.skip("Chromium is required for this browser test")
        with api.chromium.launch() as browser:
            page = browser.new_page(viewport={"width": 440, "height": 894}, device_scale_factor=3)
            def render(source):
                page.goto("about:blank")
                page.set_content(source)
                return page.evaluate(LAYOUT)

            assert render(FIXTURE)
            assert page.locator("#mobile .body").inner_text() == "A sample post."
            assert page.locator("#mobile .action").count() == 5
            assert page.locator("#mobile .top").inner_text().startswith("Post")
            assert not render(FIXTURE.replace("A sample post.", "Line<br>" * 120))
            assert not render(FIXTURE.replace("A sample post.", "<a>Copy link to post</a>"))
            assert not render(FIXTURE.replace("UserAvatar-Container", "missing"))
            page.set_viewport_size({"width": 980, "height": 894})
            assert not render(FIXTURE)
