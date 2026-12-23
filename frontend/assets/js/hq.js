/* AskOwl HQ: the founder's control room. Uses the dashboard's login (same browser storage). */
const STATUS_TAG = {trial: "warn", trial_ended: "bad", active: "ok", past_due: "bad", canceled: "gray", early_access: "gold"};
const REASON_TAG = {"Payment failed": "bad", "Trial ended, no plan": "bad", "Never added knowledge": "gray", "Not live yet": "gray"};
const cost = n => (n > 0 && n < 0.01 ? "under $0.01" : money(n));  // tiny AI costs aren't "$0"
const money = n => "$" + Number(n || 0).toLocaleString(undefined, {minimumFractionDigits: n % 1 ? 2 : 0, maximumFractionDigits: 2});
const day = iso => iso ? new Date(iso).toLocaleDateString(undefined, {month: "short", day: "numeric"}) : "–";
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : w.endsWith("s") ? "es" : "s"}`;
function ago(iso) {
  if (!iso) return "never";
  const d = Math.floor((Date.now() - new Date(iso)) / 86400000);
  return d <= 0 ? "today" : d === 1 ? "yesterday" : d < 30 ? `${d} days ago` : day(iso);
}
let data = null, trendKey = "mrr";

// ---------- charts (plain SVG, no libraries) ----------
function lineChart(points, key) {
  const W = 640, H = 210, L = 46, R = 10, T = 14, B = 26;
  if (!points.length) return "";
  const vals = points.map(p => p[key]);
  const max = Math.max(1, ...vals) * 1.15;
  const x = i => points.length === 1 ? L + (W - L - R) / 2 : L + (i * (W - L - R)) / (points.length - 1);
  const y = v => T + (H - T - B) * (1 - v / max);
  const fmt = v => key === "mrr" ? money(Math.round(v)) : Math.round(v);
  const grid = [0, 0.5, 1].map(f => {
    const v = max * f;
    return `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" stroke="rgba(140,140,155,.22)"/><text class="axis" x="${L - 8}" y="${y(v) + 4}" text-anchor="end">${fmt(v)}</text>`;
  }).join("");
  const path = points.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)} ${y(p[key]).toFixed(1)}`).join(" ");
  const area = `${path} L${x(points.length - 1).toFixed(1)} ${y(0)} L${x(0).toFixed(1)} ${y(0)} Z`;
  const color = key === "mrr" ? "#f0b96b" : "#8e9bff";
  const dots = points.map((p, i) => `<circle cx="${x(i)}" cy="${y(p[key])}" r="${points.length < 20 ? 3.5 : 0}" fill="${color}"><title>${day(p.day + "T12:00:00")}: ${fmt(p[key])}</title></circle>`).join("");
  const step = Math.max(1, Math.ceil(points.length / 6));
  const labels = points.map((p, i) => (i % step === 0 || i === points.length - 1) && !(i !== points.length - 1 && points.length - 1 - i < step / 2)
    ? `<text class="axis" x="${x(i)}" y="${H - 6}" text-anchor="${i === points.length - 1 && points.length > 1 ? "end" : "middle"}">${day(p.day + "T12:00:00")}</text>` : "").join("");
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${key} over time">${grid}<path d="${area}" fill="${color}" opacity=".08"/><path d="${path}" fill="none" stroke="${color}" stroke-width="2.2" stroke-linejoin="round"/>${dots}${labels}</svg>`;
}

function barChart(series) {
  const W = 640, H = 120, L = 6, B = 22, n = series.length, bw = (W - L) / n;
  const max = Math.max(1, ...series.map(d => d.count));
  const y = v => (H - B) - (v / max) * (H - B - 12);
  const bars = series.map((d, i) => `<rect x="${L + i * bw + bw * .2}" y="${y(d.count)}" width="${bw * .6}" height="${(H - B) - y(d.count)}" rx="2" fill="${d.count ? "#f0b96b" : "rgba(140,140,155,.18)"}"><title>${d.date}: ${plural(d.count, "sign-up")}</title></rect>`).join("");
  const labels = [0, Math.floor(n / 2), n - 1].map(i => `<text class="axis" x="${L + i * bw + bw / 2}" y="${H - 6}" text-anchor="${i === n - 1 ? "end" : i === 0 ? "start" : "middle"}">${day(series[i].date + "T12:00:00")}</text>`).join("");
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Sign-ups per day, last 30 days">${bars}${labels}</svg>`;
}

// ---------- render ----------
function render(s) {
  const mode = {off: ["Billing off", ""], test: ["Stripe test mode", "test"], live: ["Stripe live", "live"]}[s.billing];
  $("env").innerHTML = `<span>${esc(s.health.environment === "production" ? "Production" : s.health.environment)}</span><span class="${mode[1]}">${mode[0]}</span><span>v${esc(s.health.version)}</span>`;
  $("tMrr").textContent = money(s.mrr);
  $("tPaying").textContent = s.paying;
  $("tTrials").textContent = s.trials;
  const endingSoon = s.attention.filter(a => a.reason.startsWith("Trial ends")).length;
  $("tTrialsSub").textContent = endingSoon ? `On trial · ${endingSoon} ending soon` : "On free trial";
  $("tNew").textContent = s.new_7d;
  $("tAttn").textContent = s.attention.length;
  $("tAttnBox").classList.toggle("hot", s.attention.length > 0);
  $("tConvs").textContent = (s.health.conversations_24h || 0).toLocaleString();
  $("mrr").textContent = money(s.mrr);
  $("mrrSub").textContent = s.billing === "test" ? "Test payments, not real money" : s.billing === "off" ? "Billing is off on this server" : "From active subscriptions";
  $("arr").textContent = money(s.arr);
  $("paying").textContent = s.paying;
  $("arpa").textContent = s.paying ? money(Math.round(s.mrr / s.paying * 100) / 100) : "–";
  drawTrend();

  const ended = (s.by_status.find(x => x.status === "trial_ended") || {}).count || 0;
  const soon = s.attention.filter(a => a.reason.startsWith("Trial ends")).length;
  $("sBiz").textContent = s.businesses;
  $("sBizSub").textContent = `${s.new_7d} new this week · ${s.new_30d} this month`;
  $("sTrials").textContent = s.trials;
  $("sTrialsSub").textContent = soon ? `${soon} ending within 3 days` : "none ending this week";
  $("sConv").textContent = s.conversion == null ? "–" : pct(s.conversion);
  $("sConvSub").textContent = s.conversion == null ? "no trials finished yet" : `${s.paying} of ${s.paying + ended} finished trials`;
  $("sConvs").textContent = s.conversations_30d.toLocaleString();
  $("sConvsSub").textContent = s.conversations_30d ? `${pct(s.solved_30d / s.conversations_30d)} solved by AI` : "none yet";
  $("sPhone").textContent = cost(s.phone_cost_month + s.ai_cost_month);
  $("sPhoneSub").textContent = `Phone ${cost(s.phone_cost_month)} (${s.minutes_month.toLocaleString()} min) · AI ${cost(s.ai_cost_month)} (${s.ai_replies_month.toLocaleString()} replies) · ${money(s.profit_month)} left from revenue · Trial AI ${cost(s.trial_ai_spend || 0)} of ${money(s.trial_ai_budget || 0)} budget`;

  $("funnel").innerHTML = s.funnel.map((f, i) => {
    const prev = i ? s.funnel[i - 1] : null;
    const lost = prev ? prev.count - f.count : 0;
    return `<li><span>${esc(f.step)}</span><div class="track"><div class="fill" style="width:${Math.max(f.share * 100, f.count ? 2 : 0)}%"></div></div>
      <span class="n">${f.count}<small>${pct(f.share)}</small></span>
      ${lost > 0 ? `<p class="drop">${plural(lost, "business")} stopped here</p>` : ""}</li>`;
  }).join("");

  $("attnCount").textContent = s.attention.length || "";
  $("attn").innerHTML = s.attention.length ? s.attention.map(a => `
    <li><span><button class="link-b" data-open="${a.id}">${esc(a.name)}</button> <a href="mailto:${esc(a.owner)}">${esc(a.owner)}</a></span>
      <span class="why">${esc(a.hint)}</span>
      <span class="tag ${REASON_TAG[a.reason] || "warn"}">${esc(a.reason)}</span></li>`).join("")
    : `<li class="empty">Nothing needs you right now.</li>`;

  $("signupChart").innerHTML = barChart(s.signups);
  $("sources").innerHTML = (s.sources || []).map(x => `<li><span>${esc(x.source)}</span><span class="muted">${x.signups} sign-up${x.signups === 1 ? "" : "s"} · ${x.paying} paying</span></li>`).join("") || `<li class="muted">No sign-ups yet</li>`;
  $("recent").innerHTML = s.recent.map(r => `<li><span><b>${esc(r.name)}</b> <span class="tag ${STATUS_TAG[r.status] || "gray"}">${esc(r.status_name)}</span></span><span>${ago(r.created_at)}</span></li>`).join("");

  const h = s.health;
  const on = v => v === "on" ? `<span class="dot on"></span>On` : `<span class="dot"></span>Off`;
  const rows = [
    ["Version", "v" + h.version], ["Running since", ago(h.up_since) === "today" ? "today, " + new Date(h.up_since).toLocaleTimeString(undefined, {hour: "2-digit", minute: "2-digit"}) : ago(h.up_since)],
    ["Payments", h.billing === "live" ? `<span class="dot on"></span>Live` : h.billing === "test" ? `<span class="dot test"></span>Test mode` : `<span class="dot"></span>Off`],
    ["Phone numbers", on(h.phone_numbers)], ["Email", on(h.email)], ["Answer search", esc(h.search)],
    ["Answers written by", h.answers && !h.answers.startsWith("document") ? `<span class="dot on"></span>${esc(h.answers)}` : `<span class="dot"></span>Document text (AI off)`],
    ["Spanish", h.spanish && h.spanish !== "off" ? `<span class="dot on"></span>On` : `<span class="dot"></span>Off`],
    ["Documents stored", h.documents.toLocaleString()], ["Conversations, 24 h", h.conversations_24h], ["Calls, 24 h", h.calls_24h],
  ];
  $("healthList").innerHTML = rows.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join("");
}

function drawTrend() {
  const t = data.trend;
  $("trendChart").innerHTML = lineChart(t, trendKey);
  $("trendNote").textContent = t.length < 7 ? `Recorded daily since ${day(t[0].day + "T12:00:00")}. The line fills in as days pass.` : "";
}

// Is AskOwl working for every business? Worst first: problems, then not started, setting up, working.
let workRows = [], workFilter = "";
const VERDICT = {problem: ["bad", "Problem"], not_started: ["gray", "Not started"], setting_up: ["warn", "Setting up"], working: ["good", "Working well"]};
const VERDICT_ORDER = {problem: 0, not_started: 1, setting_up: 2, working: 3};
async function loadWork() {
  const r = await api("/api/hq/businesses");
  workRows = r.businesses.sort((a, b) => VERDICT_ORDER[a.verdict] - VERDICT_ORDER[b.verdict] || (b.waiting - a.waiting) || (a.steps_done - b.steps_done));
  const n = v => workRows.filter(b => b.verdict === v).length;
  $("vAll").textContent = workRows.length; $("vProblem").textContent = n("problem"); $("vNot").textContent = n("not_started");
  $("vSetup").textContent = n("setting_up"); $("vWorking").textContent = n("working");
  drawWork();
}
function drawWork() {
  const rows = workRows.filter(b => !workFilter || b.verdict === workFilter);
  $("workTable").querySelector("tbody").innerHTML = rows.length ? rows.map(b => {
    const [tag, label] = VERDICT[b.verdict];
    const dots = b.steps.map(s => `<i class="step ${s.done ? "done" : ""}" title="${esc(s.label)}: ${s.done ? "done" : "not yet"}"></i>`).join("");
    const why = b.problems.length ? b.problems.map(p => `<span class="sub bad-t">${esc(p)}</span>`).join("")
      : b.verdict === "working" ? `<span class="sub">${b.solve_rate != null ? `AI solves ${pct(b.solve_rate)}` : "All set"}</span>`
      : `<span class="sub">Next: ${esc(b.next_step)}</span>`;
    return `<tr><td><button class="link-b" data-open="${b.id}">${esc(b.name)}</button><span class="sub">${esc(b.owner || b.slug)}</span></td>
      <td><span class="steps">${dots}</span><span class="sub">${b.steps_done} of ${b.steps.length}</span></td>
      <td>${b.widget_host ? `${esc(b.widget_host)}<span class="sub">seen ${ago(b.widget_seen_at)}</span>` : `<span class="sub">Not on a website yet</span>`}</td>
      <td class="num">${b.conversations_30d}${b.conversations_30d ? `<span class="sub">${pct(b.solved_30d / b.conversations_30d)} by AI</span>` : ""}</td>
      <td class="num">${b.waiting ? `<b class="${b.waiting_over_day ? "bad-t" : ""}">${b.waiting}</b>` : "0"}</td>
      <td><span class="tag ${tag}">${label}</span>${why}</td></tr>`;
  }).join("") : `<tr><td colspan="6" class="empty">No businesses here.</td></tr>`;
}
$("verdicts").onclick = e => {
  const b = e.target.closest("button[data-v]"); if (!b) return;
  workFilter = b.dataset.v;
  $("verdicts").querySelectorAll("button").forEach(x => x.classList.toggle("on", x === b));
  drawWork();
};
$("workTable").onclick = act;

async function loadTable() {
  const f = $("filter"), q = new URLSearchParams();
  if (f.q.value.trim()) q.set("q", f.q.value.trim());
  if (f.status.value) q.set("status", f.status.value);
  const r = await api(`/api/hq/businesses?${q}`);
  $("bizTable").querySelector("tbody").innerHTML = r.businesses.length ? r.businesses.map(row).join("")
    : `<tr><td colspan="11" class="empty">No businesses match.</td></tr>`;
}

function row(b) {
  const left = b.status === "trial" && b.days_left != null ? `<span class="sub">${b.days_left} days left</span>` : "";
  const viaStripe = b.has_subscription && (b.status === "active" || b.status === "past_due");
  const acts = viaStripe ? `<span class="sub">Managed in Stripe</span>` : [
    b.status === "trial" || b.status === "trial_ended" ? `<button data-extend="${b.id}" data-name="${esc(b.name)}">+7 days</button>` : "",
    b.status === "early_access" ? `<button data-free="0" data-id="${b.id}" data-name="${esc(b.name)}">End free access</button>`
      : `<button data-free="1" data-id="${b.id}" data-name="${esc(b.name)}">Give free access</button>`,
  ].join("");
  return `<tr>
    <td><button class="link-b" data-open="${b.id}">${esc(b.name)}</button><span class="sub">${esc(b.owner || b.slug)}</span></td>
    <td>${day(b.created_at)}</td>
    <td>${esc(b.plan_name)} <span class="tag ${STATUS_TAG[b.status] || "gray"}">${esc(b.status_name)}</span>${left}</td>
    <td class="num">${b.monthly_value ? money(b.monthly_value) : "–"}</td>
    <td class="num">${b.documents}</td>
    <td class="num">${b.conversations_30d}${b.conversations_30d ? `<span class="sub">${pct(b.solved_30d / b.conversations_30d)} by AI</span>` : ""}</td>
    <td class="num">${b.minutes_month} min${b.numbers ? `<span class="sub">${plural(b.numbers, "number")}</span>` : ""}</td>
    <td class="num">${b.ai_replies_month.toLocaleString()}<span class="sub">${b.ai_limit ? `of ${b.ai_limit.toLocaleString()}` : "no cap"}</span></td>
    <td class="num">${cost(b.cost_month)}<span class="sub ${b.monthly_value && b.profit_month < 0 ? "neg" : ""}">${b.monthly_value ? `${money(b.profit_month)} left` : "not paying"}</span></td>
    <td>${ago(b.last_activity)}</td>
    <td class="act">${acts}</td></tr>`;
}

async function act(e) {
  const o = e.target.closest("[data-open]");
  if (o) return openBusiness(+o.dataset.open);
  const b = e.target.closest("[data-extend],[data-free]");
  if (!b) return;
  try {
    if (b.dataset.extend) {
      if (!confirm(`Give ${b.dataset.name} 7 more days of free trial?`)) return;
      await api(`/api/hq/businesses/${b.dataset.extend}/extend-trial`, {method: "POST", json: {days: 7}});
      toast(`${b.dataset.name}: 7 more days`);
    } else {
      const free = b.dataset.free === "1";
      if (!confirm(free ? `Give ${b.dataset.name} free access to everything, with no limits, until you end it?` : `End free access for ${b.dataset.name}? They start a new free trial.`)) return;
      await api(`/api/hq/businesses/${b.dataset.id}/free`, {method: "POST", json: {free}});
      toast(free ? `${b.dataset.name} has free access` : `${b.dataset.name} is on a free trial`);
    }
    await load();
    if (current?.kind === "business" && current.id === +(b.dataset.extend || b.dataset.id)) openBusiness(current.id);
  } catch (ex) { toast(ex.message); }
}

function gate(title, text, btn) {
  $("main").classList.add("hidden"); $("gate").classList.remove("hidden");
  $("gateTitle").textContent = title; $("gateText").textContent = text; $("gateBtn").textContent = btn;
}

async function load() {
  data = await api("/api/hq/summary");
  render(data);
  await Promise.all([loadTable(), loadWork(), loadTodo(), loadLeads()]);
}

async function start() {
  const s = session.get();
  if (!s?.token) return gate("AskOwl HQ", "Log in with your AskOwl account first, then come back to this page.", "Log in");
  try {
    const me = await api("/api/auth/me");
    if (!me.user.platform_admin) return gate("Not available", "This page is only for the people who run AskOwl.", "Go to your dashboard");
    $("who").textContent = me.user.email;
    $("main").classList.remove("hidden");
    await load();
  } catch (ex) {
    if (ex.status === 401) return gate("AskOwl HQ", "Your login has ended. Log in again, then come back to this page.", "Log in");
    toast(ex.message);
  }
}

$("trendSeg").onclick = e => {
  const b = e.target.closest("button[data-k]"); if (!b || !data) return;
  trendKey = b.dataset.k;
  $("trendSeg").querySelectorAll("button").forEach(x => x.classList.toggle("on", x === b));
  drawTrend();
};
$("bizTable").onclick = act;
$("attn").onclick = act;
$("filter").onsubmit = e => { e.preventDefault(); loadTable().catch(ex => toast(ex.message)); };
$("filter").status.onchange = () => loadTable().catch(ex => toast(ex.message));
let searchTimer;
$("filter").q.oninput = () => { clearTimeout(searchTimer); searchTimer = setTimeout(() => loadTable().catch(() => {}), 300); };
setInterval(() => { if (!document.hidden && data) load().catch(() => {}); }, 60000);  // stays current while open
// ---------- CRM: follow-ups, leads, and one record per business ----------
const STAGE_TAG = {"New sign-up": "gray", "Trial, setting up": "warn", "Trial, live": "ok", "Paying customer": "ok", "Free access": "gold", "At risk": "bad", "Paused": "bad"};
let current = null;  // what the side panel shows: {kind: "business"|"lead", id}
const stamp = iso => iso ? new Date(iso).toLocaleString(undefined, {month: "short", day: "numeric", hour: "numeric", minute: "2-digit"}) : "";
const dueText = f => f.overdue ? `Overdue · ${day(f.due_at)}` : f.today ? "Today" : day(f.due_at);

async function loadTodo() {
  const r = await api("/api/hq/followups");
  const n = r.followups.length, urgent = r.followups.filter(f => f.overdue || f.today).length;
  $("todoCount").textContent = n || "";
  $("todoTab").textContent = urgent || "";
  $("todoList").innerHTML = n ? r.followups.map(f => `
    <li class="${f.overdue ? "late" : f.today ? "now" : ""}">
      <label class="chk"><input type="checkbox" data-done="${f.id}" aria-label="Mark done"></label>
      <span class="todo-what"><b>${esc(f.body)}</b>
        <span class="sub">${f.org_id ? `<button class="link-b" data-open="${f.org_id}">${esc(f.about)}</button>` : `<button class="link-b" data-lead="${f.lead_id}">${esc(f.about || "Lead")}</button> · lead`}</span></span>
      <span class="due">${esc(dueText(f))}</span></li>`).join("")
    : `<li class="empty">No follow-ups. Add one from a business or a lead to get a reminder here.</li>`;
}

let leadRows = [];
async function loadLeads() {
  const r = await api("/api/hq/leads");
  leadRows = r.leads;
  $("leadCount").textContent = r.leads.length || "";
  $("leadTab").textContent = r.leads.filter(l => !l.signed_up_as && Date.now() - new Date(l.created_at) < 7 * 864e5).length || "";
  if (!r.enabled) {
    $("leadNote").textContent = "Turn on the homepage chat (DEMO_BUSINESS in deploy/.env) to collect leads here.";
    $("leadTable").querySelector("tbody").innerHTML = `<tr><td colspan="5" class="empty">No homepage chat yet.</td></tr>`;
    return;
  }
  $("leadTable").querySelector("tbody").innerHTML = r.leads.length ? r.leads.map(l => `<tr>
    <td><button class="link-b" data-lead="${l.id}">${esc(l.name || l.contact)}</button><span class="sub">${l.contact.includes("@") ? `<a href="mailto:${esc(l.contact)}">${esc(l.contact)}</a>` : esc(l.contact)}</span></td>
    <td class="q"><span class="clamp">${esc(l.question)}</span></td>
    <td>${ago(l.created_at)}</td>
    <td>${l.signed_up_as ? `<span class="tag ok">Signed up</span><span class="sub">${esc(l.signed_up_as)}</span>` : `<span class="tag gray">Not yet</span>`}</td>
    <td class="act"><button data-lead="${l.id}">${l.notes ? `Notes (${l.notes})` : "Follow up"}</button></td></tr>`).join("")
    : `<tr><td colspan="5" class="empty">No leads yet. When someone leaves their email in the homepage chat, they appear here.</td></tr>`;
}

function openPanel(title, sub) {
  $("drTitle").textContent = title; $("drSub").innerHTML = sub;
  $("drawer").classList.remove("hidden"); $("scrim").classList.remove("hidden");
  document.body.classList.add("locked");
  $("drawer").focus();
}
function closePanel() {
  $("drawer").classList.add("hidden"); $("scrim").classList.add("hidden");
  document.body.classList.remove("locked"); current = null;
}

function noteForm() {
  return `<form class="note-form" id="noteForm">
    <textarea name="body" rows="2" maxlength="4000" placeholder="Add a note, e.g. 'Called the owner, wants Spanish on the phone'" required></textarea>
    <div class="nf-row"><label>Remind me on <input type="date" name="due"></label><span class="sub">Leave the date empty for a plain note.</span><button class="primary">Save</button></div>
  </form>`;
}
function noteList(items, empty) {
  return items.length ? `<ul class="notes">${items.map(n => `<li class="${n.kind}${n.done ? " done" : ""}">
    ${n.kind === "task" ? `<label class="chk"><input type="checkbox" data-done="${n.id}" ${n.done ? "checked" : ""} aria-label="Done"></label>` : ""}
    <div><p>${esc(n.body)}</p><span class="sub">${n.kind === "task" ? `Due ${day(n.due_at)} · ` : ""}${esc(n.author)} · ${stamp(n.created_at)}</span></div>
    <button class="x" data-del="${n.id}" aria-label="Delete">&times;</button></li>`).join("")}</ul>` : `<p class="empty-s">${empty}</p>`;
}

async function openBusiness(id) {
  current = {kind: "business", id};
  let r;
  try { r = await api(`/api/hq/businesses/${id}`); } catch (ex) { return toast(ex.message); }
  if (current?.id !== id) return;
  const b = r.business, h = r.health, u = r.usage;
  openPanel(b.name, `<span class="tag ${STAGE_TAG[b.stage] || "gray"}">${esc(b.stage)}</span> ${esc(b.plan_name)} · signed up ${day(b.created_at)} · <a href="mailto:${esc(b.owner)}">${esc(b.owner)}</a>`);
  const viaStripe = b.has_subscription && (b.status === "active" || b.status === "past_due");
  const actions = [
    `<a class="btn-s" href="mailto:${esc(b.owner)}?subject=${encodeURIComponent("AskOwl for " + b.name)}">Email the owner</a>`,
    !viaStripe && (b.status === "trial" || b.status === "trial_ended") ? `<button class="btn-s" data-extend="${b.id}" data-name="${esc(b.name)}">+7 trial days</button>` : "",
    viaStripe ? `<span class="sub">Billing is managed in Stripe</span>` : b.status === "early_access" ? `<button class="btn-s" data-free="0" data-id="${b.id}" data-name="${esc(b.name)}">End free access</button>` : `<button class="btn-s" data-free="1" data-id="${b.id}" data-name="${esc(b.name)}">Give free access</button>`,
  ].join("");
  const ring = `<div class="score ${h.score >= 70 ? "good" : h.score >= 40 ? "mid" : "low"}"><b>${h.score}</b><span>${esc(h.label)}</span></div>`;
  const tasks = r.tasks.filter(t => !t.done), doneTasks = r.tasks.filter(t => t.done);
  $("drBody").innerHTML = `
    <div class="dr-actions">${actions}</div>
    <div class="dr-grid">
      <section class="dr-card health-card">${ring}<div>${h.bad.map(x => `<p class="bad">${esc(x)}</p>`).join("")}${h.good.map(x => `<p class="good">${esc(x)}</p>`).join("")}</div></section>
      <section class="dr-card"><h3>Set up</h3><ul class="setup">${r.setup.map(s => `<li class="${s.done ? "ok" : ""}"><span>${esc(s.step)}</span><span class="sub">${esc(s.detail)}</span></li>`).join("")}</ul></section>
    </div>
    <section class="dr-card"><h3>This month</h3><dl class="facts">
      <div><dt>Pays</dt><dd>${b.monthly_value ? money(b.monthly_value) + "/mo" : "–"}</dd></div>
      <div><dt>Costs AskOwl</dt><dd>${cost(b.cost_month)}</dd></div>
      <div><dt>Left over</dt><dd class="${b.monthly_value && b.profit_month < 0 ? "neg" : ""}">${b.monthly_value ? money(b.profit_month) : "–"}</dd></div>
      <div><dt>Conversations, 30 days</dt><dd>${u.conversations_30d}</dd></div>
      <div><dt>Solved by AI</dt><dd>${u.ai_resolution == null ? "–" : pct(u.ai_resolution)}</dd></div>
      <div><dt>AI replies</dt><dd>${b.ai_replies_month.toLocaleString()}${b.ai_limit ? ` <small>of ${b.ai_limit.toLocaleString()}</small>` : ""}</dd></div>
      <div><dt>Phone minutes</dt><dd>${b.minutes_month}</dd></div>
      <div><dt>Channels</dt><dd><small>${Object.entries(u.by_channel).map(([k, v]) => `${esc(k)} ${v}`).join(" · ")}</small></dd></div>
    </dl></section>
    <section class="dr-card"><h3>Labels</h3>
      <form class="tags" id="tagForm">${b.tags.map(t => `<span class="chip">${esc(t)}<button type="button" data-untag="${esc(t)}" aria-label="Remove ${esc(t)}">&times;</button></span>`).join("")}
        <input name="tag" maxlength="30" placeholder="${b.tags.length ? "Add a label" : "Add a label, e.g. VIP, Spanish, dental"}"></form></section>
    <section class="dr-card"><h3>Follow-ups and notes</h3>${noteForm()}
      ${noteList(tasks, "No open follow-ups.")}${noteList(r.notes, "No notes yet.")}${doneTasks.length ? `<details><summary>${doneTasks.length} done</summary>${noteList(doneTasks, "")}</details>` : ""}</section>
    <section class="dr-card"><h3>Team</h3><ul class="team">${r.team.map(m => `<li><span>${m.name ? `<b>${esc(m.name)}</b> <span class="sub">${esc(m.email)}</span>` : `<b>${esc(m.email)}</b>`}</span><span class="tag gray">${esc(m.role)}</span></li>`).join("")}</ul></section>
    <section class="dr-card"><h3>Billing</h3><dl class="facts">
      <div><dt>Status</dt><dd>${esc(b.status_name)}</dd></div>
      <div><dt>Pays</dt><dd>${b.billing.interval ? (b.billing.interval === "year" ? "Yearly" : "Monthly") : "–"}</dd></div>
      <div><dt>${b.status === "trial" ? "Trial ends" : "Renews"}</dt><dd>${day(b.status === "trial" ? b.billing.trial_ends_at : b.billing.period_end)}</dd></div>
      <div><dt>Answering customers</dt><dd>${b.billing.answering ? "Yes" : "No, paused"}</dd></div>
    </dl></section>
    <section class="dr-card"><h3>Activity</h3><ol class="timeline">${r.timeline.map(e => `<li class="${e.kind}"><span class="t">${day(e.at)}</span><span>${esc(e.what)}${e.by ? ` <span class="sub">· ${esc(e.by)}</span>` : ""}</span></li>`).join("")}</ol></section>`;
  wirePanel(b.tags);
}

async function openLead(id) {
  current = {kind: "lead", id};
  const l = leadRows.find(x => x.id === id);
  if (!l) return;
  let r;
  try { r = await api(`/api/hq/leads/${id}/notes`); } catch (ex) { return toast(ex.message); }
  const reach = l.contact.includes("@") ? `<a href="mailto:${esc(l.contact)}?subject=${encodeURIComponent("Your question about AskOwl")}">${esc(l.contact)}</a>` : `<a href="tel:${esc(l.contact)}">${esc(l.contact)}</a>`;
  openPanel(l.name || l.contact, `Lead from the homepage chat · ${ago(l.created_at)} · ${reach}`);
  const tasks = r.notes.filter(n => n.kind === "task" && !n.done), rest = r.notes.filter(n => n.kind !== "task" || n.done);
  $("drBody").innerHTML = `
    <div class="dr-actions">${l.contact.includes("@") ? `<a class="btn-s" href="mailto:${esc(l.contact)}?subject=${encodeURIComponent("Your question about AskOwl")}">Email them</a>` : `<a class="btn-s" href="tel:${esc(l.contact)}">Call them</a>`}
      ${l.signed_up_as ? `<span class="tag ok">Signed up as ${esc(l.signed_up_as)}</span>` : ""}</div>
    <section class="dr-card"><h3>What they asked</h3><p class="quote">${esc(l.question)}</p>
      <p class="sub">The full conversation is in the Tickets of your homepage business.</p></section>
    <section class="dr-card"><h3>Follow-ups and notes</h3>${noteForm()}${noteList(tasks, "No open follow-ups.")}${noteList(rest, "No notes yet.")}</section>`;
  wirePanel(null);
}

function wirePanel(tags) {
  const nf = $("noteForm");
  nf.onsubmit = async e => {
    e.preventDefault();
    const body = nf.body.value.trim(), due = nf.due.value || null;
    if (!body) return;
    const path = current.kind === "business" ? `/api/hq/businesses/${current.id}/notes` : `/api/hq/leads/${current.id}/notes`;
    try {
      await api(path, {method: "POST", json: {body, due}});
      toast(due ? "Follow-up added" : "Note saved");
      await refreshPanel();
    } catch (ex) { toast(ex.message); }
  };
  const tf = $("tagForm");
  if (tf && tags) {
    const save = async next => {
      try { await api(`/api/hq/businesses/${current.id}/tags`, {method: "PUT", json: {tags: next}}); await refreshPanel(); } catch (ex) { toast(ex.message); }
    };
    tf.onsubmit = e => { e.preventDefault(); const t = tf.tag.value.trim(); if (t) save([...tags, t]); };
    tf.onclick = e => { const x = e.target.closest("[data-untag]"); if (x) save(tags.filter(t => t !== x.dataset.untag)); };
  }
}

async function refreshPanel() {
  if (!current) return;
  if (current.kind === "business") await openBusiness(current.id); else { await loadLeads(); await openLead(current.id); }
  loadTodo().catch(() => {});
}

async function noteAction(e) {
  const open = e.target.closest("[data-open]"), lead = e.target.closest("[data-lead]");
  if (open) return openBusiness(+open.dataset.open);
  if (lead) return openLead(+lead.dataset.lead);
  const done = e.target.closest("[data-done]"), del = e.target.closest("[data-del]");
  try {
    if (done) { await api(`/api/hq/notes/${done.dataset.done}`, {method: "PATCH", json: {done: done.checked}}); toast(done.checked ? "Done" : "Reopened"); }
    else if (del) { if (!confirm("Delete this note?")) return; await api(`/api/hq/notes/${del.dataset.del}`, {method: "DELETE"}); }
    else return;
    if (current) await refreshPanel(); else await loadTodo();
  } catch (ex) { toast(ex.message); }
}

$("todoList").onclick = noteAction;
$("leadTable").onclick = noteAction;
$("drBody").onclick = e => { if (e.target.closest("[data-extend],[data-free]")) return act(e); noteAction(e); };
$("drClose").onclick = closePanel;
$("scrim").onclick = closePanel;
document.addEventListener("keydown", e => { if (e.key === "Escape" && current) closePanel(); });

start();

// Light / dark: the same choice as the business dashboard (remembered in this browser)
(function () {
  const btn = document.getElementById("themeBtn");
  if (!btn) return;
  const show = () => {
    const light = document.documentElement.dataset.theme === "light";
    btn.querySelector(".t-lbl").textContent = light ? "Dark mode" : "Light mode";
  };
  btn.addEventListener("click", () => {
    const light = document.documentElement.dataset.theme !== "light";
    if (light) document.documentElement.dataset.theme = "light"; else delete document.documentElement.dataset.theme;
    try { localStorage.setItem("askowl-theme", light ? "light" : "dark"); } catch (e) { /* private mode */ }
    show();
  });
  show();
})();
