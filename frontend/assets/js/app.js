/* AskOwl AI app: auth, navigation and one loader per screen. */

// ---------------- Auth ----------------
let authMode = "login";

function setAuthMode(mode) {
  authMode = mode;
  $("auth").classList.toggle("signup", mode === "signup");
  document.querySelectorAll(".seg [data-mode]").forEach(b => b.classList.toggle("on", b.dataset.mode === mode));
  $("authBtn").textContent = mode === "signup" ? "Create account" : "Log in";
  $("authForm").password.autocomplete = mode === "signup" ? "new-password" : "current-password";
  $("authErr").textContent = "";
}

async function submitAuth(e) {
  e.preventDefault();
  const f = e.target, err = $("authErr");
  const email = f.email.value.trim(), password = f.password.value;
  err.textContent = "";
  if (!email || !email.includes("@")) return (err.textContent = "Enter a valid email.");
  if (password.length < (authMode === "signup" ? 8 : 1)) return (err.textContent = "Password must be at least 8 characters.");
  if (authMode === "signup" && f.business_name.value.trim().length < 2) return (err.textContent = "Enter your business name.");
  $("authBtn").disabled = true;
  try {
    const s = authMode === "signup"
      ? await api("/api/auth/signup", {method: "POST", json: {business_name: f.business_name.value.trim(), name: f.name.value.trim(), email, password}})
      : await api("/api/auth/login", {method: "POST", json: {email, password}});
    session.set(s);
    f.reset();
    startApp();
  } catch (ex) { err.textContent = ex.message; }
  $("authBtn").disabled = false;
}

function showAuth() {
  $("app").classList.add("hidden");
  $("auth").classList.remove("hidden");
  api("/api/info").then(i => $("demoHint").classList.toggle("hidden", !i.demo_login)).catch(() => {});
}

// ---------------- Navigation ----------------
const loaders = {};
let current = "overview";

function go(view) {
  current = view;
  document.querySelectorAll("#nav a").forEach(a => a.classList.toggle("on", a.dataset.view === view));
  document.querySelectorAll(".view").forEach(v => v.classList.toggle("hidden", v.dataset.view !== view));
  try { history.replaceState(null, "", "#" + view); } catch {}
  loaders[view]?.();
}

function startApp() {
  const s = session.get();
  if (!s) return showAuth();
  $("auth").classList.add("hidden");
  $("app").classList.remove("hidden");
  $("orgName").textContent = s.org.name;
  $("userEmail").textContent = s.user.email;
  document.title = `${s.org.name} – AskOwl AI`;
  const start = location.hash.slice(1);
  go(loaders[start] ? start : "overview");
  refreshBadge();
}

async function refreshBadge() {
  try {
    const st = await api("/api/stats");
    const n = st.tickets.open_handoffs;
    $("openBadge").textContent = n;
    $("openBadge").classList.toggle("hidden", !n);
  } catch {}
}

// ---------------- Overview ----------------
loaders.overview = async () => {
  const [st, docs, cases, recent] = await Promise.all([
    api("/api/stats"), api("/api/documents"), api("/api/eval/cases"), api("/api/tickets?limit=500"),
  ]);
  const t = st.tickets, e = st.eval;
  $("k-total").textContent = t.total;
  $("k-res").textContent = t.total ? pct(t.ai_resolution_rate) : "–";
  $("k-res-sub").textContent = t.total ? `${t.ai_resolved} of ${t.total}` : "no conversations yet";
  $("k-open").textContent = t.open_handoffs;
  $("k-acc").textContent = e ? pct(e.accuracy) : "–";
  $("k-acc-sub").textContent = e ? `${e.total} test questions` : "run tests to score";
  if (e) {
    $("k-cost").textContent = usd(e.cost.blended_cost_per_call);
    $("k-cost-sub").textContent = `vs ${usd(e.cost.human_cost_per_call)} human only`;
  }
  $("st-docs").classList.toggle("done", docs.length > 0);
  $("st-try").classList.toggle("done", t.total > 0);
  $("st-test").classList.toggle("done", !!e && cases.length > 0);
  $("st-live").classList.toggle("done", recent.some(x => x.channel === "web" || x.channel === "voice"));
};

// ---------------- Knowledge base ----------------
loaders.knowledge = async () => {
  const docs = await api("/api/documents");
  $("docTable").querySelector("tbody").innerHTML = docs.length ? docs.map(d => `
    <tr><td>${esc(d.filename)}</td><td>${d.chunk_count}</td><td>${(d.chars / 1000).toFixed(1)}k chars</td><td>${when(d.created_at)}</td>
    <td><button class="danger" data-del="${d.id}" data-name="${esc(d.filename)}">Remove</button></td></tr>`).join("")
    : `<tr><td colspan="5" class="muted">No documents yet. Upload your FAQs, price list, policies or manuals.</td></tr>`;
};

async function uploadFiles(fileList) {
  if (!fileList.length) return;
  const form = new FormData();
  [...fileList].forEach(f => form.append("files", f));
  $("uploadMsg").innerHTML = `<p class="muted">Uploading ${fileList.length} file(s)…</p>`;
  try {
    const r = await api("/api/documents", {method: "POST", form});
    const errs = r.errors.map(e => `<div class="err">${esc(e.filename)}: ${esc(e.error)}</div>`).join("");
    $("uploadMsg").innerHTML = `<p class="muted">Added ${r.added.length} file(s).</p>${errs}`;
  } catch (ex) { $("uploadMsg").innerHTML = `<div class="err">${esc(ex.message)}</div>`; }
  $("fileInput").value = "";
  loaders.knowledge();
}

// ---------------- Playground ----------------
async function ask(e) {
  e.preventDefault();
  const q = $("q").value.trim();
  if (!q) return ($("answer").innerHTML = `<div class="err">Type a question first.</div>`);
  const btn = e.target.querySelector("button"); btn.disabled = true;
  try {
    const a = await api("/api/ask", {method: "POST", json: {question: q}});
    const tag = a.handoff ? `<span class="tag warn">Goes to your team</span>` : `<span class="tag ok">Answered by AI</span>`;
    const src = a.sources.length ? `Source: ${esc(a.sources[0].section)} (${esc(a.sources[0].source)})` : "";
    $("answer").innerHTML = `<div class="bubble">${tag} <span class="muted small">ticket #${a.ticket_id} · confidence ${a.confidence} · ${a.mode} search</span>\n\n${esc(a.answer)}</div><div class="muted small" style="margin-top:6px">${src}</div>`;
    refreshBadge();
  } catch (ex) { $("answer").innerHTML = `<div class="err">${esc(ex.message)}</div>`; }
  btn.disabled = false;
}

// ---------------- Tickets ----------------
let ticketStatus = "handoff";
const STATUS = {ai_resolved: ["ok", "AI solved"], handoff: ["warn", "Needs your team"], closed: ["gray", "Closed"]};

loaders.tickets = async () => {
  const rows = await api(`/api/tickets?limit=200${ticketStatus ? "&status=" + ticketStatus : ""}`);
  $("ticketTable").querySelector("tbody").innerHTML = rows.length ? rows.map(t => {
    const [cls, label] = STATUS[t.status] || ["gray", t.status];
    const action = t.status === "handoff" ? `<button class="ghost" data-close="${t.id}">Mark done</button>`
      : t.status === "closed" ? `<button class="link" data-reopen="${t.id}">Reopen</button>` : "";
    return `<tr><td>${t.id}</td><td class="small">${when(t.created_at)}</td><td>${esc(t.channel)}${t.caller ? `<div class="muted small">${esc(t.caller)}</div>` : ""}</td>
      <td>${esc(t.question)}<div class="reply">${esc(t.answer.slice(0, 180))}${t.answer.length > 180 ? "…" : ""}</div>${t.note ? `<div class="reply">Note: ${esc(t.note)}</div>` : ""}</td>
      <td><span class="tag ${cls}">${label}</span></td><td>${action}</td></tr>`;
  }).join("") : `<tr><td colspan="6" class="muted">Nothing here.</td></tr>`;
};

async function setTicket(id, status) {
  const note = status === "closed" ? (prompt("Add a note (optional), e.g. 'Called back, fixed':") ?? null) : "";
  if (note === null) return;
  await api(`/api/tickets/${id}`, {method: "PATCH", json: {status, note}});
  toast(status === "closed" ? "Ticket closed" : "Ticket reopened");
  loaders.tickets(); refreshBadge();
}

// ---------------- Evals ----------------
loaders.evals = async () => {
  const [cases, latest] = await Promise.all([api("/api/eval/cases"), api("/api/eval/latest")]);
  const results = {};
  (latest.rows || []).forEach(r => (results[r.case_id] = r));
  $("evalMeta").textContent = latest.run_at
    ? `Last run ${when(latest.run_at)} · accuracy ${pct(latest.accuracy)} · made-up answers ${pct(latest.hallucination_rate)} · solved by AI ${pct(latest.ai_resolution_rate)}`
    : "No test run yet.";
  $("evalTable").querySelector("tbody").innerHTML = cases.length ? cases.map(c => {
    const r = results[c.id];
    const expect = c.should_handoff ? `<span class="tag warn">to a person</span>` : esc(c.expected_keywords.join(", ") || "any answer");
    const res = !r ? `<span class="muted small">not run</span>` : r.correct ? `<span class="tag ok">Pass</span>` : `<span class="tag bad">Fail</span><div class="reply">${esc(r.reason)}</div>`;
    return `<tr><td>${esc(c.question)}</td><td class="small">${expect}</td><td>${res}</td><td class="reply">${r ? esc(r.answer.slice(0, 140)) : ""}</td>
      <td><button class="danger" data-delcase="${c.id}">✕</button></td></tr>`;
  }).join("") : `<tr><td colspan="5" class="muted">No test questions yet. Add a few above.</td></tr>`;
};

async function addCase(e) {
  e.preventDefault();
  const f = e.target;
  const question = f.question.value.trim();
  if (!question) return toast("Write a question first");
  await api("/api/eval/cases", {method: "POST", json: {
    question, should_handoff: f.handoff.checked,
    expected_keywords: f.keywords.value.split(",").map(s => s.trim()).filter(Boolean),
  }});
  f.reset(); loaders.evals();
}

async function runEval() {
  $("runEval").disabled = true; $("runEval").textContent = "Running…";
  try { const r = await api("/api/eval/run", {method: "POST"}); toast(`Accuracy ${pct(r.accuracy)} on ${r.total} questions`); await loaders.evals(); }
  catch (ex) { toast(ex.message); }
  $("runEval").disabled = false; $("runEval").textContent = "Run all tests";
}

// ---------------- Install ----------------
loaders.install = async () => {
  const s = await api("/api/settings");
  $("snippet").textContent = s.widget_snippet;
  $("webhook").textContent = s.voice_webhook_url;
  $("widgetTest").href = s.widget_test_page;
};

// ---------------- Invoices ----------------
loaders.invoices = async () => {
  if (!$("inv").value) $("inv").value = (await api("/api/invoice/sample")).text;
};

function renderInvoice(r) {
  if (r.error) return ($("invOut").innerHTML = `<div class="err">${esc(r.error)}</div>`);
  const rows = r.flags.map(f => `<tr><td><span class="tag bad">${esc(f.type.replaceAll("_", " "))}</span></td><td>${esc(f.item)}<div class="reply">${esc(f.message)}</div></td><td class="money">${usd(f.overcharge)}</td></tr>`).join("");
  $("invOut").innerHTML = `<div class="bubble" style="white-space:normal">
    <div class="title-row"><div>${esc(r.vendor)} · ${esc(r.invoice_number)}<div class="reply">Billed ${usd(r.billed_total)} → should be ${usd(r.expected_total)}</div></div>
    <div style="text-align:right"><div class="savings">${usd(r.potential_savings)}</div><div class="reply">potential overcharge</div></div></div>
    ${r.flags.length ? `<table style="margin-top:10px"><thead><tr><th>Issue</th><th>Detail</th><th>Amount</th></tr></thead><tbody>${rows}</tbody></table>` : `<p><span class="tag ok">Approved</span> No issues found.</p>`}</div>`;
}

// ---------------- Settings ----------------
loaders.settings = async () => {
  const s = await api("/api/settings");
  const f = $("settingsForm");
  f.name.value = s.name; f.greeting.value = s.greeting; f.greeting.placeholder = s.default_greeting;
  f.handoff_number.value = s.handoff_number; f.widget_color.value = s.widget_color;
  $("engine").innerHTML = `Answers: <b>${esc(s.ai_mode)}</b><br>Search: <b>${esc(s.search_mode)}</b>`;
};

async function saveSettings(e) {
  e.preventDefault();
  const f = e.target;
  try {
    const s = await api("/api/settings", {method: "PATCH", json: {
      name: f.name.value.trim(), greeting: f.greeting.value, handoff_number: f.handoff_number.value.trim(), widget_color: f.widget_color.value,
    }});
    const sess = session.get(); sess.org.name = s.name; session.set(sess); $("orgName").textContent = s.name;
    $("settingsMsg").textContent = "Saved."; setTimeout(() => ($("settingsMsg").textContent = ""), 2000);
  } catch (ex) { $("settingsMsg").textContent = ex.message; }
}

// ---------------- Wiring ----------------
document.querySelectorAll(".seg [data-mode]").forEach(b => (b.onclick = () => setAuthMode(b.dataset.mode)));
$("authForm").onsubmit = submitAuth;
$("authForm").addEventListener("input", () => ($("authErr").textContent = ""));
$("logout").onclick = () => { session.clear(); showAuth(); };
window.addEventListener("askowl:logout", showAuth);

document.querySelectorAll("#nav a").forEach(a => (a.onclick = () => go(a.dataset.view)));
document.addEventListener("click", async (e) => {
  const t = e.target.closest("[data-go],[data-del],[data-close],[data-reopen],[data-delcase],[data-copy],[data-status]");
  if (!t) return;
  try {
    if (t.dataset.go) go(t.dataset.go);
    else if (t.dataset.del) {
      if (!confirm(`Remove ${t.dataset.name}? The assistant will stop using it.`)) return;
      await api(`/api/documents/${t.dataset.del}`, {method: "DELETE"}); toast("Removed"); loaders.knowledge();
    }
    else if (t.dataset.close) await setTicket(t.dataset.close, "closed");
    else if (t.dataset.reopen) await setTicket(t.dataset.reopen, "handoff");
    else if (t.dataset.delcase) { await api(`/api/eval/cases/${t.dataset.delcase}`, {method: "DELETE"}); loaders.evals(); }
    else if (t.dataset.copy) { await navigator.clipboard.writeText($(t.dataset.copy).textContent); toast("Copied"); }
    else if ("status" in t.dataset) {
      ticketStatus = t.dataset.status;
      document.querySelectorAll("#ticketFilter button").forEach(b => b.classList.toggle("on", b === t));
      loaders.tickets();
    }
  } catch (ex) { toast(ex.message); }
});

$("fileInput").onchange = (e) => uploadFiles(e.target.files);
const drop = $("drop");
["dragenter", "dragover"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", e => uploadFiles(e.dataTransfer.files));

$("askForm").onsubmit = ask;
$("q").addEventListener("input", () => { if ($("answer").querySelector(".err")) $("answer").innerHTML = ""; });
$("caseForm").onsubmit = (e) => addCase(e).catch(ex => toast(ex.message));
$("runEval").onclick = runEval;
$("settingsForm").onsubmit = saveSettings;
$("invBtn").onclick = async () => {
  try { renderInvoice(await api("/api/invoice/check", {method: "POST", json: {text: $("inv").value}})); }
  catch (ex) { $("invOut").innerHTML = `<div class="err">${esc(ex.message)}</div>`; }
};
$("invFile").onchange = async (e) => {
  const f = e.target.files[0]; if (!f) return;
  const form = new FormData(); form.append("file", f);
  try { renderInvoice(await api("/api/invoice/upload", {method: "POST", form})); }
  catch (ex) { $("invOut").innerHTML = `<div class="err">${esc(ex.message)}</div>`; }
  e.target.value = "";
};

// Catch-all so a failed screen load shows a message instead of failing silently.
for (const k of Object.keys(loaders)) {
  const fn = loaders[k];
  loaders[k] = () => fn().catch(ex => { if (ex.status !== 401) toast(ex.message); });
}

session.get() ? startApp() : showAuth();
