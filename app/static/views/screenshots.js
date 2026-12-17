import { api, esc } from "../api.js";

let lastTestResult = null;
let testUrl = "https://github.com/fastapi/fastapi";
let testOpener = "GITHUB REPO ALERT!!!";
let testHook = "FASTAPI JUST SHIPPED A CLEANER WAY TO BUILD AI TOOLS";
let capturing = false;

export function renderScreenshots(container, ctx) {
  const brain = ctx.state.brain;
  if (!brain) {
    container.innerHTML = `<div class="empty"><h3>Loading Screenshot Lab…</h3></div>`;
    return;
  }
  const s = brain.screenshots;

  container.innerHTML = `
    <div class="page-head">
      <div>
        <h1 class="page-title">Screenshot Lab</h1>
        <p class="page-sub">Configure 1320×2868 phone captures, X mobile embed styling, and live-test any URL before it hits a pack.</p>
      </div>
      <div class="page-actions">
        <button class="btn btn-ghost" type="button" id="shot-reset">Reset defaults</button>
        <button class="btn btn-primary" type="button" id="shot-save">Save Screenshot settings</button>
      </div>
    </div>

    <div class="split-main">
      <div class="stack-md">
        <div class="panel stack-md">
          <div class="panel-head">
            <div>
              <h2 class="panel-title">Live capture tester</h2>
              <p class="panel-sub">Runs the real Playwright capture pipeline and composites the phone canvas.</p>
            </div>
          </div>

          <div class="row">
            <input type="url" id="st-url" placeholder="https://x.com/.../status/... or any article/GitHub URL" value="${esc(testUrl)}" />
            <button class="btn btn-primary" type="button" id="st-run" ${capturing ? "disabled" : ""}>
              ${capturing ? "Capturing…" : "Capture preview"}
            </button>
          </div>

          <div class="grid-2">
            <label class="field">
              <span>Overlay opener (preview only)</span>
              <input type="text" id="st-opener" value="${esc(testOpener)}" />
            </label>
            <label class="field">
              <span>Overlay hook (preview only)</span>
              <input type="text" id="st-hook" value="${esc(testHook)}" />
            </label>
          </div>

          ${
            lastTestResult
              ? lastTestResult.ok
                ? `<div class="row-wrap" style="font-size:12px;">
                    <span class="pill ok">Captured</span>
                    <span class="pill mono num">${lastTestResult.width}×${lastTestResult.height}</span>
                    <span class="pill mono num">${Math.round(lastTestResult.bytes / 1024)} KB</span>
                    <span class="pill mono num">${lastTestResult.elapsed_ms} ms</span>
                    <span class="pill">${lastTestResult.is_x ? "X mobile embed" : "Web page"}</span>
                  </div>`
                : `<div class="error-inline">
                    <strong>${lastTestResult.blocked ? "Blocked by page:" : "Capture failed:"}</strong> ${esc(lastTestResult.error)}
                  </div>`
              : `<div class="faint" style="font-size:12.5px;">Paste any X status link, GitHub repo, or article URL and hit Capture preview to verify how it frames on iPhone.</div>`
          }
        </div>

        <div class="panel stack-md">
          <div class="panel-head">
            <div>
              <h2 class="panel-title">Capture &amp; framing parameters</h2>
              <p class="panel-sub">Controls how screenshots are composed for Recordly's green-screen canvas.</p>
            </div>
          </div>

          <div class="grid-3">
            <label class="field">
              <span>Top strip (px)</span>
              <input type="number" id="ss-top" min="0" max="600" value="${s.top_strip_px}" />
            </label>
            <label class="field">
              <span>JPEG quality</span>
              <input type="number" id="ss-qual" min="50" max="100" value="${s.jpeg_quality}" />
            </label>
            <label class="field">
              <span>X embed theme</span>
              <select id="ss-theme">
                <option value="dark" ${s.x_theme === "dark" ? "selected" : ""}>Dark (X black)</option>
                <option value="light" ${s.x_theme === "light" ? "selected" : ""}>Light</option>
              </select>
            </label>
          </div>

          <div>
            <label class="toggle-row">
              <span>Render X links via mobile dark embed (app/x_mobile.js)</span>
              <input type="checkbox" id="ss-xembed" ${s.prefer_x_embed ? "checked" : ""} />
            </label>
            <label class="toggle-row">
              <span>Auto-decline cookie banners in English &amp; EU languages</span>
              <input type="checkbox" id="ss-cookies" ${s.decline_cookies ? "checked" : ""} />
            </label>
            <label class="toggle-row">
              <span>Hide pinned ad choices, newsletter, and app-download notices</span>
              <input type="checkbox" id="ss-notices" ${s.hide_notices ? "checked" : ""} />
            </label>
          </div>

          <div class="grid-2">
            <label class="field">
              <span>Extra blocked domains (one per line)</span>
              <textarea id="ss-domains" rows="3" placeholder="example-paywall.com">${esc((s.extra_blocked_domains || []).join("\n"))}</textarea>
            </label>
            <label class="field">
              <span>Extra cookie-decline CSS selectors</span>
              <textarea id="ss-sels" rows="3" placeholder=".custom-cookie-reject">${esc((s.extra_decline_selectors || []).join("\n"))}</textarea>
            </label>
          </div>
        </div>
      </div>

      <div class="stack-md" style="position:sticky;top:20px;">
        <div class="phone-frame">
          ${
            lastTestResult?.ok && lastTestResult.image_data_url
              ? `<img src="${lastTestResult.image_data_url}" alt="Live screenshot preview" />`
              : `<div class="phone-placeholder">
                  <svg width="28" height="28" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.3"><rect x="6" y="2.5" width="8" height="15" rx="1.8"/><path d="M9 15h2"/></svg>
                  <span>9:16 iPhone frame<br/>1320 × 2868</span>
                </div>`
          }
          <div class="phone-overlay">
            ${testOpener ? `<div class="phone-opener" id="pv-opener">${esc(testOpener)}</div>` : ""}
            ${testHook ? `<div class="phone-hook" id="pv-hook">${esc(testHook)}</div>` : ""}
          </div>
        </div>
        <div class="faint" style="text-align:center;font-size:12px;">
          Top strip (${s.top_strip_px}px) reserves room for your opener and hook banner.
        </div>
      </div>
    </div>
  `;

  container.querySelector("#st-opener")?.addEventListener("input", (e) => {
    testOpener = e.target.value;
    const el = container.querySelector("#pv-opener");
    if (el) el.textContent = testOpener;
  });

  container.querySelector("#st-hook")?.addEventListener("input", (e) => {
    testHook = e.target.value;
    const el = container.querySelector("#pv-hook");
    if (el) el.textContent = testHook;
  });

  container.querySelector("#st-run")?.addEventListener("click", async () => {
    testUrl = container.querySelector("#st-url").value.trim();
    if (!testUrl) return;
    capturing = true;
    renderScreenshots(container, ctx);
    try {
      lastTestResult = await api("POST", "/api/brain/test-screenshot", {
        url: testUrl,
        screenshots_override: {
          top_strip_px: Number(container.querySelector("#ss-top")?.value ?? s.top_strip_px),
          jpeg_quality: Number(container.querySelector("#ss-qual")?.value ?? s.jpeg_quality),
        },
      });
    } catch (err) {
      lastTestResult = { ok: false, error: err.message };
    } finally {
      capturing = false;
      renderScreenshots(container, ctx);
    }
  });

  container.querySelector("#shot-save")?.addEventListener("click", async () => {
    const patch = {
      screenshots: {
        ...s,
        top_strip_px: Number(container.querySelector("#ss-top").value || 186),
        jpeg_quality: Number(container.querySelector("#ss-qual").value || 88),
        x_theme: container.querySelector("#ss-theme").value,
        prefer_x_embed: container.querySelector("#ss-xembed").checked,
        decline_cookies: container.querySelector("#ss-cookies").checked,
        hide_notices: container.querySelector("#ss-notices").checked,
        extra_blocked_domains: container
          .querySelector("#ss-domains")
          .value.split(/\r?\n/)
          .map((x) => x.trim())
          .filter(Boolean),
        extra_decline_selectors: container
          .querySelector("#ss-sels")
          .value.split(/\r?\n/)
          .map((x) => x.trim())
          .filter(Boolean),
      },
    };
    try {
      const res = await api("PUT", "/api/brain", patch);
      ctx.state.brain = res.brain;
      ctx.toast("Screenshot settings saved", "ok");
      renderScreenshots(container, ctx);
    } catch (err) {
      ctx.toast(err.message, "err");
    }
  });

  container.querySelector("#shot-reset")?.addEventListener("click", async () => {
    try {
      const res = await api("POST", "/api/brain/reset/screenshots");
      ctx.state.brain = res.brain;
      ctx.toast("Screenshot settings reset", "ok");
      renderScreenshots(container, ctx);
    } catch (err) {
      ctx.toast(err.message, "err");
    }
  });
}
