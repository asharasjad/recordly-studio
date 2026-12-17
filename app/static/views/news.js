import { api, esc } from "../api.js";

let activePrompt = "research_ai";

export function renderNews(container, ctx) {
  const brain = ctx.state.brain;
  if (!brain) {
    container.innerHTML = `<div class="empty"><h3>Loading News Engine…</h3></div>`;
    return;
  }
  const n = brain.news;
  const prompts = brain.prompts || {};

  container.innerHTML = `
    <div class="page-head">
      <div>
        <h1 class="page-title">News Engine</h1>
        <p class="page-sub">Control how Recordly discovers stories on X, enforces source rules, and splits categories across channels.</p>
      </div>
      <div class="page-actions">
        <button class="btn btn-ghost" type="button" id="news-reset">Reset defaults</button>
        <button class="btn btn-primary" type="button" id="news-save">Save News Engine</button>
      </div>
    </div>

    <div class="stack-lg">
      <div class="split-equal">
        <div class="panel stack-md">
          <div class="panel-head">
            <div>
              <h2 class="panel-title">Discovery &amp; source rules</h2>
              <p class="panel-sub">Defaults sent to Claude Code when researching stories.</p>
            </div>
          </div>

          <div class="grid-2">
            <label class="field">
              <span>Default runner</span>
              <select id="ne-runner">
                <option value="laptop" ${n.default_runner === "laptop" ? "selected" : ""}>Laptop (live X search)</option>
                <option value="server" ${n.default_runner === "server" ? "selected" : ""}>Server (public feed)</option>
              </select>
            </label>
            <label class="field">
              <span>Min X posts per video</span>
              <input type="number" id="ne-min-x" min="0" max="4" value="${n.min_x_posts_per_video ?? 3}" />
            </label>
          </div>

          <div class="grid-2">
            <label class="field">
              <span>Max Hacker News links per pack</span>
              <input type="number" id="ne-max-hn" min="0" max="10" value="${n.max_hn_per_pack ?? 1}" />
            </label>
            <div class="field" style="justify-content:flex-end;">
              <label class="toggle-row" style="border:none;padding:6px 0;">
                <span>Lead with live X search</span>
                <input type="checkbox" id="ne-live-x" ${n.prefer_live_x ? "checked" : ""} />
              </label>
            </div>
          </div>

          <label class="field">
            <span>X discovery notes</span>
            <textarea id="ne-notes" rows="3">${esc(n.x_discovery_notes || "")}</textarea>
          </label>

          <label class="field">
            <span>Reusable focus presets (one per line)</span>
            <textarea id="ne-presets" rows="3">${esc((n.focus_presets || []).join("\n"))}</textarea>
          </label>
        </div>

        <div class="panel stack-md">
          <div class="panel-head">
            <div>
              <h2 class="panel-title">Default category splits</h2>
              <p class="panel-sub">Pre-filled when starting a new run for either shortform channel.</p>
            </div>
          </div>

          <div>
            <div class="row" style="gap:7px;margin-bottom:8px;font-weight:600;font-size:13px;">
              <span class="ch-dot ai"></span><span>@asharasjad (AI &amp; tech)</span>
            </div>
            <div class="grid-3">
              <label class="field"><span>Top</span><input type="number" id="ai-top" min="0" max="12" value="${n.ai_split.top}" /></label>
              <label class="field"><span>Hacks</span><input type="number" id="ai-hacks" min="0" max="12" value="${n.ai_split.hacks}" /></label>
              <label class="field"><span>Repos</span><input type="number" id="ai-repos" min="0" max="12" value="${n.ai_split.repos}" /></label>
              <label class="field"><span>Models</span><input type="number" id="ai-models" min="0" max="12" value="${n.ai_split.models}" /></label>
              <label class="field"><span>Workstation</span><input type="number" id="ai-workstation" min="0" max="12" value="${n.ai_split.workstation}" /></label>
            </div>
          </div>

          <div style="padding-top:10px;border-top:1px solid var(--line);">
            <div class="row" style="gap:7px;margin-bottom:8px;font-weight:600;font-size:13px;">
              <span class="ch-dot vc"></span><span>@ashar.vc (Startups &amp; VC)</span>
            </div>
            <div class="grid-2">
              <label class="field"><span>Funding</span><input type="number" id="vc-funding" min="0" max="12" value="${n.vc_split.funding}" /></label>
              <label class="field"><span>Exits</span><input type="number" id="vc-exits" min="0" max="12" value="${n.vc_split.exits}" /></label>
              <label class="field"><span>Growth</span><input type="number" id="vc-growth" min="0" max="12" value="${n.vc_split.growth}" /></label>
              <label class="field"><span>Playbooks</span><input type="number" id="vc-playbooks" min="0" max="12" value="${n.vc_split.playbooks}" /></label>
            </div>
          </div>
        </div>
      </div>

      <div class="panel stack-md">
        <div class="row-between" style="flex-wrap:wrap;">
          <div>
            <h2 class="panel-title">Research directives</h2>
            <p class="panel-sub">Editable prompt instructions read by the runner via <code>/api/cc/brain</code>.</p>
          </div>
          <div class="row">
            <div class="tabs">
              <button class="tab ${activePrompt === "research_ai" ? "active" : ""}" data-pkey="research_ai" type="button">research.md (@asharasjad)</button>
              <button class="tab ${activePrompt === "research_vc" ? "active" : ""}" data-pkey="research_vc" type="button">research-vc.md (@ashar.vc)</button>
              <button class="tab ${activePrompt === "skill" ? "active" : ""}" data-pkey="skill" type="button">SKILL.md</button>
            </div>
            <button class="btn btn-ghost btn-sm" type="button" id="prompt-reset">Reset prompts</button>
          </div>
        </div>
        <textarea class="code-editor" id="ne-prompt-editor">${esc(prompts[activePrompt] || "")}</textarea>
      </div>
    </div>
  `;

  container.querySelectorAll("[data-pkey]").forEach((btn) => {
    btn.addEventListener("click", () => {
      // Stash unsaved edits into state before switching tab
      ctx.state.brain.prompts[activePrompt] = container.querySelector("#ne-prompt-editor").value;
      activePrompt = btn.dataset.pkey;
      renderNews(container, ctx);
    });
  });

  container.querySelector("#news-save")?.addEventListener("click", async () => {
    const promptVal = container.querySelector("#ne-prompt-editor").value;
    ctx.state.brain.prompts[activePrompt] = promptVal;
    const patch = {
      news: {
        default_runner: container.querySelector("#ne-runner").value,
        prefer_live_x: container.querySelector("#ne-live-x").checked,
        max_hn_per_pack: Number(container.querySelector("#ne-max-hn").value || 1),
        min_x_posts_per_video: Number(container.querySelector("#ne-min-x").value || 3),
        x_discovery_notes: container.querySelector("#ne-notes").value.trim(),
        focus_presets: container
          .querySelector("#ne-presets")
          .value.split(/\r?\n/)
          .map((s) => s.trim())
          .filter(Boolean),
        ai_split: {
          top: Number(container.querySelector("#ai-top").value || 0),
          hacks: Number(container.querySelector("#ai-hacks").value || 0),
          repos: Number(container.querySelector("#ai-repos").value || 0),
          models: Number(container.querySelector("#ai-models").value || 0),
          workstation: Number(container.querySelector("#ai-workstation").value || 0),
        },
        vc_split: {
          funding: Number(container.querySelector("#vc-funding").value || 0),
          exits: Number(container.querySelector("#vc-exits").value || 0),
          growth: Number(container.querySelector("#vc-growth").value || 0),
          playbooks: Number(container.querySelector("#vc-playbooks").value || 0),
        },
      },
      prompts: {
        ...ctx.state.brain.prompts,
      },
    };
    try {
      const res = await api("PUT", "/api/brain", patch);
      ctx.state.brain = res.brain;
      ctx.toast("News Engine saved", "ok");
    } catch (err) {
      ctx.toast(err.message, "err");
    }
  });

  container.querySelector("#news-reset")?.addEventListener("click", async () => {
    try {
      const res = await api("POST", "/api/brain/reset/news");
      ctx.state.brain = res.brain;
      ctx.toast("News settings reset to defaults", "ok");
      renderNews(container, ctx);
    } catch (err) {
      ctx.toast(err.message, "err");
    }
  });

  container.querySelector("#prompt-reset")?.addEventListener("click", async () => {
    try {
      const res = await api("POST", "/api/brain/reset/prompts");
      ctx.state.brain = res.brain;
      ctx.toast("Prompt files reset to repo defaults", "ok");
      renderNews(container, ctx);
    } catch (err) {
      ctx.toast(err.message, "err");
    }
  });
}
