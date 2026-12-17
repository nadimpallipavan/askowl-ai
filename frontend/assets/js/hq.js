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
    return `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" stroke="#e8ece7"/><text class="axis" x="${L - 8}" y="${y(v) + 4}" text-anchor="end">${fmt(v)}</text>`;
  }).join("");
  const path = points.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)} ${y(p[key]).toFixed(1)}`).join(" ");
  const area = `${path} L${x(points.length - 1).toFixed(1)} ${y(0)} L${x(0).toFixed(1)} ${y(0)} Z`;
  const color = key === "mrr" ? "#c8902e" : "#143d2e";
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
  const bars = series.map((d, i) => `<rect x="${L + i * bw + bw * .2}" y="${y(d.count)}" width="${bw * .6}" height="${(H - B) - y(d.count)}" rx="2" fill="${d.count ? "#143d2e" : "#e8ece7"}"><title>${d.date}: ${plural(d.count, "sign-up")}</title></rect>`).join("");
  const labels = [0, Math.floor(n / 2), n - 1].map(i => `<text class="axis" x="${L + i * bw + bw / 2}" y="${H - 6}" text-anchor="${i === n - 1 ? "end" : i === 0 ? "start" : "middle"}">${day(series[i].date + "T12:00:00")}</text>`).join("");
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Sign-ups per day, last 30 days">${bars}${labels}</svg>`;
}

// ---------- render ----------
function render(s) {
  const mode = {off: ["Billing off", ""], test: ["Stripe test mode", "test"], live: ["Stripe live", "live"]}[s.billing];
  $("env").innerHTML = `<span>${esc(s.health.environment === "production" ? "Production" : s.health.environment)}</span><span class="${mode[1]}">${mode[0]}</span><span>v${esc(s.health.version)}</span>`;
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
  $("sPhoneSub").textContent = `Phone ${cost(s.phone_cost_month)} (${s.minutes_month.toLocaleString()} min) · AI ${cost(s.ai_cost_month)} (${s.ai_replies_month.toLocaleString()} replies) · ${money(s.profit_month)} left from revenue`;

  $("funnel").innerHTML = s.funnel.map((f, i) => {
    const prev = i ? s.funnel[i - 1] : null;
    const lost = prev ? prev.count - f.count : 0;
    return `<li><span>${esc(f.step)}</span><div class="track"><div class="fill" style="width:${Math.max(f.share * 100, f.count ? 2 : 0)}%"></div></div>
      <span class="n">${f.count}<small>${pct(f.share)}</small></span>
      ${lost > 0 ? `<p class="drop">${plural(lost, "business")} stopped here</p>` : ""}</li>`;
  }).join("");

  $("attnCount").textContent = s.attention.length || "";
  $("attn").innerHTML = s.attention.length ? s.attention.map(a => `
    <li><span><b>${esc(a.name)}</b> <a href="mailto:${esc(a.owner)}">${esc(a.owner)}</a></span>
      <span class="why">${esc(a.hint)}</span>
      <span class="tag ${REASON_TAG[a.reason] || "warn"}">${esc(a.reason)}</span></li>`).join("")
    : `<li class="empty">Nothing needs you right now.</li>`;

  $("signupChart").innerHTML = barChart(s.signups);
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
    <td><b>${esc(b.name)}</b><span class="sub">${esc(b.owner || b.slug)}</span></td>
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
  } catch (ex) { toast(ex.message); }
}

function gate(title, text, btn) {
  $("main").classList.add("hidden"); $("gate").classList.remove("hidden");
  $("gateTitle").textContent = title; $("gateText").textContent = text; $("gateBtn").textContent = btn;
}

async function load() {
  data = await api("/api/hq/summary");
  render(data);
  await loadTable();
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
$("filter").onsubmit = e => { e.preventDefault(); loadTable().catch(ex => toast(ex.message)); };
$("filter").status.onchange = () => loadTable().catch(ex => toast(ex.message));
let searchTimer;
$("filter").q.oninput = () => { clearTimeout(searchTimer); searchTimer = setTimeout(() => loadTable().catch(() => {}), 300); };
setInterval(() => { if (!document.hidden && data) load().catch(() => {}); }, 60000);  // stays current while open
start();
