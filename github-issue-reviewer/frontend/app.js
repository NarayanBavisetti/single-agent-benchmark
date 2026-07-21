// Frontend for the GitHub Issue Reviewer backend.
//
// Talks to two backend endpoints:
//   GET  /api/agents  -> list frameworks (checkboxes)
//   POST /api/review  -> Server-Sent Events stream of normalized TraceEvents
//
// EventSource can't POST, so we read the SSE stream from a fetch() body with a
// small line parser.

// --- API base ---------------------------------------------------------------
// Default to the backend's dev port; allow ?api=... override.
const params = new URLSearchParams(location.search);
const API_BASE = (params.get("api") || "http://localhost:8000").replace(/\/$/, "");

const $ = (id) => document.getElementById(id);
$("apiBase").textContent = API_BASE;
$("apiBaseCfg").textContent = API_BASE;

const agentsEl = $("agents");
const statusEl = $("status");
const gridEl = $("grid");
const issueCardEl = $("issueCard");
const runBtn = $("runBtn");

let AGENTS = []; // [{id, framework, implemented, lines_of_code}]
const cards = {}; // agent id -> { root, trace, verdict, metrics }

// --- helpers ----------------------------------------------------------------
function setStatus(text, cls = "") {
  statusEl.className = "status " + cls;
  statusEl.innerHTML = text;
}

function el(tag, cls, html) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (html != null) n.innerHTML = html;
  return n;
}

function selectedAgents() {
  return [...agentsEl.querySelectorAll("input:checked")].map((i) => i.value);
}

// --- load agent list --------------------------------------------------------
async function loadAgents() {
  try {
    const res = await fetch(`${API_BASE}/api/agents`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    AGENTS = data.agents || [];
    renderAgentPicks();
  } catch (err) {
    agentsEl.innerHTML = "";
    setStatus(
      `Could not reach backend at <code>${API_BASE}</code> (${err.message}). ` +
        `Is it running? <code>uvicorn main:app --port 8000</code>`,
      "err"
    );
  }
}

function renderAgentPicks() {
  agentsEl.innerHTML = "";
  for (const a of AGENTS) {
    const label = el("label", "agent-pick" + (a.implemented ? "" : " off"));
    const cb = el("input");
    cb.type = "checkbox";
    cb.value = a.id;
    cb.checked = a.implemented; // default: run the implemented ones
    label.appendChild(cb);
    label.appendChild(el("span", null, a.framework));
    label.appendChild(
      el(
        "span",
        "badge " + (a.implemented ? "impl" : "stub"),
        a.implemented ? "ready" : "stub"
      )
    );
    label.appendChild(el("span", "loc", `${a.lines_of_code} LOC`));
    agentsEl.appendChild(label);
  }
}

// --- render one agent card --------------------------------------------------
function makeCard(agentId) {
  const spec = AGENTS.find((a) => a.id === agentId) || { framework: agentId };
  const root = el("div", "card");
  root.appendChild(
    el(
      "h3",
      null,
      `<span class="spinner"></span>${spec.framework}`
    )
  );
  const meta = el("div", "meta", "running…");
  const trace = el("div", "trace");
  root.appendChild(meta);
  root.appendChild(trace);
  gridEl.appendChild(root);
  const card = { root, meta, trace, header: root.querySelector("h3") };
  cards[agentId] = card;
  return card;
}

function pushEvent(agentId, ev) {
  const card = cards[agentId] || makeCard(agentId);
  const kind = ev.kind || "info";
  let text;
  if (kind === "tool_call") {
    text = `<span class="k">→ tool</span> ${ev.tool_name || ""} ${
      ev.detail ? `<span class="k">${ev.detail}</span>` : ""
    }`;
  } else if (kind === "verdict") {
    text = `<span class="k">✓ verdict</span>`;
  } else {
    text = `<span class="k">${kind}</span> ${ev.detail || ev.message || ""}`;
  }
  const line = el("div", "ev " + (kind === "tool_call" ? "tool" : kind), text);
  card.trace.appendChild(line);
  card.trace.scrollTop = card.trace.scrollHeight;
}

function finishCard(agentId, msg) {
  const card = cards[agentId] || makeCard(agentId);
  const m = msg.metrics || {};
  card.header.innerHTML = `${m.framework || agentId}`;

  // verdict block
  const v = msg.verdict;
  if (msg.error) {
    card.root.appendChild(el("div", "verdict none", `⚠︎ ${msg.error}`));
  } else if (v && v.culprit_commit) {
    card.root.appendChild(
      el(
        "div",
        "verdict",
        `Culprit commit <code>${(v.culprit_commit || "").slice(0, 10)}</code>` +
          (v.summary ? `<br/><span class="muted">${v.summary}</span>` : "")
      )
    );
  } else {
    const summary = (v && (v.summary || v.reasoning)) || "No culprit identified.";
    card.root.appendChild(el("div", "verdict none", summary));
  }

  // metrics row
  card.meta.textContent = "";
  const row = el("div", "metrics");
  row.innerHTML =
    `<span><b>${m.tool_call_count ?? 0}</b> tool calls</span>` +
    `<span><b>${m.wall_time ?? "?"}</b>s</span>` +
    `<span><b>${m.lines_of_code ?? "?"}</b> LOC</span>` +
    `<span>${m.found_culprit ? "🎯 found" : "— no culprit"}</span>`;
  card.root.appendChild(row);
}

// --- SSE line parser over fetch body ----------------------------------------
async function streamReview(issueUrl, agents) {
  const res = await fetch(`${API_BASE}/api/review`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ issue_url: issueUrl, agents }),
  });

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const j = await res.json();
      detail = j.detail || detail;
    } catch (_) {}
    throw new Error(detail);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    // SSE frames are separated by a blank line; each "data:" line carries JSON.
    let idx;
    while ((idx = buffer.indexOf("\n\n")) !== -1) {
      const frame = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 2);
      for (const raw of frame.split("\n")) {
        const line = raw.trimStart();
        if (!line.startsWith("data:")) continue;
        const json = line.slice(5).trim();
        if (!json) continue;
        try {
          handleMessage(JSON.parse(json));
        } catch (e) {
          console.warn("bad SSE payload", json, e);
        }
      }
    }
  }
}

function handleMessage(msg) {
  switch (msg.type) {
    case "run_started": {
      const i = msg.issue || {};
      issueCardEl.innerHTML =
        `<div class="issue-card">` +
        `<a href="${i.url}" target="_blank">${i.repo} #${i.number}</a> — ${i.title || ""}` +
        `<div class="muted">Running: ${(msg.agents || []).join(", ")}</div>` +
        `</div>`;
      for (const id of msg.agents || []) makeCard(id);
      break;
    }
    case "event":
      pushEvent(msg.agent, msg.event || {});
      break;
    case "error":
      pushEvent(msg.agent, { kind: "error", message: msg.message });
      break;
    case "agent_done":
      finishCard(msg.agent, msg);
      break;
    case "done":
      setStatus("Done.", "done");
      runBtn.disabled = false;
      break;
    default:
      // ignore unknown message types
      break;
  }
}

// --- run --------------------------------------------------------------------
async function run() {
  const issueUrl = $("issueUrl").value.trim();
  const agents = selectedAgents();
  if (!issueUrl) return setStatus("Enter a GitHub issue URL first.", "err");
  if (!agents.length) return setStatus("Select at least one agent.", "err");

  // reset UI
  gridEl.innerHTML = "";
  issueCardEl.innerHTML = "";
  for (const k of Object.keys(cards)) delete cards[k];
  runBtn.disabled = true;
  setStatus(`<span class="spinner"></span>Reviewing…`);

  try {
    await streamReview(issueUrl, agents);
  } catch (err) {
    setStatus(`Error: ${err.message}`, "err");
    runBtn.disabled = false;
  }
}

runBtn.addEventListener("click", run);
$("issueUrl").addEventListener("keydown", (e) => {
  if (e.key === "Enter") run();
});

loadAgents();
