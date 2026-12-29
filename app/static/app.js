import { ApiError, api, getToken, setToken } from "./api.js";
import { renderOS } from "./views/os.js";
import { openPlannerDrawer, renderPlanner } from "./views/planner.js";
import { renderRuns } from "./views/runs.js";
import { renderFeedback } from "./views/feedback.js";
import { renderNews } from "./views/news.js";
import { renderVoice } from "./views/voice.js";
import { renderScreenshots } from "./views/screenshots.js";
import { renderTestBench } from "./views/testbench.js";

const VIEWS = {
  os: renderOS,
  planner: renderPlanner,
  runs: renderRuns,
  feedback: renderFeedback,
  news: renderNews,
  voice: renderVoice,
  screenshots: renderScreenshots,
  testbench: renderTestBench,
};

const state = {
  view: "runs",
  health: null,
  brain: null,
  planner: null,
  feedback: null,
  runs: [],
  packs: [],
  pendingRunSeed: null,
  testBenchSeed: null,
};

const stage = document.getElementById("stage");
const rail = document.getElementById("rail");
const drawerBackdrop = document.getElementById("drawer-backdrop");
const drawer = document.getElementById("drawer");
const authModal = document.getElementById("auth-modal");
const authForm = document.getElementById("auth-form");
const authInput = document.getElementById("auth-token-input");
const authError = document.getElementById("auth-error");

function toast(msg, kind = "") {
  const stack = document.getElementById("toasts");
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = msg;
  stack.appendChild(el);
  setTimeout(() => el.remove(), 3400);
}

function openDrawer(html, bind) {
  drawer.innerHTML = html;
  drawerBackdrop.classList.remove("hidden");
  if (bind) bind(drawer);
}

function closeDrawer() {
  drawerBackdrop.classList.add("hidden");
  drawer.innerHTML = "";
}

drawerBackdrop.addEventListener("click", (e) => {
  if (e.target === drawerBackdrop) closeDrawer();
});

function showAuth(message = "") {
  authInput.value = getToken();
  if (message) {
    authError.textContent = message;
    authError.classList.remove("hidden");
  } else {
    authError.classList.add("hidden");
  }
  authModal.classList.remove("hidden");
  setTimeout(() => authInput.focus(), 40);
}

function hideAuth() {
  authModal.classList.add("hidden");
}

async function refreshHealth() {
  try {
    state.health = await api("GET", "/health");
    const dot = document.getElementById("status-dot");
    const label = document.getElementById("status-label");
    const meta = document.getElementById("status-meta");
    const tally = document.getElementById("tally-dot");
    dot.className = "status-dot " + (state.health.token_set ? "ok" : "warn");
    label.textContent = state.health.busy ? "Capturing screenshots" : state.health.token_set ? "Studio online" : "Token not set";
    meta.textContent = state.health.version || "recordly-studio";
    tally.classList.toggle("busy", !!state.health.busy);
  } catch {
    document.getElementById("status-dot").className = "status-dot err";
    document.getElementById("status-label").textContent = "Server unreachable";
  }
}

async function refreshPlanner() {
  state.planner = await api("GET", "/api/planner");
  document.getElementById("nav-planner-count").textContent = String(
    state.planner.items.filter((i) => i.stage !== "published").length,
  );
}

async function refreshRuns() {
  const [runs, packs] = await Promise.all([api("GET", "/api/runs"), api("GET", "/api/packs")]);
  state.runs = runs || [];
  state.packs = packs || [];
  document.getElementById("nav-runs-count").textContent = String(state.runs.length);
}

async function refreshBrain() {
  const res = await api("GET", "/api/brain");
  state.brain = res.brain;
}

async function refreshFeedback() {
  setFeedback(await api("GET", "/api/feedback"));
}

function setFeedback(page) {
  state.feedback = page;
  document.getElementById("nav-feedback-count").textContent = String(
    page.reviews.flatMap((r) => r.suggestions).filter((s) => s.status === "open").length,
  );
}

async function loadAll() {
  await refreshHealth();
  try {
    await Promise.all([refreshBrain(), refreshPlanner(), refreshRuns(), refreshFeedback()]);
    hideAuth();
    render();
  } catch (err) {
    if (err instanceof ApiError && (err.status === 401 || err.status === 503)) {
      showAuth(err.status === 503 ? err.message : "Enter your RECORDLY_TOKEN to connect.");
    } else {
      toast(err.message, "err");
    }
  }
}

const ctx = {
  state,
  toast,
  openDrawer,
  closeDrawer,
  refreshPlanner,
  refreshRuns,
  refreshBrain,
  refreshFeedback,
  setFeedback,
  render,
};

function currentRoute() {
  const raw = (location.hash || "#runs").replace(/^#/, "").split("?")[0];
  return VIEWS[raw] ? raw : "runs";
}

function render() {
  state.view = currentRoute();
  document.querySelectorAll(".nav-item").forEach((a) => {
    a.classList.toggle("active", a.dataset.view === state.view);
  });
  rail.classList.remove("open");
  VIEWS[state.view](stage, ctx);
}

// Theme toggle
function applyTheme(theme) {
  document.documentElement.setAttribute("data-theme", theme);
  localStorage.setItem("recordly_theme", theme);
  document.getElementById("theme-label").textContent = theme === "dark" ? "Paper" : "Studio";
}

applyTheme(localStorage.getItem("recordly_theme") || "dark");
document.getElementById("toggle-theme").addEventListener("click", () => {
  const cur = document.documentElement.getAttribute("data-theme");
  applyTheme(cur === "dark" ? "light" : "dark");
});

// Auth modal
document.getElementById("open-auth").addEventListener("click", () => showAuth());
document.getElementById("auth-cancel").addEventListener("click", hideAuth);
authForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  setToken(authInput.value);
  await loadAll();
});

// Quick new item & mobile nav
document.getElementById("quick-new-item").addEventListener("click", () => openPlannerDrawer(ctx));
document.getElementById("mobile-new-item").addEventListener("click", () => openPlannerDrawer(ctx));
document.getElementById("open-rail").addEventListener("click", () => rail.classList.add("open"));
document.getElementById("close-rail").addEventListener("click", () => rail.classList.remove("open"));

// Keyboard shortcuts (when not typing in an input)
window.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    closeDrawer();
    hideAuth();
    return;
  }
  const tag = document.activeElement?.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.key === "n" || e.key === "N") {
    e.preventDefault();
    openPlannerDrawer(ctx);
  }
});

window.addEventListener("hashchange", render);

loadAll();
setInterval(refreshHealth, 15000);
