import { api, esc } from "../api.js";

const KINDS = { hardware: "AI on own hardware", tool: "Free tools", flaw: "Flaws", game: "Games", wildcard: "Wildcard", news: "General news" };
const kindName = (k) => KINDS[k] || k;      // a new topic shows its id until it gets a name here
const AREAS = { story: "Choosing stories", hook: "Hook and first line", script: "Script" };
const VERDICT = { better: ["ok", "Better than usual"], worse: ["err", "Worse than usual"], usual: ["", "About usual"] };
const STATUS = { approved: ["ok", "Approved"], skipped: ["", "Skipped"], undone: ["", "Undone"] };

let openReview = null;
const editing = new Set();

const num = (n) => (n == null ? "–" : n >= 1000 ? `${(n / 1000).toFixed(n >= 100000 ? 0 : 1)}K` : String(Math.round(n)));
const pct = (n) => (n == null ? "–" : `${Math.round(n * 100)}%`);
const day = (s) => new Date(s).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const pill = ([tone, text]) => `<span class="pill ${tone}">${esc(text)}</span>`;
const list = (items) => `<ul class="fb-list">${items.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`;

function headline(s) {
  if (s.type === "mix") return `${s.slots} fewer ${kindName(s.from).toLowerCase()}, ${s.slots} more ${kindName(s.to).toLowerCase()} per batch`;
  return s.type === "drop_rule" ? `Stop using this rule: ${s.text}` : s.text;
}

function evidence(s) {
  if (s.type === "mix")
    return Object.entries(s.evidence)
      .map(([k, e]) => `${kindName(k)}: middle video ${num(e.median_views_72h)} views, ${pct(e.share_over_10k)} above 10K (${e.videos} videos, ${e.batches} batches)`)
      .join("<br>");
  if (!s.evidence) return "";
  return `<details><summary>Based on ${s.evidence.length} videos</summary>${list(s.evidence.map((e) => `${e.title} (${num(e.views_72h)} views)`))}</details>`;
}

function card(review, s) {
  const key = `${review.id}/${s.id}`;
  const rule = s.type in AREAS;
  const affects = s.type === "mix" ? "Story mix" : AREAS[s.area];
  const body = editing.has(key)
    ? `<label class="field"><span>Your wording</span><textarea rows="3" maxlength="300" data-edit="${key}">${esc(s.text)}</textarea></label>`
    : `<h3 class="fb-change">${esc(headline(s))}</h3>`;
  const buttons =
    s.status === "open"
      ? `<button class="btn btn-primary btn-sm" data-do="approve" data-key="${key}">${editing.has(key) ? "Approve my wording" : "Approve"}</button>
         ${rule ? `<button class="btn btn-secondary btn-sm" data-do="edit" data-key="${key}">${editing.has(key) ? "Cancel" : "Edit"}</button>` : ""}
         <button class="btn btn-ghost btn-sm" data-do="skip" data-key="${key}">Skip</button>`
      : `${pill(STATUS[s.status])}${
          s.status === "undone"
            ? `<button class="btn btn-ghost btn-sm" data-do="approve" data-key="${key}">Approve again</button>`
            : `<button class="btn btn-ghost btn-sm" data-do="undo" data-key="${key}">Undo</button>`
        }`;
  return `<article class="panel stack-sm">
    <div>${pill(["accent", affects])}</div>${body}
    <p class="muted fb-text">${esc(s.why)}</p>
    <div class="faint fb-small">${evidence(s)}</div>
    <div class="row-wrap">${buttons}</div>
  </article>`;
}

function video(v, note) {
  const title = v.link ? `<a href="${esc(v.link)}" target="_blank" rel="noopener noreferrer">${esc(v.title)}</a>` : esc(v.title);
  const head = `<div class="fb-video-head"><span class="faint num">${esc(v.number ?? "")}</span><strong>${title}</strong></div>`;
  if (v.removed_early) return `<div class="fb-video">${head}<p class="faint fb-small">Removed before it was three days old, so it is left out.</p></div>`;
  const tone = v.vs_usual == null ? "" : v.vs_usual >= 1.5 ? "ok" : v.vs_usual <= 0.6 ? "err" : "";
  const facts = [
    ["Views at 3 days", num(v.views_72h)],
    ["Stayed past the start", pct(v.stayed_past_start)],
    ["Watch time", v.watch_seconds == null ? "–" : `${v.watch_seconds.toFixed(1)}s of ${Math.round(v.length_seconds)}s`],
    ["Saves", num(v.saves)],
    ["Sends", num(v.sends)],
  ];
  return `<div class="fb-video">${head}
    <div class="row-wrap fb-small">${v.vs_usual == null ? "" : pill([tone, `${v.vs_usual}× usual`])}${v.kind ? pill(["", kindName(v.kind)]) : ""}</div>
    <dl class="fb-facts">${facts.map(([k, x]) => `<div><dt>${k}</dt><dd class="num">${x}</dd></div>`).join("")}</dl>
    ${note?.worked ? `<p class="fb-text"><b class="fb-good">Worked</b> ${esc(note.worked)}</p>` : ""}
    ${note?.didnt ? `<p class="fb-text"><b class="fb-bad">Didn't</b> ${esc(note.didnt)}</p>` : ""}
  </div>`;
}

function batch(review, b) {
  const range = b.usual_range ? ` Batches this size usually land between ${num(b.usual_range[0])} and ${num(b.usual_range[1])}.` : "";
  return `<details class="panel fb-batch">
    <summary><span class="fb-batch-name">${esc(b.name)}</span>${b.verdict ? pill(VERDICT[b.verdict]) : ""}
      <span class="muted fb-small">${b.videos.length} videos, middle one ${num(b.median_views_72h)} views at 3 days, ${b.over_10k} above 10K</span></summary>
    <p class="faint fb-small">${range}</p>
    ${b.videos.map((v) => video(v, review.notes[v.id])).join("")}
  </details>`;
}

function reviewHtml(r) {
  if (r.status !== "done")
    return `<div class="panel"><p class="muted">${r.status === "failed" ? "This review could not be finished" : r.retry_at ? "Paused, it tries again by itself" : "Claude is looking at every video now. This takes a few minutes per batch"}${r.error ? `: ${esc(r.error)}` : "."}</p></div>`;
  const kinds = Object.entries(r.kinds).sort((a, b) => b[1].median_views_72h - a[1].median_views_72h);
  return `
    <div class="panel stack-sm"><h2 class="panel-title">Result</h2><p class="fb-text">${esc(r.summary)}</p>
      <div class="split-equal">
        <div><b class="fb-good">What worked</b>${r.worked.length ? list(r.worked) : `<p class="muted">Nothing clear.</p>`}</div>
        <div><b class="fb-bad">What didn't</b>${r.didnt.length ? list(r.didnt) : `<p class="muted">Nothing clear.</p>`}</div>
      </div></div>
    <h2 class="panel-title">Suggested changes</h2>
    ${r.suggestions.length ? `<div class="fb-cards">${r.suggestions.map((s) => card(r, s)).join("")}</div>` : `<div class="panel"><p class="muted">No change suggested. Nothing stood out clearly enough from normal luck.</p></div>`}
    <h2 class="panel-title">Every video</h2>
    ${r.batches.map((b) => batch(r, b)).join("")}
    <details class="panel"><summary class="fb-batch-name">Results per kind of story</summary>
      <p class="faint fb-small">From the last ${r.pool.length} finished batches, views at 3 days.</p>
      ${kinds.map(([k, s]) => `<div class="row-between fb-kind"><span>${kindName(k)}</span><span class="muted num">${num(s.median_views_72h)} middle, ${pct(s.share_over_10k)} above 10K, ${s.videos} videos</span></div>`).join("")}
    </details>`;
}

export function renderFeedback(container, ctx) {
  const page = ctx.state.feedback;
  if (!page) {
    container.innerHTML = `<div class="empty"><h3>Loading Feedback…</h3></div>`;
    return;
  }
  const { status, reviews, rules, mix } = page;
  const shown = reviews.find((r) => r.id === openReview) || reviews[0];
  const clock = status.working
    ? "A review is being made now."
    : status.requested
      ? "A review starts within a minute or two."
      : status.enabled
        ? `Next review: ${day(status.next_at)}, if a new batch is three days old by then.`
        : "The automatic review is off.";
  container.innerHTML = `
    <div class="page-head">
      <div><h1 class="page-title">Feedback</h1>
        <p class="page-sub">What worked in the batches that are at least three days old, and what to change next. Nothing changes until you approve it.</p></div>
      <div class="page-actions"><button class="btn btn-secondary" id="fb-now" ${status.working || status.requested ? "disabled" : ""}>Review now</button></div>
    </div>
    <div class="stack-lg fb">
      <div class="panel stack-sm">
        <label class="toggle-row" style="border:none;padding:0;"><span>Review by itself every ${status.every_days} days</span>
          <input type="checkbox" id="fb-on" ${status.enabled ? "checked" : ""} /></label>
        <p class="muted fb-small">${esc(clock)} ${status.waiting.length ? `Waiting to be reviewed: ${esc(status.waiting.join(", "))}.` : ""} ${status.synced_at ? `Results copied ${day(status.synced_at)}.` : ""}</p>
      </div>
      ${reviews.length > 1 ? `<label class="field"><span>Review</span><select id="fb-pick">${reviews.map((r) => `<option value="${r.id}" ${r === shown ? "selected" : ""}>${day(r.started_at)}: ${esc(r.batches.map((b) => b.name).join(", "))}</option>`).join("")}</select></label>` : ""}
      ${shown ? reviewHtml(shown) : `<div class="empty"><h3>No review yet</h3><p>Press Review now to make the first one.</p></div>`}
      <div class="panel stack-sm"><h2 class="panel-title">In use now</h2>
        <p class="muted fb-text">Mix per batch: ${Object.entries(mix).map(([k, n]) => `${n} ${esc(kindName(k).toLowerCase())}`).join(", ")}.</p>
        ${rules.length ? list(rules.map((r) => `${AREAS[r.area]}: ${r.text}`)) : `<p class="muted fb-text">No approved rules yet.</p>`}
      </div>
    </div>`;

  const call = async (method, path, body, done) => {
    try {
      const got = await api(method, path, body);
      if (got.reviews) ctx.setFeedback(got);
      else await ctx.refreshFeedback();
      ctx.toast(done, "ok");
    } catch (err) {
      ctx.toast(err.message, "err");
    }
    // Keep the open batches and the place on the page.
    const open = [...container.querySelectorAll("details")].map((d) => d.open);
    const top = container.scrollTop;
    renderFeedback(container, ctx);
    container.querySelectorAll("details").forEach((d, i) => (d.open = !!open[i]));
    container.scrollTop = top;
  };
  container.querySelector("#fb-now").addEventListener("click", () => call("POST", "/api/feedback/request", undefined, "Review requested"));
  container.querySelector("#fb-on").addEventListener("change", (e) =>
    call("PUT", "/api/feedback/settings", { enabled: e.target.checked }, e.target.checked ? "Automatic review on" : "Automatic review off"));
  container.querySelector("#fb-pick")?.addEventListener("change", (e) => {
    openReview = e.target.value;
    renderFeedback(container, ctx);
  });
  container.querySelectorAll("[data-do]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const { do: action, key } = btn.dataset;
      if (action === "edit") {
        editing.has(key) ? editing.delete(key) : editing.add(key);
        return renderFeedback(container, ctx);
      }
      const text = container.querySelector(`[data-edit="${key}"]`)?.value || "";
      btn.disabled = true;
      editing.delete(key);
      call("POST", `/api/feedback/reviews/${key}`, { action, text }, { approve: "Approved. The next batch uses it.", skip: "Skipped", undo: "Undone" }[action]);
    }));
}
