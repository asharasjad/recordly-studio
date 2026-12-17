import { api, esc } from "../api.js";

let activeScriptPrompt = "scripts_ai";

function renderChipEditor(id, label, sub, list) {
  return `
    <div class="panel stack-sm" data-chip-group="${id}">
      <div>
        <div class="panel-title">${esc(label)}</div>
        <div class="panel-sub">${esc(sub)}</div>
      </div>
      <div class="chip-list" id="chips-${id}">
        ${(list || [])
          .map(
            (word, i) => `
          <span class="chip">
            <span>${esc(word)}</span>
            <button type="button" data-del-chip="${id}" data-idx="${i}" aria-label="Remove ${esc(word)}">&times;</button>
          </span>`,
          )
          .join("")}
      </div>
      <div class="row" style="margin-top:4px;">
        <input type="text" id="add-chip-${id}" placeholder="Add phrase and press Enter…" />
        <button class="btn btn-secondary btn-sm" type="button" data-add-btn="${id}">Add</button>
      </div>
    </div>
  `;
}

export function renderVoice(container, ctx) {
  const brain = ctx.state.brain;
  if (!brain) {
    container.innerHTML = `<div class="empty"><h3>Loading Script Voice…</h3></div>`;
    return;
  }
  const r = brain.rules;
  const prompts = brain.prompts || {};

  container.innerHTML = `
    <div class="page-head">
      <div>
        <h1 class="page-title">Script Voice &amp; Rules</h1>
        <p class="page-sub">Tune the exact pacing, word counts, banned phrases, and script prompts enforced by Recordly Studio.</p>
      </div>
      <div class="page-actions">
        <button class="btn btn-ghost" type="button" id="voice-reset">Reset defaults</button>
        <button class="btn btn-secondary" type="button" id="voice-open-test">Test in Test Bench</button>
        <button class="btn btn-primary" type="button" id="voice-save">Save Script Voice</button>
      </div>
    </div>

    <div class="stack-lg">
      <div class="split-equal">
        <div class="panel stack-md">
          <div class="panel-head">
            <div>
              <h2 class="panel-title">Length &amp; pacing limits</h2>
              <p class="panel-sub">Enforced live by <code>/api/cc/check</code> and the Test Bench.</p>
            </div>
          </div>
          <div class="grid-3">
            <label class="field"><span>Beats</span><input type="number" id="r-beats" min="1" max="8" value="${r.beats_count}" /></label>
            <label class="field"><span>Min words</span><input type="number" id="r-minw" min="20" max="400" value="${r.min_words}" /></label>
            <label class="field"><span>Max words</span><input type="number" id="r-maxw" min="20" max="600" value="${r.max_words}" /></label>
            <label class="field"><span>Max sentence</span><input type="number" id="r-maxs" min="6" max="80" value="${r.max_sentence_words}" /></label>
            <label class="field"><span>Beat 1 first sent.</span><input type="number" id="r-first" min="4" max="40" value="${r.first_sentence_max}" /></label>
            <label class="field"><span>Hook max chars</span><input type="number" id="r-hook" min="20" max="140" value="${r.hook_max}" /></label>
          </div>
          <div class="grid-2">
            <label class="field"><span>Min distinct links</span><input type="number" id="r-minl" min="0" max="6" value="${r.min_links}" /></label>
            <label class="field"><span>Max distinct links</span><input type="number" id="r-maxl" min="1" max="8" value="${r.max_links}" /></label>
          </div>
        </div>

        <div class="panel stack-md">
          <div class="panel-head">
            <div>
              <h2 class="panel-title">Delivery checks &amp; CTA templates</h2>
              <p class="panel-sub">Keep spoken lines clean for teleprompter reading and AutoDM triggers.</p>
            </div>
          </div>
          <div>
            <label class="toggle-row">
              <span>Spell numbers out (forbid digits in Say lines)</span>
              <input type="checkbox" id="r-digits" ${r.forbid_digits ? "checked" : ""} />
            </label>
            <label class="toggle-row">
              <span>Forbid em-dashes and en-dashes in Say lines</span>
              <input type="checkbox" id="r-dashes" ${r.forbid_dashes ? "checked" : ""} />
            </label>
            <label class="toggle-row">
              <span>Require exactly one question in final beat</span>
              <input type="checkbox" id="r-question" ${r.require_question_beat4 ? "checked" : ""} />
            </label>
            <label class="toggle-row">
              <span>Talk directly to viewer (“you” / “your”)</span>
              <input type="checkbox" id="r-you" ${r.require_second_person ? "checked" : ""} />
            </label>
            <label class="toggle-row">
              <span>Block AI framing cues (“here's what”, “the catch”, “let that sink in”…)</span>
              <input type="checkbox" id="r-cues" ${r.check_editorial_cues !== false ? "checked" : ""} />
            </label>
            <label class="toggle-row">
              <span>Block contrast formulas (“it's X, not Y”, “not just X, but Y”)</span>
              <input type="checkbox" id="r-pivots" ${r.check_contrast_pivots !== false ? "checked" : ""} />
            </label>
          </div>
          <div class="stack-sm">
            <label class="field"><span>Repo CTA</span><input type="text" id="r-cta-repo" value="${esc(r.cta_repo)}" /></label>
            <label class="field"><span>Model CTA</span><input type="text" id="r-cta-model" value="${esc(r.cta_model)}" /></label>
            <label class="field"><span>@ashar.vc Link CTA</span><input type="text" id="r-cta-link" value="${esc(r.cta_link)}" /></label>
          </div>
        </div>
      </div>

      <div class="grid-2">
        ${renderChipEditor("banned_words", "Banned meta words", "Never talk about posts, likes, views, or going viral.", r.banned_words)}
        ${renderChipEditor("hype_words", "Banned hype phrases", "Replace vague hype with the concrete fact.", r.hype_words)}
        ${renderChipEditor("vc_hype_words", "@ashar.vc guru words", "Extra banned startup-guru clichés for @ashar.vc.", r.vc_hype_words)}
        ${renderChipEditor("filler_openers", "Blocked beat-1 openers", "Beat 1 must open directly on the news, never filler.", r.filler_openers)}
      </div>

      <div class="panel stack-md">
        <div class="row-between" style="flex-wrap:wrap;">
          <div>
            <h2 class="panel-title">Script writing directives</h2>
            <p class="panel-sub">Voice guide and beat structure instructions for Claude Code.</p>
          </div>
          <div class="tabs">
            <button class="tab ${activeScriptPrompt === "scripts_ai" ? "active" : ""}" data-spkey="scripts_ai" type="button">scripts.md (@asharasjad)</button>
            <button class="tab ${activeScriptPrompt === "scripts_vc" ? "active" : ""}" data-spkey="scripts_vc" type="button">scripts-vc.md (@ashar.vc)</button>
          </div>
        </div>
        <textarea class="code-editor" id="voice-prompt-editor">${esc(prompts[activeScriptPrompt] || "")}</textarea>
      </div>
    </div>
  `;

  // Wire chip editors
  const chipKeys = ["banned_words", "hype_words", "vc_hype_words", "filler_openers"];
  for (const key of chipKeys) {
    const add = () => {
      const inp = container.querySelector(`#add-chip-${key}`);
      const val = inp.value.trim();
      if (!val) return;
      if (!r[key].includes(val)) r[key].push(val);
      inp.value = "";
      renderVoice(container, ctx);
    };
    container.querySelector(`[data-add-btn="${key}"]`)?.addEventListener("click", add);
    container.querySelector(`#add-chip-${key}`)?.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        add();
      }
    });
  }

  container.querySelectorAll("[data-del-chip]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = btn.dataset.delChip;
      const idx = Number(btn.dataset.idx);
      r[key].splice(idx, 1);
      renderVoice(container, ctx);
    });
  });

  container.querySelectorAll("[data-spkey]").forEach((btn) => {
    btn.addEventListener("click", () => {
      ctx.state.brain.prompts[activeScriptPrompt] = container.querySelector("#voice-prompt-editor").value;
      activeScriptPrompt = btn.dataset.spkey;
      renderVoice(container, ctx);
    });
  });

  container.querySelector("#voice-open-test")?.addEventListener("click", () => {
    location.hash = "#testbench";
  });

  container.querySelector("#voice-save")?.addEventListener("click", async () => {
    ctx.state.brain.prompts[activeScriptPrompt] = container.querySelector("#voice-prompt-editor").value;
    const patch = {
      rules: {
        ...r,
        beats_count: Number(container.querySelector("#r-beats").value || 4),
        min_words: Number(container.querySelector("#r-minw").value || 95),
        max_words: Number(container.querySelector("#r-maxw").value || 125),
        max_sentence_words: Number(container.querySelector("#r-maxs").value || 22),
        first_sentence_max: Number(container.querySelector("#r-first").value || 14),
        hook_max: Number(container.querySelector("#r-hook").value || 60),
        min_links: Number(container.querySelector("#r-minl").value || 2),
        max_links: Number(container.querySelector("#r-maxl").value || 4),
        forbid_digits: container.querySelector("#r-digits").checked,
        forbid_dashes: container.querySelector("#r-dashes").checked,
        require_question_beat4: container.querySelector("#r-question").checked,
        require_second_person: container.querySelector("#r-you").checked,
        check_editorial_cues: container.querySelector("#r-cues").checked,
        check_contrast_pivots: container.querySelector("#r-pivots").checked,
        cta_repo: container.querySelector("#r-cta-repo").value.trim(),
        cta_model: container.querySelector("#r-cta-model").value.trim(),
        cta_link: container.querySelector("#r-cta-link").value.trim(),
      },
      prompts: { ...ctx.state.brain.prompts },
    };
    try {
      const res = await api("PUT", "/api/brain", patch);
      ctx.state.brain = res.brain;
      ctx.toast("Script Voice rules saved", "ok");
    } catch (err) {
      ctx.toast(err.message, "err");
    }
  });

  container.querySelector("#voice-reset")?.addEventListener("click", async () => {
    try {
      const res = await api("POST", "/api/brain/reset/rules");
      ctx.state.brain = res.brain;
      ctx.toast("Script rules reset to defaults", "ok");
      renderVoice(container, ctx);
    } catch (err) {
      ctx.toast(err.message, "err");
    }
  });
}
