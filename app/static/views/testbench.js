import { api, esc } from "../api.js";

const SAMPLE_AI = {
  channel: "ai",
  opener: "GITHUB REPO ALERT!!!",
  hook: "RUN A LOCAL CODING AGENT ON YOUR LAPTOP WITH ZERO API FEES",
  link: "https://github.com/example/local-agent",
  cta: 'Comment "LOCAL" and I\'ll send you the repo.',
  caption: 'Run a full coding agent on your own machine with zero API bills. Comment "LOCAL" and I\'ll send you the repo.',
  beats: [
    {
      say: "A new open source repo lets you run a coding agent locally.",
      source_label: "Launch post",
      source_url: "https://x.com/builder/status/1900000000000000001",
    },
    {
      say: "It connects straight to your local models, reads your entire codebase, and edits files in place without sending code to the cloud.",
      source_label: "Demo clip",
      source_url: "https://x.com/builder/status/1900000000000000002",
    },
    {
      say: "Developers tested it on a MacBook Pro and ran multi-file refactors in under two minutes with full tool calling support, local diff previews, and automatic test runs.",
      source_label: "GitHub repo",
      source_url: "https://github.com/example/local-agent",
    },
    {
      say: "If you want private coding workflows on your own hardware, you can install it in one terminal command. Would you trust a local model on your main repo? Comment \"LOCAL\" and I'll send you the repo.",
      source_label: "Community thread",
      source_url: "https://x.com/dev/status/1900000000000000003",
    },
  ],
};

let draft = structuredClone(SAMPLE_AI);
let lastReport = null;
let checking = false;

export function renderTestBench(container, ctx) {
  if (ctx.state.testBenchSeed) {
    draft = structuredClone(ctx.state.testBenchSeed);
    while (draft.beats.length < 4) draft.beats.push({ say: "", source_label: "", source_url: "" });
    ctx.state.testBenchSeed = null;
    lastReport = null;
  }

  const limits = ctx.state.brain?.rules || {
    min_words: 95,
    max_words: 125,
    max_sentence_words: 22,
    first_sentence_max: 14,
    hook_max: 60,
  };

  const totalWords = draft.beats
    .map((b) => (b.say || "").trim())
    .join(" ")
    .split(/\s+/)
    .filter(Boolean).length;
  const pct = Math.min(100, Math.round((totalWords / (limits.max_words || 125)) * 100));
  const meterState =
    totalWords < limits.min_words || totalWords > limits.max_words ? "warn" : "ok";

  container.innerHTML = `
    <div class="page-head">
      <div>
        <h1 class="page-title">Script Test Bench</h1>
        <p class="page-sub">Dry-run any 4-beat script against your live Script Voice rules, editorial cues, and source checks.</p>
      </div>
      <div class="page-actions">
        <button class="btn btn-ghost" type="button" id="tb-sample">Load sample</button>
        <button class="btn btn-primary" type="button" id="tb-check" ${checking ? "disabled" : ""}>
          ${checking ? "Checking…" : "Run rule check"}
        </button>
      </div>
    </div>

    <div class="split-main">
      <div class="panel stack-md">
        <div class="grid-2">
          <label class="field">
            <span>Channel rules</span>
            <select id="tb-channel">
              <option value="ai" ${draft.channel === "ai" ? "selected" : ""}>@asharasjad · AI &amp; tech</option>
              <option value="vc" ${draft.channel === "vc" ? "selected" : ""}>@ashar.vc · Startups &amp; VC</option>
            </select>
          </label>
          <label class="field">
            <span>Opener</span>
            <input type="text" id="tb-opener" value="${esc(draft.opener)}" />
          </label>
        </div>

        <label class="field">
          <span>Hook (${draft.hook.length}/${limits.hook_max} chars)</span>
          <input type="text" id="tb-hook" value="${esc(draft.hook)}" />
        </label>

        <div class="stack-sm">
          ${draft.beats
            .map(
              (b, idx) => `
            <div class="beat-card">
              <div class="row-between" style="margin-bottom:6px;">
                <strong style="font-size:12.5px;">Beat ${idx + 1}</strong>
                <span class="mono num faint" style="font-size:11.5px;">${(b.say || "").trim().split(/\s+/).filter(Boolean).length} words</span>
              </div>
              <textarea rows="3" data-tb-say="${idx}" placeholder="Spoken lines for beat ${idx + 1}…">${esc(b.say)}</textarea>
              <input type="url" style="margin-top:6px;" data-tb-url="${idx}" placeholder="Beat ${idx + 1} screenshot URL (https://…)" value="${esc(b.source_url)}" />
            </div>
          `,
            )
            .join("")}
        </div>

        <div class="grid-2">
          <label class="field">
            <span>Link (optional repo/model/page)</span>
            <input type="url" id="tb-link" value="${esc(draft.link)}" placeholder="https://github.com/…" />
          </label>
          <label class="field">
            <span>CTA (must match end of beat 4)</span>
            <input type="text" id="tb-cta" value="${esc(draft.cta)}" placeholder='Comment "KEY" and I&#39;ll send you the repo.' />
          </label>
        </div>

        <label class="field">
          <span>Caption</span>
          <textarea rows="2" id="tb-caption">${esc(draft.caption)}</textarea>
        </label>
      </div>

      <div class="stack-md" style="position:sticky;top:20px;">
        <div class="panel stack-md">
          <div class="row-between">
            <h2 class="panel-title">Live verdict</h2>
            ${
              lastReport
                ? `<span class="pill ${lastReport.passes ? "ok" : "err"}">${lastReport.passes ? "Passes all rules" : `${lastReport.problems.length} issue(s)`}</span>`
                : `<span class="pill">Not run yet</span>`
            }
          </div>

          <div class="stack-sm">
            <div class="row-between" style="font-size:12.5px;">
              <span>Word count</span>
              <span class="mono num">${totalWords} / ${limits.min_words}–${limits.max_words}</span>
            </div>
            <div class="meter-bar">
              <div class="meter-fill ${meterState}" style="width:${pct}%"></div>
            </div>
          </div>

          ${
            lastReport
              ? `<div class="grid-2" style="gap:8px;font-size:12.5px;">
                  <div class="panel" style="padding:10px 12px;">
                    <div class="faint" style="font-size:11px;">Longest sentence</div>
                    <div class="mono num" style="font-size:18px;font-weight:700;">${lastReport.longest_sentence} <span class="faint" style="font-size:11px;">/ ${lastReport.limits.max_sentence_words}</span></div>
                  </div>
                  <div class="panel" style="padding:10px 12px;">
                    <div class="faint" style="font-size:11px;">Distinct links</div>
                    <div class="mono num" style="font-size:18px;font-weight:700;">${lastReport.distinct_links}</div>
                  </div>
                  <div class="panel" style="padding:10px 12px;">
                    <div class="faint" style="font-size:11px;">Digits / Dashes</div>
                    <div class="mono num" style="font-size:18px;font-weight:700;">${lastReport.digits} / ${lastReport.dashes}</div>
                  </div>
                  <div class="panel" style="padding:10px 12px;">
                    <div class="faint" style="font-size:11px;">Beat 4 question</div>
                    <div class="mono" style="font-size:18px;font-weight:700;">${lastReport.has_question ? "Yes" : "No"}</div>
                  </div>
                </div>`
              : ""
          }

          ${
            lastReport?.problems?.length
              ? `<div>
                  <div class="faint" style="font-size:11.5px;font-weight:600;margin-bottom:6px;">Rule &amp; voice issues</div>
                  <ul class="problem-list">${lastReport.problems.map((p) => `<li>${esc(p)}</li>`).join("")}</ul>
                </div>`
              : lastReport
                ? `<div class="pill ok" style="justify-content:center;padding:8px;">Clean script — ready for the teleprompter.</div>`
                : ""
          }

          ${
            lastReport?.source_problems?.length
              ? `<div>
                  <div class="faint" style="font-size:11.5px;font-weight:600;margin-bottom:6px;">Source checks</div>
                  <ul class="problem-list warn">${lastReport.source_problems.map((p) => `<li>${esc(p)}</li>`).join("")}</ul>
                </div>`
              : ""
          }
        </div>
      </div>
    </div>
  `;

  const syncDraft = () => {
    draft.channel = container.querySelector("#tb-channel").value;
    draft.opener = container.querySelector("#tb-opener").value;
    draft.hook = container.querySelector("#tb-hook").value;
    draft.link = container.querySelector("#tb-link").value;
    draft.cta = container.querySelector("#tb-cta").value;
    draft.caption = container.querySelector("#tb-caption").value;
    container.querySelectorAll("[data-tb-say]").forEach((el) => {
      draft.beats[Number(el.dataset.tbSay)].say = el.value;
    });
    container.querySelectorAll("[data-tb-url]").forEach((el) => {
      draft.beats[Number(el.dataset.tbUrl)].source_url = el.value;
    });
  };

  container.querySelector("#tb-sample")?.addEventListener("click", () => {
    draft = structuredClone(SAMPLE_AI);
    lastReport = null;
    renderTestBench(container, ctx);
  });

  container.querySelector("#tb-check")?.addEventListener("click", async () => {
    syncDraft();
    checking = true;
    renderTestBench(container, ctx);
    try {
      lastReport = await api("POST", "/api/brain/test-script", draft);
    } catch (err) {
      ctx.toast(err.message, "err");
    } finally {
      checking = false;
      renderTestBench(container, ctx);
    }
  });
}
