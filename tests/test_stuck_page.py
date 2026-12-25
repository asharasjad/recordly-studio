"""A page whose own script never stops must not hold up the rest of the pack."""
import http.server
import threading
import time

import pytest

from app import screenshots


def test_a_page_that_never_stops_is_skipped_and_the_next_one_works(monkeypatch):
    pytest.importorskip("playwright")

    class Pages(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            loop = "<script>addEventListener('load',()=>setTimeout(()=>{for(;;);},300))</script>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(("<h1>A normal page</h1>" + "<p>Some words to read here.</p>" * 40
                              + (loop if "stuck" in self.path else "")).encode())

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Pages)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(screenshots, "PAGE_LIMIT", 14)
    try:
        shooter = screenshots.Screenshotter().__enter__()
    except Exception as e:
        pytest.skip(f"no browser here: {e}")
    try:
        t = time.time()
        with pytest.raises(screenshots.Blocked, match="still busy"):
            shooter.capture(base + "/stuck")
        assert time.time() - t < 40
        monkeypatch.setattr(screenshots, "PAGE_LIMIT", 60)
        assert shooter.capture(base + "/fine").startswith(b"\x89PNG")
    finally:
        shooter.__exit__(None, None, None)
        server.shutdown()
