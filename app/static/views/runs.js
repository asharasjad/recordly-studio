import { api, clearImageCache, esc, fetchAuthedImage } from "../api.js";
import { openPlannerDrawer } from "./planner.js";

let activeSubtab = "runs"; // "runs" | "packs"
let selectedRunId = null;
let selectedPackDate = null;
let selectedVideoNum = null;
let selectedBeatIdx = 0;
let loadedPack = null;

const PHASE_PILL = {
  queued: "warn",
  researching: "accent",
  storyReview: "accent",
  scripting: "accent",
  capturing: "warn",
  finalReview: "ok",
  ready: "ok",
  failed: "err",
};

function buildCommandPreview(req) {
  let c =
    req.channel === "vc"
      ? `/recordly-pack channel=vc funding=${req.funding} exits=${req.exits} growth=${req.growth} playbooks=${req.playbooks}`
      : `/recordly-pack top=${req.top} hacks=${req.hacks} repos=${req.repos} models=${req.models} workstation=${req.workstation}`;
  const f = (req.focus || "").trim().replaceAll('"', "'");
  if (f) c += ` focus="${f}"`;
  return c;
}

function openNewRunDrawer(ctx, seed = null) {
  const news = ctx.state.brain?.news || {};
  const ch = seed?.channel || "ai";
  const runner = news.default_runner || "laptop";
  const ai = news.ai_split || { top: 5, hacks: 7, repos: 7, models: 0, workstation: 5 };
  const vc = news.vc_split || { funding: 6, exits: 3, growth: 7, playbooks: 5 };
  const presets = news.focus_presets || [];

  const html = `
    <div class="stack-md">
      <div class="row-between">
        <div>
          <h2 style="margin:0;font-size:18px;font-weight:700;">Start a news run</h2>
          <div class="faint" style="font-size:12px;">Queues a job for Claude Code on your laptop or server.</div>
        </div>
        <button class="icon-btn" type="button" id="drawer-close" aria-label="Close">
          <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M5 5l10 10M15 5L5 15"/></svg>
        </button>
      </div>

      <form id="new-run-form" class="stack-md">
        <div class="grid-2">
          <label class="field">
            <span>Channel</span>
            <select name="channel" id="nr-channel">
              <option value="ai" ${ch === "ai" ? "selected" : ""}>@asharasjad (AI &amp; tech)</option>
              <option value="vc" ${ch === "vc" ? "selected" : ""}>@ashar.vc (Startups &amp; VC)</option>
            </select>
          </label>
          <label class="field">
            <span>Runner</span>
            <select name="runner">
              <option value="laptop" ${runner === "laptop" ? "selected" : ""}>Laptop (live X search)</option>
              <option value="server" ${runner === "server" ? "selected" : ""}>Server (public feed)</option>
            </select>
          </label>
        </div>

        <div id="nr-ai-split" class="${ch === "vc" ? "hidden" : ""}">
          <div class="faint" style="font-size:12px;margin-bottom:6px;font-weight:600;">@asharasjad category split</div>
          <div class="grid-3">
            <label class="field"><span>Top</span><input type="number" name="top" min="0" max="12" value="${ai.top}" /></label>
            <label class="field"><span>Hacks</span><input type="number" name="hacks" min="0" max="12" value="${ai.hacks}" /></label>
            <label class="field"><span>Repos</span><input type="number" name="repos" min="0" max="12" value="${ai.repos}" /></label>
            <label class="field"><span>Models</span><input type="number" name="models" min="0" max="12" value="${ai.models}" /></label>
            <label class="field"><span>Workstation</span><input type="number" name="workstation" min="0" max="12" value="${ai.workstation}" /></label>
          </div>
        </div>

        <div id="nr-vc-split" class="${ch === "vc" ? "" : "hidden"}">
          <div class="faint" style="font-size:12px;margin-bottom:6px;font-weight:600;">@ashar.vc category split</div>
          <div class="grid-2">
            <label class="field"><span>Funding</span><input type="number" name="funding" min="0" max="12" value="${vc.funding}" /></label>
            <label class="field"><span>Exits</span><input type="number" name="exits" min="0" max="12" value="${vc.exits}" /></label>
            <label class="field"><span>Growth</span><input type="number" name="growth" min="0" max="12" value="${vc.growth}" /></label>
            <label class="field"><span>Playbooks</span><input type="number" name="playbooks" min="0" max="12" value="${vc.playbooks}" /></label>
          </div>
        </div>

        <label class="field">
          <span>Focus (optional)</span>
          <input type="text" name="focus" id="nr-focus" maxlength="300" placeholder="Steer today's search toward a theme…" value="${esc(seed?.focus || "")}" />
        </label>

        ${
          presets.length
            ? `<div class="chip-list">
                ${presets.map((p) => `<button type="button" class="btn btn-ghost btn-sm" data-preset="${esc(p)}">${esc(p)}</button>`).join("")}
              </div>`
            : ""
        }

        <div class="panel" style="padding:10px 12px;">
          <div class="row-between" style="margin-bottom:4px;">
            <span class="faint" style="font-size:11.5px;font-weight:600;">Claude Code command</span>
            <button type="button" class="btn btn-ghost btn-sm" id="nr-copy">Copy</button>
          </div>
          <code id="nr-cmd" style="font-size:12px;word-break:break-all;"></code>
        </div>

        <div class="row-end">
          <button class="btn btn-ghost" type="button" id="nr-cancel">Cancel</button>
          <button class="btn btn-primary" type="submit">Queue run</button>
        </div>
      </form>
    </div>
  `;

  ctx.openDrawer(html, (drawer) => {
    const form = drawer.querySelector("#new-run-form");
    const cmdEl = drawer.querySelector("#nr-cmd");
    const chSel = drawer.querySelector("#nr-channel");

    const readPayload = () => {
      const fd = new FormData(form);
      return {
        channel: fd.get("channel"),
        runner: fd.get("runner"),
        top: Number(fd.get("top") || 0),
        hacks: Number(fd.get("hacks") || 0),
        repos: Number(fd.get("repos") || 0),
        models: Number(fd.get("models") || 0),
        workstation: Number(fd.get("workstation") || 0),
        funding: Number(fd.get("funding") || 0),
        exits: Number(fd.get("exits") || 0),
        growth: Number(fd.get("growth") || 0),
        playbooks: Number(fd.get("playbooks") || 0),
        focus: String(fd.get("focus") || "").trim(),
      };
    };

    const syncPreview = () => {
      const p = readPayload();
      drawer.querySelector("#nr-ai-split").classList.toggle("hidden", p.channel === "vc");
      drawer.querySelector("#nr-vc-split").classList.toggle("hidden", p.channel !== "vc");
      cmdEl.textContent = buildCommandPreview(p);
    };

    form.addEventListener("input", syncPreview);
    chSel.addEventListener("change", syncPreview);
    syncPreview();

    drawer.querySelectorAll("[data-preset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        drawer.querySelector("#nr-focus").value = btn.dataset.preset;
        syncPreview();
      });
    });

    drawer.querySelector("#nr-copy")?.addEventListener("click", async () => {
      await navigator.clipboard.writeText(cmdEl.textContent);
      ctx.toast("Copied command", "ok");
    });

    drawer.querySelector("#drawer-close")?.addEventListener("click", ctx.closeDrawer);
    drawer.querySelector("#nr-cancel")?.addEventListener("click", ctx.closeDrawer);

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const run = await api("POST", "/api/runs", readPayload());
        selectedRunId = run.id;
        ctx.closeDrawer();
        ctx.toast(`Queued run ${run.id}`, "ok");
        await ctx.refreshRuns();
        ctx.render();
      } catch (err) {
        ctx.toast(err.message, "err");
      }
    });
  });
}

async function loadPackData(date, ctx) {
  if (!date) return null;
  try {
    loadedPack = await api("GET", `/api/packs/${encodeURIComponent(date)}`);
    if (loadedPack?.videos?.length) {
      if (!loadedPack.videos.some((v) => v.number === selectedVideoNum)) {
        selectedVideoNum = loadedPack.videos[0].number;
        selectedBeatIdx = 0;
      }
    }
    return loadedPack;
  } catch (e) {
    ctx.toast(e.message, "err");
    return null;
  }
}

export function renderRuns(container, ctx) {
  if (ctx.state.pendingRunSeed) {
    const seed = ctx.state.pendingRunSeed;
    ctx.state.pendingRunSeed = null;
    setTimeout(() => openNewRunDrawer(ctx, seed), 0);
  }

  const runs = ctx.state.runs || [];
  const packs = ctx.state.packs || [];
  if (!selectedRunId && runs.length) selectedRunId = runs[0].id;
  if (!selectedPackDate && packs.length) selectedPackDate = packs[0];

  container.innerHTML = `
    <div class="page-head">
      <div>
        <h1 class="page-title">Runs &amp; Packs</h1>
        <p class="page-sub">Trigger research on your laptop or server, review stories, edit 4-beat scripts, and inspect screenshots.</p>
      </div>
      <div class="page-actions">
        <div class="tabs">
          <button class="tab ${activeSubtab === "runs" ? "active" : ""}" data-sub="runs" type="button">Runs (${runs.length})</button>
          <button class="tab ${activeSubtab === "packs" ? "active" : ""}" data-sub="packs" type="button">Day Packs (${packs.length})</button>
        </div>
        <button class="btn btn-secondary" type="button" id="runs-refresh">Refresh</button>
        <button class="btn btn-primary" type="button" id="runs-start">New news run</button>
      </div>
    </div>

    <div id="runs-body"></div>
  `;

  container.querySelector("#runs-start")?.addEventListener("click", () => openNewRunDrawer(ctx));
  container.querySelector("#runs-refresh")?.addEventListener("click", async () => {
    await ctx.refreshRuns();
    if (activeSubtab === "packs" && selectedPackDate) await loadPackData(selectedPackDate, ctx);
    ctx.render();
  });
  container.querySelectorAll("[data-sub]").forEach((b) => {
    b.addEventListener("click", async () => {
      activeSubtab = b.dataset.sub;
      if (activeSubtab === "packs" && selectedPackDate && (!loadedPack || loadedPack.date !== selectedPackDate)) {
        await loadPackData(selectedPackDate, ctx);
      }
      renderRuns(container, ctx);
    });
  });

  const body = container.querySelector("#runs-body");
  if (activeSubtab === "runs") renderRunsList(body, ctx, runs);
  else renderPacksView(body, ctx, packs);
}

function renderRunsList(el, ctx, runs) {
  if (!runs.length) {
    el.innerHTML = `
      <div class="empty">
        <h3>No runs yet</h3>
        <p>Start a news run to send a research job to Claude Code on your laptop or server.</p>
      </div>
    `;
    return;
  }

  const current = runs.find((r) => r.id === selectedRunId) || runs[0];
  const ch = current.request?.channel === "vc" ? "@ashar.vc" : "@asharasjad";
  const chAccent = current.request?.channel === "vc" ? "vc" : "ai";

  el.innerHTML = `
    <div class="split-main">
      <div class="panel" style="padding:0;overflow:hidden;">
        ${runs
          .map((r) => {
            const isVc = r.request?.channel === "vc";
            return `
              <div class="run-item ${r.id === current.id ? "active" : ""}" data-run-id="${esc(r.id)}">
                <div class="row-between">
                  <div class="row" style="gap:8px;">
                    <span class="ch-dot ${isVc ? "vc" : "ai"}"></span>
                    <strong>${isVc ? "@ashar.vc" : "@asharasjad"}</strong>
                    <span class="mono faint" style="font-size:11.5px;">${esc(r.id)}</span>
                  </div>
                  <span class="pill ${PHASE_PILL[r.phase] || ""}">${esc(r.phase)}</span>
                </div>
                <div class="row-between" style="margin-top:5px;font-size:12px;color:var(--ink-2);">
                  <span>${esc(r.step || "")}</span>
                  <span class="mono faint">${esc(r.request?.runner || "server")} · ${esc((r.started_at || "").slice(0, 16).replace("T", " "))}</span>
                </div>
              </div>
            `;
          })
          .join("")}
      </div>

      <div class="panel stack-md">
        <div class="row-between">
          <div>
            <div class="row" style="gap:8px;">
              <span class="ch-dot ${chAccent}"></span>
              <h3 class="panel-title">${ch} · <span class="mono">${esc(current.id)}</span></h3>
            </div>
            <p class="panel-sub">Runner: ${esc(current.request?.runner || "server")} · Trigger: ${esc(current.trigger || "app")}</p>
          </div>
          <span class="pill ${PHASE_PILL[current.phase] || ""}">${esc(current.phase)}</span>
        </div>

        <div class="meter-bar">
          <div class="meter-fill ${current.phase === "failed" ? "err" : "ok"}" style="width:${Math.round((current.progress || 0) * 100)}%"></div>
        </div>
        <div style="font-size:13px;">${esc(current.step)}</div>
        ${current.error ? `<div class="error-inline">${esc(current.error)}</div>` : ""}

        <div class="row-wrap">
          ${current.pack_date ? `<button class="btn btn-secondary btn-sm" type="button" id="open-run-pack">Inspect pack ${esc(current.pack_date)}</button>` : ""}
          ${current.phase === "finalReview" ? `<button class="btn btn-primary btn-sm" type="button" id="approve-pack-btn">Approve pack</button>` : ""}
        </div>

        <div>
          <div class="faint" style="font-size:11.5px;font-weight:600;margin-bottom:6px;">Run log</div>
          <div class="log-box">${(current.log || []).length ? current.log.map((l) => `<div>${esc(l)}</div>`).join("") : "No log lines yet."}</div>
        </div>
      </div>
    </div>
  `;

  el.querySelectorAll("[data-run-id]").forEach((row) => {
    row.addEventListener("click", () => {
      selectedRunId = row.dataset.runId;
      renderRunsList(el, ctx, runs);
    });
  });

  el.querySelector("#open-run-pack")?.addEventListener("click", async () => {
    selectedPackDate = current.pack_date;
    activeSubtab = "packs";
    await loadPackData(selectedPackDate, ctx);
    ctx.render();
  });

  el.querySelector("#approve-pack-btn")?.addEventListener("click", async () => {
    try {
      await api("POST", `/api/runs/${current.id}/approve-pack`);
      ctx.toast("Pack approved and ready for iPhone", "ok");
      await ctx.refreshRuns();
      ctx.render();
    } catch (err) {
      ctx.toast(err.message, "err");
    }
  });
}

function renderPacksView(el, ctx, packs) {
  if (!packs.length) {
    el.innerHTML = `<div class="empty"><h3>No Day Packs on server</h3><p>Completed research and script runs appear here.</p></div>`;
    return;
  }

  if (!loadedPack || loadedPack.date !== selectedPackDate) {
    el.innerHTML = `<div class="empty"><h3>Loading pack ${esc(selectedPackDate)}…</h3></div>`;
    loadPackData(selectedPackDate, ctx).then(() => {
      if (activeSubtab === "packs") renderPacksView(el, ctx, packs);
    });
    return;
  }

  const videos = loadedPack.videos || [];
  const video = videos.find((v) => v.number === selectedVideoNum) || videos[0];
  const beats = video?.beats || [];
  if (selectedBeatIdx >= beats.length) selectedBeatIdx = 0;
  const activeBeat = beats[selectedBeatIdx] || null;
  const isVc = loadedPack.channel === "vc" || loadedPack.date.endsWith("-vc");

  el.innerHTML = `
    <div class="row-between" style="margin-bottom:14px;flex-wrap:wrap;">
      <div class="row">
        <select id="pack-select" style="width:auto;min-width:190px;">
          ${packs.map((d) => `<option value="${esc(d)}" ${d === selectedPackDate ? "selected" : ""}>${esc(d)}</option>`).join("")}
        </select>
        <span class="pill">${isVc ? "@ashar.vc" : "@asharasjad"} · ${videos.length} stories</span>
      </div>
      ${
        video
          ? `<div class="row">
              <button class="btn btn-ghost btn-sm" type="button" id="pack-send-planner">Send to Planner</button>
              <button class="btn btn-secondary btn-sm" type="button" id="pack-test-video">Open in Test Bench</button>
              <button class="btn btn-primary btn-sm" type="button" id="pack-save-edits">Save script edits</button>
            </div>`
          : ""
      }
    </div>

    <div style="display:grid;grid-template-columns:250px minmax(0,1fr) 280px;gap:16px;align-items:start;">
      <div class="panel" style="padding:0;overflow:hidden;max-height:72vh;overflow-y:auto;">
        ${videos
          .map(
            (v) => `
          <div class="run-item ${video && v.number === video.number ? "active" : ""}" data-vnum="${v.number}">
            <div class="row-between">
              <span class="mono faint" style="font-size:11px;">#${v.number} · ${esc(v.category || "")}</span>
              ${v.approved === false ? `<span class="pill">Dropped</span>` : ""}
            </div>
            <div style="font-weight:600;font-size:12.5px;margin-top:3px;line-height:1.35;">${esc(v.title)}</div>
          </div>
        `,
          )
          .join("")}
      </div>

      ${
        video
          ? `<div class="panel stack-md">
              <div class="grid-2">
                <label class="field">
                  <span>Opener</span>
                  <input type="text" id="edit-opener" value="${esc(video.opener || "")}" />
                </label>
                <label class="field">
                  <span>Hook</span>
                  <input type="text" id="edit-hook" value="${esc(video.hook || "")}" />
                </label>
              </div>

              ${
                beats.length
                  ? `<div class="stack-sm">
                      ${beats
                        .map(
                          (b, idx) => `
                        <div class="beat-card ${idx === selectedBeatIdx ? "selected" : ""}" data-beat-idx="${idx}">
                          <div class="row-between" style="margin-bottom:6px;">
                            <strong style="font-size:12.5px;">Beat ${b.n}</strong>
                            <span class="mono faint" style="font-size:11px;">${(b.say || "").trim().split(/\s+/).filter(Boolean).length} words · ${esc(b.source_label || "")}</span>
                          </div>
                          <textarea rows="3" data-beat-say="${idx}">${esc(b.say || "")}</textarea>
                          <div class="row-between" style="margin-top:6px;">
                            <span class="mono faint" style="font-size:11px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:75%;">${esc(b.source_url || "")}</span>
                            <button class="btn btn-ghost btn-sm" type="button" data-recapture-beat="${b.n}">Recapture</button>
                          </div>
                        </div>
                      `,
                        )
                        .join("")}
                    </div>`
                  : `<div class="empty"><h3>Story not scripted yet</h3><p>${esc(video.research?.summary || "")}</p></div>`
              }

              <label class="field">
                <span>Caption</span>
                <textarea rows="2" id="edit-caption">${esc(video.caption || "")}</textarea>
              </label>
            </div>

            <div class="stack-md" style="position:sticky;top:20px;">
              <div class="phone-frame" id="pack-phone">
                <div class="phone-placeholder">No screenshot yet</div>
                <div class="phone-overlay">
                  ${video.opener ? `<div class="phone-opener">${esc(video.opener)}</div>` : ""}
                  ${video.hook ? `<div class="phone-hook">${esc(video.hook)}</div>` : ""}
                </div>
              </div>
              <div class="panel stack-sm" style="padding:12px 14px;">
                <div class="faint" style="font-size:11.5px;font-weight:600;">Swap beat ${activeBeat?.n ?? 1} screenshot URL</div>
                <input type="url" id="swap-url" placeholder="https://x.com/… or article URL" value="${esc(activeBeat?.source_url || "")}" />
                <button class="btn btn-secondary btn-sm btn-block" type="button" id="swap-btn" ${!activeBeat ? "disabled" : ""}>Swap &amp; capture</button>
              </div>
            </div>`
          : `<div></div><div></div>`
      }
    </div>
  `;

  // Load beat screenshot image with Bearer auth
  if (activeBeat?.image) {
    const imgPath = `/api/packs/${encodeURIComponent(loadedPack.date)}/${activeBeat.image}`;
    fetchAuthedImage(imgPath)
      .then((blobUrl) => {
        const frame = el.querySelector("#pack-phone");
        if (!frame) return;
        const placeholder = frame.querySelector(".phone-placeholder");
        if (placeholder) {
          const img = document.createElement("img");
          img.src = blobUrl;
          img.alt = `Beat ${activeBeat.n}`;
          placeholder.replaceWith(img);
        }
      })
      .catch(() => {});
  }

  el.querySelector("#pack-select")?.addEventListener("change", async (e) => {
    selectedPackDate = e.target.value;
    loadedPack = null;
    await loadPackData(selectedPackDate, ctx);
    renderPacksView(el, ctx, packs);
  });

  el.querySelectorAll("[data-vnum]").forEach((row) => {
    row.addEventListener("click", () => {
      selectedVideoNum = Number(row.dataset.vnum);
      selectedBeatIdx = 0;
      renderPacksView(el, ctx, packs);
    });
  });

  el.querySelectorAll("[data-beat-idx]").forEach((card) => {
    card.addEventListener("click", (e) => {
      if (e.target.tagName === "TEXTAREA" || e.target.tagName === "BUTTON") return;
      selectedBeatIdx = Number(card.dataset.beatIdx);
      renderPacksView(el, ctx, packs);
    });
  });

  el.querySelector("#pack-save-edits")?.addEventListener("click", async () => {
    if (!video) return;
    video.opener = el.querySelector("#edit-opener").value.trim();
    video.hook = el.querySelector("#edit-hook").value.trim();
    video.caption = el.querySelector("#edit-caption").value.trim();
    el.querySelectorAll("[data-beat-say]").forEach((ta) => {
      const i = Number(ta.dataset.beatSay);
      if (video.beats[i]) video.beats[i].say = ta.value.trim();
    });
    try {
      await api("PUT", `/api/packs/${encodeURIComponent(loadedPack.date)}`, loadedPack);
      ctx.toast("Pack script saved", "ok");
    } catch (err) {
      ctx.toast(err.message, "err");
    }
  });

  el.querySelectorAll("[data-recapture-beat]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const beatNum = Number(btn.dataset.recaptureBeat);
      try {
        const res = await api("POST", `/api/packs/${encodeURIComponent(loadedPack.date)}/recapture`, {
          video: video.number,
          beat: beatNum,
        });
        ctx.toast(`Recapture queued (${res.via})`, "ok");
      } catch (err) {
        ctx.toast(err.message, "err");
      }
    });
  });

  el.querySelector("#swap-btn")?.addEventListener("click", async () => {
    if (!activeBeat) return;
    const url = el.querySelector("#swap-url").value.trim();
    if (!url) return;
    try {
      const res = await api("POST", `/api/cc/packs/${encodeURIComponent(loadedPack.date)}/swap`, {
        video: video.number,
        beat: activeBeat.n,
        url,
        label: activeBeat.source_label || "",
      });
      if (!res.ok) throw new Error(res.problem || "Swap failed");
      clearImageCache(`/api/packs/${encodeURIComponent(loadedPack.date)}/${activeBeat.image}`);
      await loadPackData(loadedPack.date, ctx);
      ctx.toast("Screenshot swapped", "ok");
      renderPacksView(el, ctx, packs);
    } catch (err) {
      ctx.toast(err.message, "err");
    }
  });

  el.querySelector("#pack-send-planner")?.addEventListener("click", () => {
    openPlannerDrawer(ctx, null, {
      channel: isVc ? "shortform_vc" : "shortform_ai",
      title: video.title,
      hook: video.hook,
      stage: "scripting",
      format: isVc ? video.category : "4-beat reel",
      notes: video.research?.summary || "",
      script_notes: (video.beats || []).map((b) => `Beat ${b.n}: ${b.say}`).join("\n\n"),
      links: [video.link, ...(video.beats || []).map((b) => b.source_url)].filter(Boolean),
      pack_ref: `${loadedPack.date}#${video.number}`,
    });
  });

  el.querySelector("#pack-test-video")?.addEventListener("click", () => {
    ctx.state.testBenchSeed = {
      channel: isVc ? "vc" : "ai",
      hook: video.hook || "",
      opener: video.opener || "BREAKING",
      caption: video.caption || "",
      link: video.link || "",
      cta: video.cta || "",
      beats: (video.beats || []).map((b) => ({
        say: b.say || "",
        source_url: b.source_url || "",
        source_label: b.source_label || "",
      })),
    };
    location.hash = "#testbench";
  });
}
