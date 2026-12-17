import { api, esc } from "../api.js";

const probeCache = new Map();
let lastCheckedAt = null;
let checkingAll = false;

async function probeService(svc) {
  const t0 = performance.now();
  const base = svc.self ? location.origin : (svc.url || "").replace(/\/$/, "");
  const path = svc.health_path || "/";
  if (!base) return { status: "unknown", ms: 0, detail: "No URL set" };
  const target = base + path;

  // Same-origin: full JSON health inspection
  if (svc.self || base === location.origin) {
    try {
      const res = await fetch(target, { cache: "no-store", signal: AbortSignal.timeout(5000) });
      const ms = Math.round(performance.now() - t0);
      if (!res.ok) return { status: "down", ms, detail: `HTTP ${res.status}` };
      const data = await res.json().catch(() => null);
      return {
        status: "up",
        ms,
        detail: data?.busy ? "Capturing screenshots" : data?.version || "Healthy",
        meta: data,
      };
    } catch {
      return { status: "down", ms: Math.round(performance.now() - t0), detail: "Unreachable" };
    }
  }

  // Cross-origin over Tailscale: try CORS first for rich JSON, fall back to live no-cors reachability probe
  try {
    const res = await fetch(target, { cache: "no-store", signal: AbortSignal.timeout(5000) });
    const ms = Math.round(performance.now() - t0);
    if (res.ok) {
      const data = await res.json().catch(() => null);
      const parts = [];
      if (data?.automation) parts.push(`automation: ${data.automation}`);
      if (data?.instagramConnected) parts.push("IG connected");
      if (data?.network) parts.push(`net: ${data.network}`);
      return { status: "up", ms, detail: parts.join(" · ") || `HTTP ${res.status}`, meta: data };
    }
    return { status: "warn", ms, detail: `HTTP ${res.status}` };
  } catch {
    try {
      const t1 = performance.now();
      await fetch(target, { mode: "no-cors", cache: "no-store", signal: AbortSignal.timeout(5000) });
      const ms = Math.round(performance.now() - t1);
      return { status: "up", ms, detail: "Reachable over Tailscale" };
    } catch {
      return { status: "down", ms: Math.round(performance.now() - t0), detail: "Unreachable or offline" };
    }
  }
}

async function runAllProbes(services, onDone) {
  checkingAll = true;
  if (onDone) onDone();
  await Promise.all(
    services.map(async (svc) => {
      const res = await probeService(svc);
      probeCache.set(svc.id, res);
    }),
  );
  lastCheckedAt = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  checkingAll = false;
  if (onDone) onDone();
}

function openServicesDrawer(ctx) {
  const services = structuredClone(ctx.state.brain?.services || []);

  const renderForm = (drawer) => {
    drawer.innerHTML = `
      <div class="stack-md">
        <div class="row-between">
          <div>
            <h2 style="margin:0;font-size:18px;font-weight:700;">Configure Content OS services</h2>
            <div class="faint" style="font-size:12px;">Edit URLs or add any tool you want tracked here.</div>
          </div>
          <button class="icon-btn" type="button" id="drawer-close" aria-label="Close">
            <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M5 5l10 10M15 5L5 15"/></svg>
          </button>
        </div>

        <div class="stack-md" id="svc-rows">
          ${services
            .map(
              (s, i) => `
            <div class="panel stack-sm" style="padding:12px 14px;" data-svc-idx="${i}">
              <div class="row-between">
                <strong style="font-size:13px;">${esc(s.name || "New service")}</strong>
                ${!s.self ? `<button class="btn btn-danger btn-sm" type="button" data-del-svc="${i}">Remove</button>` : `<span class="pill">This server</span>`}
              </div>
              <div class="grid-2">
                <label class="field"><span>Name</span><input type="text" data-k="name" value="${esc(s.name)}" /></label>
                <label class="field">
                  <span>Group</span>
                  <select data-k="group">
                    <option value="pipeline" ${s.group === "pipeline" ? "selected" : ""}>Content Pipeline</option>
                    <option value="ops" ${s.group === "ops" ? "selected" : ""}>Infrastructure &amp; Ops</option>
                  </select>
                </label>
              </div>
              <label class="field"><span>Role</span><input type="text" data-k="role" value="${esc(s.role)}" /></label>
              ${
                !s.self
                  ? `<div class="grid-2">
                      <label class="field"><span>URL</span><input type="url" data-k="url" value="${esc(s.url)}" placeholder="https://…" /></label>
                      <label class="field"><span>Health path</span><input type="text" data-k="health_path" value="${esc(s.health_path || "/")}" /></label>
                    </div>`
                  : ""
              }
            </div>
          `,
            )
            .join("")}
        </div>

        <div class="row-between" style="padding-top:8px;border-top:1px solid var(--line);">
          <button class="btn btn-secondary btn-sm" type="button" id="svc-add">Add service</button>
          <div class="row">
            <button class="btn btn-ghost" type="button" id="svc-cancel">Cancel</button>
            <button class="btn btn-primary" type="button" id="svc-save">Save services</button>
          </div>
        </div>
      </div>
    `;

    const syncFromDom = () => {
      drawer.querySelectorAll("[data-svc-idx]").forEach((card) => {
        const idx = Number(card.dataset.svcIdx);
        card.querySelectorAll("[data-k]").forEach((inp) => {
          services[idx][inp.dataset.k] = inp.value.trim();
        });
      });
    };

    drawer.querySelector("#drawer-close")?.addEventListener("click", ctx.closeDrawer);
    drawer.querySelector("#svc-cancel")?.addEventListener("click", ctx.closeDrawer);

    drawer.querySelector("#svc-add")?.addEventListener("click", () => {
      syncFromDom();
      services.push({
        id: "svc_" + Math.random().toString(36).slice(2, 8),
        name: "New service",
        role: "",
        group: "ops",
        url: "https://",
        health_path: "/health",
        self: false,
      });
      renderForm(drawer);
    });

    drawer.querySelectorAll("[data-del-svc]").forEach((btn) => {
      btn.addEventListener("click", () => {
        syncFromDom();
        services.splice(Number(btn.dataset.delSvc), 1);
        renderForm(drawer);
      });
    });

    drawer.querySelector("#svc-save")?.addEventListener("click", async () => {
      syncFromDom();
      try {
        const res = await api("PUT", "/api/brain", { services });
        ctx.state.brain = res.brain;
        probeCache.clear();
        ctx.closeDrawer();
        ctx.toast("Content OS services saved", "ok");
        ctx.render();
      } catch (err) {
        ctx.toast(err.message, "err");
      }
    });
  };

  ctx.openDrawer("", renderForm);
}

export function renderOS(container, ctx) {
  const brain = ctx.state.brain;
  const planner = ctx.state.planner;
  const runs = ctx.state.runs || [];
  const packs = ctx.state.packs || [];
  if (!brain) {
    container.innerHTML = `<div class="empty"><h3>Loading Content OS…</h3></div>`;
    return;
  }

  const services = brain.services || [];
  if (!lastCheckedAt && !checkingAll && services.length) {
    runAllProbes(services, () => {
      if (ctx.state.view === "os") renderOS(container, ctx);
    });
  }

  const pipelineSvcs = services.filter((s) => s.group !== "ops");
  const opsSvcs = services.filter((s) => s.group === "ops");

  const upCount = services.filter((s) => probeCache.get(s.id)?.status === "up").length;
  const downCount = services.filter((s) => probeCache.get(s.id)?.status === "down").length;

  const batchSvc = services.find((s) => s.id === "batch");
  const anal8Svc = services.find((s) => s.id === "anal8icly");

  const renderCard = (svc) => {
    const res = probeCache.get(svc.id);
    const st = res?.status || "checking";
    const pillClass = st === "up" ? "ok" : st === "down" ? "err" : st === "warn" ? "warn" : "";
    const statusText =
      st === "up"
        ? `Online · ${res.ms} ms`
        : st === "down"
          ? "Offline"
          : st === "warn"
            ? `${res.detail} · ${res.ms} ms`
            : "Checking…";
    const openHref = svc.self ? "#runs" : svc.url;
    const isExternal = !svc.self && !!svc.url;

    return `
      <div class="os-card">
        <div class="row-between">
          <div class="row" style="gap:8px;min-width:0;">
            <span class="status-dot ${st === "up" ? "ok" : st === "down" ? "err" : "warn"}"></span>
            <strong style="font-size:14px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(svc.name)}</strong>
          </div>
          <span class="pill ${pillClass} mono num">${esc(statusText)}</span>
        </div>
        <p class="muted" style="margin:6px 0 10px;font-size:12.5px;line-height:1.45;">${esc(svc.role)}</p>
        <div class="row-between" style="margin-top:auto;padding-top:10px;border-top:1px solid var(--line);gap:8px;">
          <span class="mono faint" style="font-size:11px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">
            ${esc(svc.self ? location.host : (svc.url || "").replace(/^https?:\/\//, ""))}
          </span>
          <div class="row" style="gap:6px;flex-shrink:0;">
            <button class="btn btn-ghost btn-sm" type="button" data-probe-id="${esc(svc.id)}">Check</button>
            ${
              openHref
                ? `<a class="btn btn-secondary btn-sm" href="${esc(openHref)}" ${isExternal ? 'target="_blank" rel="noopener noreferrer"' : ""}>
                    ${isExternal ? "Open ↗" : "Runs"}
                  </a>`
                : ""
            }
          </div>
        </div>
      </div>
    `;
  };

  container.innerHTML = `
    <div class="page-head">
      <div>
        <h1 class="page-title">Content OS</h1>
        <p class="page-sub">Live health, pipeline handoffs, and one-click access to every app on your server.</p>
      </div>
      <div class="page-actions">
        ${lastCheckedAt ? `<span class="mono faint" style="font-size:12px;">Checked ${esc(lastCheckedAt)}</span>` : ""}
        <button class="btn btn-ghost" type="button" id="os-edit-svcs">Edit services</button>
        <button class="btn btn-primary" type="button" id="os-refresh" ${checkingAll ? "disabled" : ""}>
          ${checkingAll ? "Checking…" : "Run health checks"}
        </button>
      </div>
    </div>

    <div class="stack-lg">
      <!-- 4-stage pipeline overview -->
      <div class="os-pipeline">
        <a class="os-stage" href="#runs">
          <div class="os-stage-num">01</div>
          <div class="os-stage-title">Research &amp; Scripts</div>
          <div class="os-stage-meta">Recordly Studio · ${packs.length} packs · ${runs.length} runs</div>
        </a>
        <div class="os-stage-arrow" aria-hidden="true">→</div>
        <a class="os-stage" href="#screenshots">
          <div class="os-stage-num">02</div>
          <div class="os-stage-title">Record on iPhone</div>
          <div class="os-stage-meta">Recordly iOS · SDR Rec. 709 · Drive export</div>
        </a>
        <div class="os-stage-arrow" aria-hidden="true">→</div>
        <a class="os-stage" href="${esc(batchSvc?.url || "#")}" target="_blank" rel="noopener noreferrer">
          <div class="os-stage-num">03</div>
          <div class="os-stage-title">Edit &amp; Captions ↗</div>
          <div class="os-stage-meta">Batch Agent · Whisper + ffmpeg</div>
        </a>
        <div class="os-stage-arrow" aria-hidden="true">→</div>
        <a class="os-stage" href="${esc(anal8Svc?.url || "#")}" target="_blank" rel="noopener noreferrer">
          <div class="os-stage-num">04</div>
          <div class="os-stage-title">Publish &amp; AutoDM ↗</div>
          <div class="os-stage-meta">Anal8icly · IG + YT Shorts + Analytics</div>
        </a>
      </div>

      <!-- Summary bar -->
      <div class="row-between" style="flex-wrap:wrap;">
        <div class="row-wrap">
          <span class="pill ok mono num">${upCount} / ${services.length} online</span>
          ${downCount ? `<span class="pill err mono num">${downCount} unreachable</span>` : ""}
          <span class="pill mono num">${runs.filter((r) => ["queued", "researching", "scripting", "capturing"].includes(r.phase)).length} active runs</span>
          <span class="pill mono num">${(planner?.items || []).filter((i) => i.stage !== "published").length} planned items</span>
        </div>
        <div class="row-wrap">
          <a class="btn btn-ghost btn-sm" href="#planner">Open Planner</a>
          <a class="btn btn-ghost btn-sm" href="#testbench">Open Test Bench</a>
        </div>
      </div>

      <!-- Pipeline services -->
      <section class="stack-sm">
        <div class="row-between">
          <h2 class="panel-title">Content Pipeline Services</h2>
          <span class="faint" style="font-size:12px;">Click any app to launch over Tailscale</span>
        </div>
        <div class="os-grid">
          ${pipelineSvcs.map(renderCard).join("")}
        </div>
      </section>

      <!-- Ops services -->
      ${
        opsSvcs.length
          ? `<section class="stack-sm">
              <div class="row-between">
                <h2 class="panel-title">Server &amp; Operations</h2>
                <span class="faint" style="font-size:12px;">Host vmi3790942 · Contabo</span>
              </div>
              <div class="os-grid">
                ${opsSvcs.map(renderCard).join("")}
              </div>
            </section>`
          : ""
      }
    </div>
  `;

  container.querySelector("#os-refresh")?.addEventListener("click", () => {
    runAllProbes(services, () => {
      if (ctx.state.view === "os") renderOS(container, ctx);
    });
  });

  container.querySelector("#os-edit-svcs")?.addEventListener("click", () => openServicesDrawer(ctx));

  container.querySelectorAll("[data-probe-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const svc = services.find((s) => s.id === btn.dataset.probeId);
      if (!svc) return;
      probeCache.delete(svc.id);
      renderOS(container, ctx);
      const res = await probeService(svc);
      probeCache.set(svc.id, res);
      lastCheckedAt = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
      if (ctx.state.view === "os") renderOS(container, ctx);
    });
  });
}
