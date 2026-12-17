import { api, esc } from "../api.js";

const STAGE_LABELS = {
  idea: "Idea",
  research: "Research",
  scripting: "Scripting",
  filming: "Filming",
  editing: "Editing",
  scheduled: "Scheduled",
  published: "Published",
};

const STAGE_PILL = {
  idea: "",
  research: "",
  scripting: "accent",
  filming: "warn",
  editing: "warn",
  scheduled: "ok",
  published: "ok",
};

let filterChannel = "all";
let filterStage = "all";
let viewMode = "list"; // "list" | "board"

function weekBounds() {
  const now = new Date();
  const day = (now.getDay() + 6) % 7; // Monday = 0
  const mon = new Date(now);
  mon.setDate(now.getDate() - day);
  mon.setHours(0, 0, 0, 0);
  const sun = new Date(mon);
  sun.setDate(mon.getDate() + 6);
  const fmt = (d) => d.toISOString().slice(0, 10);
  return { start: fmt(mon), end: fmt(sun) };
}

function countThisWeek(items, channelId) {
  const { start, end } = weekBounds();
  return items.filter(
    (it) =>
      it.channel === channelId &&
      it.scheduled_date &&
      it.scheduled_date >= start &&
      it.scheduled_date <= end,
  ).length;
}

export function openPlannerDrawer(ctx, item = null, defaults = {}) {
  const planner = ctx.state.planner;
  if (!planner) return;
  const isNew = !item;
  const chId = item?.channel || defaults.channel || (filterChannel !== "all" ? filterChannel : "shortform_ai");
  const chObj = planner.channels.find((c) => c.id === chId) || planner.channels[0];

  const html = `
    <div class="stack-md">
      <div class="row-between">
        <div>
          <h2 style="margin:0;font-size:18px;font-weight:700;">${isNew ? "New content item" : "Edit content item"}</h2>
          <div class="faint" style="font-size:12px;">${isNew ? "Plan across shortform, YouTube, or Skool" : `ID ${esc(item.id)}`}</div>
        </div>
        <button class="icon-btn" type="button" id="drawer-close" aria-label="Close">
          <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M5 5l10 10M15 5L5 15"/></svg>
        </button>
      </div>

      <form id="planner-item-form" class="stack-md">
        <div class="grid-2">
          <label class="field">
            <span>Channel</span>
            <select name="channel" id="pi-channel">
              ${planner.channels
                .map(
                  (c) =>
                    `<option value="${c.id}" ${c.id === chId ? "selected" : ""}>${esc(c.name)} (${esc(c.kind)})</option>`,
                )
                .join("")}
            </select>
          </label>
          <label class="field">
            <span>Stage</span>
            <select name="stage">
              ${planner.stages
                .map(
                  (s) =>
                    `<option value="${s}" ${(item?.stage || defaults.stage || "idea") === s ? "selected" : ""}>${STAGE_LABELS[s]}</option>`,
                )
                .join("")}
            </select>
          </label>
        </div>

        <label class="field">
          <span>Title</span>
          <input type="text" name="title" required placeholder="Working title or topic" value="${esc(item?.title || defaults.title || "")}" />
        </label>

        <label class="field">
          <span>Hook / angle</span>
          <input type="text" name="hook" placeholder="Opening line or core promise" value="${esc(item?.hook || defaults.hook || "")}" />
        </label>

        <div class="grid-3">
          <label class="field">
            <span>Format</span>
            <input type="text" name="format" list="pi-formats" placeholder="${esc(chObj.formats[0] || "Format")}" value="${esc(item?.format || defaults.format || chObj.formats[0] || "")}" />
            <datalist id="pi-formats">
              ${chObj.formats.map((f) => `<option value="${esc(f)}"></option>`).join("")}
            </datalist>
          </label>
          <label class="field">
            <span>Target date</span>
            <input type="date" name="scheduled_date" value="${esc(item?.scheduled_date || defaults.scheduled_date || "")}" />
          </label>
          <label class="field">
            <span>Priority</span>
            <select name="priority">
              <option value="normal" ${(item?.priority || "normal") === "normal" ? "selected" : ""}>Normal</option>
              <option value="high" ${item?.priority === "high" ? "selected" : ""}>High</option>
            </select>
          </label>
        </div>

        <label class="field">
          <span>Notes &amp; research</span>
          <textarea name="notes" rows="3" placeholder="Angle, sources, key stats, Skool resource to attach…">${esc(item?.notes || defaults.notes || "")}</textarea>
        </label>

        <label class="field">
          <span>Script / outline</span>
          <textarea name="script_notes" rows="5" placeholder="Beat outline, YouTube chapters, or community post draft…">${esc(item?.script_notes || defaults.script_notes || "")}</textarea>
        </label>

        <label class="field">
          <span>Reference links (one per line)</span>
          <textarea name="links" rows="2" placeholder="https://github.com/…">${esc((item?.links || defaults.links || []).join("\n"))}</textarea>
        </label>

        ${item?.pack_ref ? `<div class="faint mono" style="font-size:11.5px;">Linked pack: ${esc(item.pack_ref)}</div>` : ""}

        <div class="row-between" style="padding-top:8px;border-top:1px solid var(--line);">
          <div class="row">
            ${!isNew ? `<button class="btn btn-danger btn-sm" type="button" id="pi-delete">Delete</button>` : ""}
            ${!isNew && (chId === "shortform_ai" || chId === "shortform_vc") ? `<button class="btn btn-ghost btn-sm" type="button" id="pi-to-run">Use as run focus</button>` : ""}
          </div>
          <div class="row">
            <button class="btn btn-ghost" type="button" id="pi-cancel">Cancel</button>
            <button class="btn btn-primary" type="submit">${isNew ? "Add to planner" : "Save changes"}</button>
          </div>
        </div>
      </form>
    </div>
  `;

  ctx.openDrawer(html, (drawer) => {
    drawer.querySelector("#drawer-close")?.addEventListener("click", ctx.closeDrawer);
    drawer.querySelector("#pi-cancel")?.addEventListener("click", ctx.closeDrawer);

    const chSel = drawer.querySelector("#pi-channel");
    chSel?.addEventListener("change", () => {
      const ch = planner.channels.find((c) => c.id === chSel.value);
      const dl = drawer.querySelector("#pi-formats");
      if (ch && dl) dl.innerHTML = ch.formats.map((f) => `<option value="${esc(f)}"></option>`).join("");
    });

    drawer.querySelector("#pi-to-run")?.addEventListener("click", () => {
      ctx.state.pendingRunSeed = {
        channel: chId === "shortform_vc" ? "vc" : "ai",
        focus: item.title,
      };
      ctx.closeDrawer();
      location.hash = "#runs";
    });

    drawer.querySelector("#pi-delete")?.addEventListener("click", async () => {
      try {
        await api("DELETE", `/api/planner/items/${item.id}`);
        ctx.closeDrawer();
        ctx.toast("Removed from planner", "ok");
        await ctx.refreshPlanner();
        ctx.render();
      } catch (e) {
        ctx.toast(e.message, "err");
      }
    });

    drawer.querySelector("#planner-item-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.currentTarget);
      const links = String(fd.get("links") || "")
        .split(/\r?\n/)
        .map((s) => s.trim())
        .filter(Boolean);
      const payload = {
        channel: fd.get("channel"),
        title: String(fd.get("title") || "").trim(),
        hook: String(fd.get("hook") || "").trim(),
        stage: fd.get("stage"),
        scheduled_date: String(fd.get("scheduled_date") || "").trim(),
        priority: fd.get("priority"),
        format: String(fd.get("format") || "").trim(),
        notes: String(fd.get("notes") || "").trim(),
        script_notes: String(fd.get("script_notes") || "").trim(),
        links,
        pack_ref: item?.pack_ref || defaults.pack_ref || "",
      };
      try {
        if (isNew) {
          await api("POST", "/api/planner/items", payload);
          ctx.toast("Added to planner", "ok");
        } else {
          await api("PUT", `/api/planner/items/${item.id}`, payload);
          ctx.toast("Saved changes", "ok");
        }
        ctx.closeDrawer();
        await ctx.refreshPlanner();
        ctx.render();
      } catch (err) {
        ctx.toast(err.message, "err");
      }
    });
  });
}

function openTargetsDrawer(ctx) {
  const planner = ctx.state.planner;
  const html = `
    <div class="stack-md">
      <div class="row-between">
        <h2 style="margin:0;font-size:18px;font-weight:700;">Weekly cadence targets</h2>
        <button class="icon-btn" type="button" id="drawer-close" aria-label="Close">
          <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M5 5l10 10M15 5L5 15"/></svg>
        </button>
      </div>
      <p class="muted" style="margin:0;font-size:13px;">Set how many pieces you aim to publish each week per channel.</p>
      <form id="targets-form" class="stack-md">
        ${planner.channels
          .map(
            (c) => `
          <label class="field">
            <span><span class="ch-dot ${c.accent}"></span> ${esc(c.name)} · ${esc(c.subtitle)}</span>
            <input type="number" min="0" max="50" name="${c.id}" value="${planner.targets[c.id] ?? c.default_weekly_target}" />
          </label>
        `,
          )
          .join("")}
        <div class="row-end">
          <button class="btn btn-ghost" type="button" id="t-cancel">Cancel</button>
          <button class="btn btn-primary" type="submit">Save targets</button>
        </div>
      </form>
    </div>
  `;
  ctx.openDrawer(html, (drawer) => {
    drawer.querySelector("#drawer-close")?.addEventListener("click", ctx.closeDrawer);
    drawer.querySelector("#t-cancel")?.addEventListener("click", ctx.closeDrawer);
    drawer.querySelector("#targets-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.currentTarget);
      const targets = {};
      for (const c of planner.channels) targets[c.id] = Number(fd.get(c.id) || 0);
      try {
        await api("PUT", "/api/planner/targets", { targets });
        ctx.closeDrawer();
        ctx.toast("Weekly targets updated", "ok");
        await ctx.refreshPlanner();
        ctx.render();
      } catch (err) {
        ctx.toast(err.message, "err");
      }
    });
  });
}

export function renderPlanner(container, ctx) {
  const planner = ctx.state.planner;
  if (!planner) {
    container.innerHTML = `<div class="empty"><h3>Loading planner…</h3></div>`;
    return;
  }

  const byChannel = Object.fromEntries(planner.channels.map((c) => [c.id, c]));
  const items = planner.items.filter((it) => {
    if (filterChannel !== "all" && it.channel !== filterChannel) return false;
    if (filterStage !== "all" && it.stage !== filterStage) return false;
    return true;
  });

  // Sort list: scheduled date ascending (dated first), then high priority, then newest
  const sorted = [...items].sort((a, b) => {
    if (a.scheduled_date && b.scheduled_date) return a.scheduled_date.localeCompare(b.scheduled_date);
    if (a.scheduled_date) return -1;
    if (b.scheduled_date) return 1;
    if (a.priority !== b.priority) return a.priority === "high" ? -1 : 1;
    return (b.updated_at || "").localeCompare(a.updated_at || "");
  });

  container.innerHTML = `
    <div class="page-head">
      <div>
        <h1 class="page-title">Content Planner</h1>
        <p class="page-sub">Two shortform channels, YouTube longform, and Skool community in one editorial rundown.</p>
      </div>
      <div class="page-actions">
        <button class="btn btn-ghost" type="button" id="edit-targets">Weekly targets</button>
        <div class="tabs" role="tablist">
          <button class="tab ${viewMode === "list" ? "active" : ""}" data-mode="list" type="button">Rundown</button>
          <button class="tab ${viewMode === "board" ? "active" : ""}" data-mode="board" type="button">Board</button>
        </div>
        <button class="btn btn-primary" type="button" id="planner-add">New item</button>
      </div>
    </div>

    <div class="hairline-strip">
      ${planner.channels
        .map((c) => {
          const total = planner.items.filter((it) => it.channel === c.id && it.stage !== "published").length;
          const thisWeek = countThisWeek(planner.items, c.id);
          const goal = planner.targets[c.id] ?? c.default_weekly_target;
          return `
            <div class="cadence-cell ${filterChannel === c.id ? "active" : ""}" data-ch="${c.accent}" data-filter-ch="${c.id}">
              <div class="cadence-top">
                <span class="cadence-name"><span class="ch-dot ${c.accent}"></span>${esc(c.name)}</span>
                <span class="cadence-kind">${esc(c.kind)}</span>
              </div>
              <div class="cadence-nums">
                <span class="cadence-big">${total}</span>
                <span class="cadence-goal">${thisWeek} / ${goal} this week</span>
              </div>
            </div>
          `;
        })
        .join("")}
    </div>

    <div class="row-between" style="margin-bottom:14px;flex-wrap:wrap;">
      <div class="row-wrap">
        <button class="btn btn-sm ${filterChannel === "all" ? "btn-secondary" : "btn-ghost"}" data-filter-ch="all" type="button">All channels</button>
        ${planner.channels
          .map(
            (c) => `
          <button class="btn btn-sm ${filterChannel === c.id ? "btn-secondary" : "btn-ghost"}" data-filter-ch="${c.id}" type="button">
            <span class="ch-dot ${c.accent}"></span>${esc(c.name)}
          </button>`,
          )
          .join("")}
      </div>
      <div class="row">
        <select id="stage-filter" style="width:auto;min-width:140px;">
          <option value="all" ${filterStage === "all" ? "selected" : ""}>All stages</option>
          ${planner.stages
            .map((s) => `<option value="${s}" ${filterStage === s ? "selected" : ""}>${STAGE_LABELS[s]}</option>`)
            .join("")}
        </select>
      </div>
    </div>

    ${
      sorted.length === 0
        ? `<div class="empty">
            <h3>Nothing planned here yet</h3>
            <p>Add an idea for @asharasjad, @ashar.vc, YouTube, or Skool — or send a story over from Runs &amp; Packs.</p>
            <button class="btn btn-primary" type="button" id="empty-add">Add first item</button>
          </div>`
        : viewMode === "list"
          ? `<div class="planner-list">
              ${sorted
                .map((it) => {
                  const ch = byChannel[it.channel] || { name: it.channel, accent: "ai" };
                  return `
                    <div class="planner-row" data-open-item="${esc(it.id)}">
                      <span class="ch-dot ${ch.accent}" title="${esc(ch.name)}"></span>
                      <span class="hide-sm" style="font-size:12.5px;color:var(--ink-2);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(ch.name)}</span>
                      <div style="min-width:0;">
                        <div class="planner-row-title">${it.priority === "high" ? `<span class="pill accent" style="margin-right:6px;padding:1px 6px;font-size:10.5px;">Priority</span>` : ""}${esc(it.title)}</div>
                        ${it.hook ? `<div class="planner-row-hook">${esc(it.hook)}</div>` : ""}
                      </div>
                      <span class="hide-sm faint" style="font-size:12px;">${esc(it.format || "—")}</span>
                      <span class="hide-sm mono num faint" style="font-size:12px;">${esc(it.scheduled_date || "Unscheduled")}</span>
                      <span class="pill ${STAGE_PILL[it.stage] || ""}" style="justify-self:end;">${STAGE_LABELS[it.stage] || it.stage}</span>
                    </div>
                  `;
                })
                .join("")}
            </div>`
          : `<div class="board">
              ${planner.stages
                .map((st) => {
                  const colItems = sorted.filter((it) => it.stage === st);
                  return `
                    <div class="board-col">
                      <div class="board-col-head">
                        <span>${STAGE_LABELS[st]}</span>
                        <span class="mono num faint">${colItems.length}</span>
                      </div>
                      ${colItems
                        .map((it) => {
                          const ch = byChannel[it.channel] || { name: it.channel, accent: "ai" };
                          return `
                            <div class="board-card" data-open-item="${esc(it.id)}">
                              <div class="row" style="gap:6px;font-size:11.5px;color:var(--ink-3);">
                                <span class="ch-dot ${ch.accent}"></span>
                                <span>${esc(ch.name)}</span>
                              </div>
                              <div class="board-card-title">${esc(it.title)}</div>
                              <div class="board-card-meta">
                                <span>${esc(it.format || "")}</span>
                                <span class="mono num">${esc(it.scheduled_date || "")}</span>
                              </div>
                            </div>
                          `;
                        })
                        .join("")}
                    </div>
                  `;
                })
                .join("")}
            </div>`
    }
  `;

  container.querySelector("#planner-add")?.addEventListener("click", () => openPlannerDrawer(ctx));
  container.querySelector("#empty-add")?.addEventListener("click", () => openPlannerDrawer(ctx));
  container.querySelector("#edit-targets")?.addEventListener("click", () => openTargetsDrawer(ctx));

  container.querySelectorAll("[data-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      viewMode = btn.dataset.mode;
      renderPlanner(container, ctx);
    });
  });

  container.querySelectorAll("[data-filter-ch]").forEach((el) => {
    el.addEventListener("click", () => {
      const next = el.dataset.filterCh;
      filterChannel = filterChannel === next && next !== "all" ? "all" : next;
      renderPlanner(container, ctx);
    });
  });

  container.querySelector("#stage-filter")?.addEventListener("change", (e) => {
    filterStage = e.target.value;
    renderPlanner(container, ctx);
  });

  container.querySelectorAll("[data-open-item]").forEach((row) => {
    row.addEventListener("click", () => {
      const item = planner.items.find((x) => x.id === row.dataset.openItem);
      if (item) openPlannerDrawer(ctx, item);
    });
  });
}
