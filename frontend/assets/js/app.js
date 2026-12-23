// Where a new business came from (set on the homepage from ?ref= or utm_source), sent with the sign-up.
function signupSource() {
  try { const k = JSON.parse(localStorage.getItem("askowl_src") || "null"); return k && Date.now() - k.at < 30 * 864e5 ? k.src : ""; }
  catch { return ""; }
}
/* AskOwl AI app: auth, navigation and one loader per screen. */

// ---------------- Auth ----------------
let authMode = "login";

function setAuthMode(mode) {
  authMode = mode;
  authOpenedAt = Date.now();
  $("joinAsk").classList.add("hidden");
  $("auth").classList.toggle("signup", mode === "signup");
  document.querySelectorAll(".seg [data-mode]").forEach(b => b.classList.toggle("on", b.dataset.mode === mode));
  $("authBtn").textContent = mode === "signup" ? "Create account" : "Log in";
  $("authForm").password.autocomplete = mode === "signup" ? "new-password" : "current-password";
  $("authErr").textContent = "";
}

let authOpenedAt = Date.now();  // a person takes a few seconds to fill in the form; bots don't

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
      ? await api("/api/auth/signup", {method: "POST", json: {business_name: f.business_name.value.trim(), name: f.name.value.trim(), email, password, source: signupSource(), website: f.website.value, elapsed_ms: Date.now() - authOpenedAt}})
      : await api("/api/auth/login", {method: "POST", json: {email, password}});
    session.set(s);
    f.reset();
    startApp();
  } catch (ex) {
    err.textContent = ex.message;
    // Someone from their company already uses AskOwl: offer to ask the owner for an invite
    $("joinAsk").classList.toggle("hidden", !(authMode === "signup" && ex.status === 409 && /already has an AskOwl account/.test(ex.message)));
  }
  $("authBtn").disabled = false;
}

$("joinAskBtn").addEventListener("click", async () => {
  const f = $("authForm");
  try {
    await api("/api/auth/join-request", {method: "POST", json: {email: f.email.value.trim(), name: f.name.value.trim()}});
    $("authErr").textContent = "";
    $("joinAsk").innerHTML = `<p class="ok-note">Request sent. When the owner invites you, you'll get an email with a link to join.</p>`;
  } catch (ex) { $("authErr").textContent = ex.message; }
});

// ---------------- Email confirmation ----------------
function showVerify(s) {
  const pending = s?.org && s.org.email_verified === false;
  $("verifyBar").classList.toggle("hidden", !pending);
  if (pending) $("verifyTo").textContent = s.user?.email || "your email";
}
$("verifyResend").addEventListener("click", async () => {
  try {
    const r = await api("/api/auth/verify/resend", {method: "POST"});
    if (r.verified) { const s = session.get(); s.org.email_verified = true; session.set(s); showVerify(s); return toast("Your email is confirmed"); }
    toast(`Sent again to ${r.to}. Check your spam folder too.`);
  } catch (ex) { toast(ex.message); }
});
async function confirmEmail(token) {
  try { history.replaceState(null, "", "#"); } catch {}
  try {
    const r = await api("/api/auth/verify", {method: "POST", json: {token}});
    const s = session.get();
    if (s?.org) { s.org.email_verified = true; session.set(s); }
    toast(`Email confirmed. ${r.business}'s chat is live.`);
  } catch (ex) { toast(ex.message); }
  session.get() ? startApp() : (showAuth(), ($("authErr").textContent = "Email confirmed. Log in to continue."));
}

// ---------------- Sign in with Google ----------------
// Google's own button (Google Identity Services). It gives us a signed token, which the server checks.
let googleClientId = "", googleCredential = "", googleScript = null;

function loadGoogle() {
  if (!googleClientId) return Promise.reject(new Error("off"));
  if (!googleScript) googleScript = new Promise((ok, fail) => {
    const s = document.createElement("script");
    s.src = "https://accounts.google.com/gsi/client"; s.async = true;
    s.onload = ok; s.onerror = () => { googleScript = null; fail(new Error("Google sign-in couldn't load.")); };
    document.head.appendChild(s);
  });
  return googleScript.then(() => {
    google.accounts.id.initialize({client_id: googleClientId, callback: r => onGoogle(r.credential), ux_mode: "popup", itp_support: true});
  });
}

function drawGoogleButton(boxId, btnId, text) {
  loadGoogle().then(() => {
    const el = $(btnId); el.innerHTML = "";
    google.accounts.id.renderButton(el, {theme: "outline", size: "large", shape: "rectangular", text, width: 340, logo_alignment: "center"});
    $(boxId).classList.remove("hidden");
  }).catch(() => $(boxId).classList.add("hidden"));
}

async function onGoogle(credential) {
  googleCredential = credential;
  const err = !$("join").classList.contains("hidden") ? $("joinErr") : $("authErr");
  err.textContent = "";
  try {
    let s;
    if (joinToken) {
      s = await api(`/api/invites/${encodeURIComponent(joinToken)}/accept-google`, {method: "POST", json: {credential}});
      joinToken = "";
    } else {
      s = await api("/api/auth/google", {method: "POST", json: {credential}});
      if (s.need_business) return showGoogleBusiness(s.email, s.name);
    }
    finishGoogle(s);
  } catch (ex) { err.textContent = ex.message; }
}

function showGoogleBusiness(email) {
  $("googleEmail").textContent = email;
  ["authForm", "googleBox", "forgotForm"].forEach(id => $(id).classList.add("hidden"));
  document.querySelector("#auth .seg").classList.add("hidden");
  $("googleBizForm").classList.remove("hidden");
  $("googleBizForm").business_name.focus();
}

function hideGoogleBusiness() {
  $("googleBizForm").classList.add("hidden");
  $("authForm").classList.remove("hidden");
  document.querySelector("#auth .seg").classList.remove("hidden");
  if (googleClientId) $("googleBox").classList.remove("hidden");
  googleCredential = "";
}

function finishGoogle(s) {
  session.set(s);
  googleCredential = "";
  $("googleBizForm").reset(); hideGoogleBusiness();
  try { history.replaceState(null, "", "#overview"); } catch {}
  startApp();
}

$("googleBizForm").onsubmit = async e => {
  e.preventDefault();
  const name = e.target.business_name.value.trim(), err = $("googleBizErr");
  if (name.length < 2) return (err.textContent = "Enter your business name.");
  $("googleBizBtn").disabled = true; err.textContent = "";
  try {
    finishGoogle(await api("/api/auth/google", {method: "POST", json: {credential: googleCredential, business_name: name, source: signupSource()}}));
  } catch (ex) {
    err.textContent = ex.status === 401 ? "That Google sign-in has expired. Please sign in with Google again." : ex.message;
    if (ex.status === 401) setTimeout(hideGoogleBusiness, 2500);
  }
  $("googleBizBtn").disabled = false;
};
$("googleBizBack").onclick = hideGoogleBusiness;

function showAuth() {
  $("app").classList.add("hidden");
  $("join").classList.add("hidden");
  $("reset").classList.add("hidden");
  setAuthMode("login");  // after a logout, offer "Log in", not "Create account"
  showForgot(false);
  $("auth").classList.remove("hidden");
  stopLive();
  api("/api/info").then(i => {
    $("demoHint").classList.toggle("hidden", !i.demo_login);
    googleClientId = i.google_client_id || "";
    drawGoogleButton("googleBox", "googleBtn", authMode === "signup" ? "signup_with" : "continue_with");
  }).catch(() => {});
}

// ---------------- Navigation ----------------
const loaders = {};
let current = "overview";

const ADMIN_VIEWS = new Set(["guide", "reports", "research", "install", "connections", "developers", "invoices", "team", "settings", "billing"]);  // appointments: everyone
const isAgent = () => session.get()?.user?.role === "agent";

// "Teach AskOwl": the team's answer to a handed-off question becomes a quick answer, so next time the
// assistant answers it itself. Owners and admins only (agents can't change what the assistant knows).
function teachBox(question) {
  if (isAgent() || !question) return "";
  return `<label class="teach"><input type="checkbox" name="teach"> <span>Teach AskOwl this answer, so it answers “${esc(question.slice(0, 70))}${question.length > 70 ? "…" : ""}” itself next time</span></label>`;
}
async function teachAfter(form, question, answer) {
  if (!form?.teach?.checked || !question || !answer) return;
  try { await api("/api/documents/quick-answer", {method: "POST", json: {question, answer}}); toast("AskOwl learned this answer"); form.teach.checked = false; }
  catch (ex) { toast(`Sent, but AskOwl couldn't learn it: ${ex.message}`); }
}
const lastQuestion = d => (d.tickets || []).filter(t => t.question).at(-1)?.question || "";

function go(view) {
  if (view === "chats") view = "inbox";  // old links to Live chats
  if (isAgent() && ADMIN_VIEWS.has(view)) view = "overview";
  current = view;
  document.querySelectorAll("#nav a").forEach(a => a.classList.toggle("on", a.dataset.view === view));
  document.querySelectorAll(".view").forEach(v => v.classList.toggle("hidden", v.dataset.view !== view));
  try { history.replaceState(null, "", "#" + view); } catch {}
  if (view !== "inbox") clearTimeout(ibTimer);
  const link = document.querySelector(`#nav a[data-view="${view}"]`);
  $("mobileTitle").textContent = link ? link.querySelector(".lbl").textContent.trim() : "AskOwl";
  setMenu(false);
  loaders[view]?.();
}

const ROLE_NAME = {owner: "Owner", admin: "Admin", agent: "Agent"};
const initials = name => (name || "").replace(/\(.*?\)/g, "").split(/[\s&+-]+/).filter(w => /\w/.test(w)).slice(0, 2).map(w => w[0].toUpperCase()).join("") || "A";
// Where a conversation came from, in plain words
const CHANNEL_NAME = {web: "Website chat", voice: "Phone", playground: "Try it", api: "API", whatsapp: "WhatsApp", messenger: "Messenger", instagram: "Instagram"};
const APP_CHANNELS = new Set(["whatsapp", "messenger", "instagram"]);
const channelName = c => CHANNEL_NAME[c] || c;
function ago(iso) {
  if (!iso) return "never";
  const d = Math.floor((Date.now() - new Date(iso)) / 86400000);
  return d <= 0 ? "today" : d === 1 ? "yesterday" : d < 30 ? `${d} days ago` : new Date(iso).toLocaleDateString(undefined, {month: "short", day: "numeric"});
}

function applyRole(s) {
  document.body.classList.toggle("role-agent", s.user.role === "agent");
  document.body.classList.toggle("platform-admin", !!s.user.platform_admin);
  $("orgName").textContent = s.org.name;
  $("orgMark").textContent = initials(s.org.name);
  $("userEmail").textContent = s.user.email;
  $("userRole").textContent = ROLE_NAME[s.user.role] || "";
  document.title = `${s.org.name} – AskOwl AI`;
}

async function startApp() {
  let s = session.get();
  if (!s) return showAuth();
  $("auth").classList.add("hidden");
  $("join").classList.add("hidden");
  $("reset").classList.add("hidden");
  $("app").classList.remove("hidden");
  // Roles can change while someone is logged in, so ask the server who we are.
  try { const me = await api("/api/auth/me"); s = {...s, ...me}; session.set(s); } catch (ex) { if (ex.status === 401) return; }
  applyRole(s);
  showVerify(s);
  const [start, query = ""] = location.hash.slice(1).split("?");
  go(loaders[start] || start === "chats" ? start : "overview");
  if (query.includes("checkout=done")) checkoutDone();
  refreshPlan();
  refreshBadge();
  startLive();
}

// ---------------- Forgot password ----------------
function showForgot(on) {
  $("authForm").classList.toggle("hidden", on);
  $("forgotForm").classList.toggle("hidden", !on);
  document.querySelector("#auth .seg").classList.toggle("hidden", on);
  $("forgotMsg").textContent = ""; $("forgotMsg").className = "small";
  if (on) { $("forgotForm").email.value = $("authForm").email.value; $("forgotForm").email.focus(); }
}

async function submitForgot(e) {
  e.preventDefault();
  const f = e.target, msg = $("forgotMsg"), email = f.email.value.trim();
  msg.className = "small err";
  if (!email.includes("@")) return (msg.textContent = "Enter a valid email.");
  $("forgotBtn").disabled = true;
  try {
    const r = await api("/api/auth/forgot", {method: "POST", json: {email}});
    msg.className = "small"; msg.textContent = `${r.message} The link works for ${r.minutes} minutes.`;
  } catch (ex) { msg.textContent = ex.message; }
  $("forgotBtn").disabled = false;
}

// ---------------- Choose a new password (reset link) ----------------
let resetToken = "";

async function showReset(token) {
  resetToken = token;
  session.clear();
  ["auth", "app", "join"].forEach(id => $(id).classList.add("hidden"));
  $("reset").classList.remove("hidden");
  const f = $("resetForm");
  try {
    const r = await api(`/api/auth/reset/${encodeURIComponent(token)}`);
    $("resetInfo").innerHTML = `<p class="center">Choose a new password for your account.</p>`;
    f.email.value = r.email; f.classList.remove("hidden"); f.password.focus();
  } catch (ex) {
    $("resetInfo").innerHTML = `<p class="err center">${esc(ex.message)}</p>`;
    f.classList.add("hidden");
  }
}

async function submitReset(e) {
  e.preventDefault();
  const f = e.target, err = $("resetErr");
  err.textContent = "";
  if (f.password.value.length < 8) return (err.textContent = "Password must be at least 8 characters.");
  if (f.password.value !== f.password2.value) return (err.textContent = "The two passwords don't match.");
  $("resetBtn").disabled = true;
  try {
    const s = await api(`/api/auth/reset/${encodeURIComponent(resetToken)}`, {method: "POST", json: {password: f.password.value}});
    session.set(s); f.reset(); resetToken = "";
    try { history.replaceState(null, "", "#overview"); } catch {}
    startApp();
    toast("Password changed. You've been logged out everywhere else.");
  } catch (ex) { err.textContent = ex.message; }
  $("resetBtn").disabled = false;
}

// ---------------- Join a team (invite link) ----------------
let joinToken = "";

async function showJoin(token) {
  joinToken = token;
  session.clear();  // the link is for someone new; don't mix it with another login on this browser
  $("auth").classList.add("hidden");
  $("app").classList.add("hidden");
  $("reset").classList.add("hidden");
  $("join").classList.remove("hidden");
  const f = $("joinForm");
  try {
    const i = await api(`/api/invites/${encodeURIComponent(token)}`);
    $("joinInfo").innerHTML = `<p class="center">You're invited to join <b>${esc(i.business)}</b> as an <b>${esc(ROLE_NAME[i.role] || i.role)}</b>.</p>`;
    f.email.value = i.email;
    f.classList.remove("hidden");
    api("/api/info").then(info => {
      googleClientId = info.google_client_id || "";
      drawGoogleButton("googleJoinBox", "googleJoinBtn", "continue_with");
    }).catch(() => {});
    f.name.focus();
  } catch (ex) {
    $("joinInfo").innerHTML = `<p class="err center">${esc(ex.message)}</p>`;
    f.classList.add("hidden");
  }
}

async function submitJoin(e) {
  e.preventDefault();
  const f = e.target, err = $("joinErr");
  err.textContent = "";
  if (f.password.value.length < 8) return (err.textContent = "Password must be at least 8 characters.");
  if (f.password.value !== f.password2.value) return (err.textContent = "The two passwords don't match.");
  $("joinBtn").disabled = true;
  try {
    const s = await api(`/api/invites/${encodeURIComponent(joinToken)}/accept`, {method: "POST", json: {name: f.name.value.trim(), password: f.password.value}});
    session.set(s);
    f.reset(); joinToken = "";
    try { history.replaceState(null, "", "#overview"); } catch {}
    startApp();
    toast(`Welcome to ${s.org.name}!`);
  } catch (ex) { err.textContent = ex.message; }
  $("joinBtn").disabled = false;
}

async function refreshBadge() {
  try {
    const n = (await api("/api/inbox/counts")).open;
    $("inboxBadge").textContent = n;
    $("inboxBadge").classList.toggle("hidden", !n);
    const a = await api("/api/analytics?days=30");
    const g = a.knowledge_gaps.filter(x => x.open && !x.answerable_now).length;
    $("gapBadge").textContent = g;
    $("gapBadge").classList.toggle("hidden", !g);
    if (!isAgent()) {
      const n = (await api("/api/learn")).suggestions.length;
      $("kbBadge").textContent = n; $("kbBadge").classList.toggle("hidden", !n);
    }
  } catch {}
}

// ---------------- Overview ----------------
// Start here: the setup guide. Steps tick themselves off as the business finishes them.
loaders.guide = async () => {
  const [s, docs, st] = await Promise.all([api("/api/settings"), api("/api/documents"), api("/api/stats")]);
  $("g-snippet").textContent = s.widget_snippet;
  const slug = session.get().org.slug;
  $("g-demo").href = `/widget/demo.html?business=${encodeURIComponent(slug)}`;
  const ins = st.install || {};
  const steps = {"g-docs": docs.length > 0, "g-try": (st.tickets?.total || 0) > 0, "g-web": !!ins.widget_host};
  let done = 0;
  for (const [id, ok] of Object.entries(steps)) {
    $(id).classList.toggle("done", ok); if (ok) done++;
    $(id).querySelector(".gs-state").textContent = ok ? "Done" : "To do";
  }
  if (docs.length) $("g-docs").querySelector(".gs-state").textContent = `Done · ${docs.length} document${docs.length > 1 ? "s" : ""}`;
  if (ins.widget_host) $("g-web").querySelector(".gs-state").textContent = `Live on ${ins.widget_host}`;
  $("g-look").classList.toggle("done", !!s.widget_logo_url);
  $("guideProgress").textContent = done === 3 ? "You're live" : `${done} of 3 done`;
  $("guideProgress").classList.toggle("ok", done === 3);
  const b = $("guideBadge"); b.textContent = 3 - done; b.classList.toggle("hidden", done === 3);
};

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
  const ins = st.install || {};
  $("st-web").classList.toggle("done", !!ins.widget_host || recent.some(x => x.channel === "web"));
  $("st-phone").classList.toggle("done", !!ins.phone);
  // Ready once it knows the business, has been checked, and is live on the website or the phone.
  const live = $("st-web").classList.contains("done") || $("st-phone").classList.contains("done");
  const allDone = $("st-docs").classList.contains("done") && $("st-try").classList.contains("done") && live;
  $("checklist").classList.toggle("hidden", allDone);
  document.querySelector(".overview-grid").classList.toggle("single", allDone);
  const latest = [...recent].sort((a, b) => new Date(b.created_at) - new Date(a.created_at)).slice(0, 8);
  $("activity").innerHTML = latest.length ? latest.map(x => `
    <li data-go="tickets">
      <span class="act-q">${esc(x.question)}</span>
      <span class="act-meta">${esc(channelName(x.channel))} · ${ago(x.created_at)}</span>
      ${x.status === "handoff" ? `<span class="tag warn">Needs your team</span>` : x.status === "closed" ? `<span class="tag gray">Done</span>` : `<span class="tag ok">Answered</span>`}
    </li>`).join("")
    : `<li class="empty-row">No conversations yet. Ask something in <a data-go="playground">Try it</a>, or put the chat on your website.</li>`;
};

// ---------------- Insights ----------------
let insightDays = 30;

function chartSVG(series) {
  const W = 760, H = 200, pad = 26, n = series.length;
  const max = Math.max(1, ...series.map(d => d.ai_resolved + d.handed_off));
  const bw = (W - pad) / n;
  const y = v => (H - 20) - (v / max) * (H - 34);
  let bars = "";
  series.forEach((d, i) => {
    const x = pad + i * bw + bw * 0.15, w = Math.max(1, bw * 0.7);
    const yAi = y(d.ai_resolved), yAll = y(d.ai_resolved + d.handed_off);
    const tip = `${d.date}: ${d.ai_resolved} solved by AI, ${d.handed_off} to your team`;
    bars += `<g><title>${tip}</title>`
      + `<rect class="bar-ai" x="${x}" y="${yAi}" width="${w}" height="${(H - 20) - yAi}" rx="2"></rect>`
      + `<rect class="bar-ho" x="${x}" y="${yAll}" width="${w}" height="${yAi - yAll}" rx="2"></rect></g>`;
  });
  const step = Math.ceil(n / 8);
  const labels = series.map((d, i) => i % step === 0
    ? `<text class="axis" x="${pad + i * bw + bw / 2}" y="${H - 5}" text-anchor="middle">${d.date.slice(5)}</text>` : "").join("");
  const grid = `<text class="axis" x="0" y="${y(max) + 4}">${max}</text><text class="axis" x="0" y="${H - 20}">0</text>`
    + `<line x1="${pad}" x2="${W}" y1="${H - 20}" y2="${H - 20}" stroke="var(--line)"></line>`;
  return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Conversations per day">${grid}${bars}${labels}</svg>`;
}

loaders.insights = async () => {
  const a = await api(`/api/analytics?days=${insightDays}`);
  $("i-total").textContent = a.total;
  $("i-channels").textContent = Object.entries(a.channels).map(([k, v]) => `${v} ${k}`).join(" · ") || "no conversations yet";
  $("i-res").textContent = a.total ? pct(a.ai_resolution_rate) : "–";
  $("i-res-sub").textContent = a.total ? `${a.ai_resolved} of ${a.total}` : " ";
  const open = a.knowledge_gaps.filter(g => g.open && !g.answerable_now).length;
  $("i-gaps").textContent = open;
  $("i-saved").textContent = usd(a.estimated_savings);
  $("i-saved-sub").textContent = `${usd(a.cost.human_cost_per_call)} human vs ${usd(a.cost.ai_cost_per_call)} AI per call`;
  $("chart").innerHTML = a.total ? chartSVG(a.series) : `<div class="empty">No conversations in this period yet.</div>`;

  $("gaps").innerHTML = a.knowledge_gaps.length ? a.knowledge_gaps.map((g, i) => `
    <div class="gap" data-gap="${i}">
      <div class="gap-head"><div><b>${esc(g.question)}</b>
        <div class="reply">Asked ${g.count}× · last ${when(g.last_seen)}</div></div>
        ${!g.open ? `<span class="tag ok">Answered</span>`
          : g.answerable_now ? `<div class="gap-actions"><span class="tag ok">Your documents now answer this</span>
              <button class="ghost" data-closeq="${i}">Close ${g.open} ticket${g.open > 1 ? "s" : ""}</button></div>`
          : `<button class="ghost" data-answer="${i}">Answer this</button>`}</div>
      <form class="hidden" data-answer-form="${i}">
        <textarea name="answer" placeholder="Write the answer your customers should get…" maxlength="5000"></textarea>
        <div class="row"><button class="primary">Save answer</button><button type="button" class="link" data-cancel="${i}">Cancel</button>
          <span class="err" data-err="${i}"></span></div>
      </form>
    </div>`).join("")
    : `<div class="empty">No gaps. Every question in this period was answered.</div>`;
  $("gaps").dataset.questions = JSON.stringify(a.knowledge_gaps.map(g => g.question));

  $("sectionsTable").querySelector("tbody").innerHTML = a.top_sections.length ? a.top_sections.map(t =>
    `<tr><td>${esc(t.section.split(" > ").pop())}</td><td class="muted small">${esc(t.source)}</td><td>${t.count}</td></tr>`).join("")
    : `<tr><td colspan="3" class="muted">Nothing yet.</td></tr>`;
  refreshBadge();
};

$("gaps").addEventListener("click", async (e) => {
  const closeq = e.target.closest("[data-closeq]");
  if (closeq) {
    closeq.disabled = true;
    try {
      const question = JSON.parse($("gaps").dataset.questions)[closeq.dataset.closeq];
      const r = await api("/api/tickets/close-question", {method: "POST", json: {question}});
      toast(`${r.tickets_closed} ticket(s) closed.`);
      loaders.insights();
    } catch (ex) { toast(ex.message); closeq.disabled = false; }
    return;
  }
  const open = e.target.closest("[data-answer]"), cancel = e.target.closest("[data-cancel]");
  if (open) { const f = document.querySelector(`[data-answer-form="${open.dataset.answer}"]`); f.classList.remove("hidden"); f.answer.focus(); open.classList.add("hidden"); }
  if (cancel) { const i = cancel.dataset.cancel; document.querySelector(`[data-answer-form="${i}"]`).classList.add("hidden"); document.querySelector(`[data-answer="${i}"]`).classList.remove("hidden"); }
});
$("gaps").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target, i = f.dataset.answerForm, err = document.querySelector(`[data-err="${i}"]`);
  const answer = f.answer.value.trim();
  if (answer.length < 2) return (err.textContent = "Write an answer first.");
  const question = JSON.parse($("gaps").dataset.questions)[i];
  f.querySelector("button").disabled = true;
  try {
    const r = await api("/api/documents/quick-answer", {method: "POST", json: {question, answer}});
    toast(`Saved. ${r.tickets_closed} open ticket(s) closed. The assistant now answers this.`);
    loaders.insights();
  } catch (ex) { err.textContent = ex.message; f.querySelector("button").disabled = false; }
});
$("gaps").addEventListener("input", (e) => { const f = e.target.closest("form"); if (f) document.querySelector(`[data-err="${f.dataset.answerForm}"]`).textContent = ""; });
document.querySelectorAll("#rangeSeg button").forEach(b => (b.onclick = () => {
  insightDays = +b.dataset.days;
  document.querySelectorAll("#rangeSeg button").forEach(x => x.classList.toggle("on", x === b));
  loaders.insights();
}));

// ---------------- Research ----------------
let currentReport = null;
const MODE_LABEL = {"links-offline": "Key sentences from your links (no AI model)", "links-ai": "AI report from your links", "web-ai": "AI web research"};

// Minimal, safe Markdown: everything is escaped first; only headings, bullets, bold and [n] source links are added.
function renderMarkdown(md, sources) {
  const byN = Object.fromEntries((sources || []).map(s => [String(s.n), s.url]));
  const inline = (t) => esc(t)
    .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
    .replace(/(^|\s)_(\S[^_]*\S)_(?=\s|$|[.,])/g, "$1<i>$2</i>")
    .replace(/\[(\d{1,2})\]/g, (m, n) => byN[n] && /^https?:\/\//.test(byN[n])
      ? `<sup><a href="${esc(byN[n])}" target="_blank" rel="noopener nofollow">[${n}]</a></sup>` : `<sup>[${n}]</sup>`);
  let html = "", list = false;
  for (const raw of String(md || "").split("\n")) {
    const line = raw.trimEnd();
    const bullet = line.match(/^\s*[-*]\s+(.*)/);
    if (bullet) { if (!list) { html += "<ul>"; list = true; } html += `<li>${inline(bullet[1])}</li>`; continue; }
    if (list) { html += "</ul>"; list = false; }
    const h = line.match(/^(#{1,3})\s+(.*)/);
    if (h) html += `<h${h[1].length}>${inline(h[2])}</h${h[1].length}>`;
    else if (line.trim()) html += `<p>${inline(line)}</p>`;
  }
  return html + (list ? "</ul>" : "");
}

function showReport(r) {
  currentReport = r;
  $("reportCard").classList.remove("hidden");
  $("reportMeta").textContent = `${MODE_LABEL[r.mode] || r.mode} · ${when(r.created_at)}`;
  $("reportBody").innerHTML = renderMarkdown(r.markdown, r.sources);
  $("reportSources").innerHTML = r.sources.map(s => `<li value="${s.n}">${/^https?:\/\//.test(s.url)
    ? `<a href="${esc(s.url)}" target="_blank" rel="noopener nofollow">${esc(s.title || s.url)}</a>` : esc(s.url)}
    ${s.error ? `<span class="tag bad">${esc(s.error)}</span>` : ""}</li>`).join("");
  $("saveReport").disabled = !!r.saved_document_id;
  $("saveReport").textContent = r.saved_document_id ? "Saved to knowledge base" : "Save to knowledge base";
}

loaders.research = async () => {
  const [cap, list] = await Promise.all([api("/api/research/capabilities"), api("/api/research")]);
  $("researchMode").textContent = cap.web_search
    ? `Leave links empty and AskOwl searches the web itself (up to ${cap.max_searches} searches, about $0.01 each), or add links to use only those pages.`
    : cap.ai_writing ? "Add links: AskOwl reads them and an AI writes the report."
    : "Add links: AskOwl reads them and pulls out the sentences that answer your question. Add an Anthropic key in settings to get written reports and web search.";
  $("reportList").innerHTML = list.length ? list.map(r => `
    <div class="report-item" data-report="${r.id}"><div><b>${esc(r.question)}</b>
      <div class="reply">${MODE_LABEL[r.mode] || r.mode} · ${r.sources.length} source(s)${r.saved_document_id ? " · in knowledge base" : ""}</div></div>
      <div class="muted small">${when(r.created_at)}</div></div>`).join("")
    : `<div class="empty">No reports yet.</div>`;
};

$("researchForm").onsubmit = async (e) => {
  e.preventDefault();
  const f = e.target, err = $("researchErr");
  const question = f.question.value.trim();
  const urls = f.urls.value.split("\n").map(u => u.trim()).filter(Boolean);
  if (question.length < 5) return (err.textContent = "Write your question first.");
  if (urls.length > 5) return (err.textContent = "Use at most 5 links.");
  $("researchBtn").disabled = true; $("researchBtn").textContent = "Researching…";
  try { showReport(await api("/api/research", {method: "POST", json: {question, urls}})); loaders.research(); }
  catch (ex) { err.textContent = ex.message; }
  $("researchBtn").disabled = false; $("researchBtn").textContent = "Research";
};
$("researchForm").addEventListener("input", () => ($("researchErr").textContent = ""));
$("reportList").addEventListener("click", async (e) => {
  const it = e.target.closest("[data-report]"); if (!it) return;
  try { showReport(await api(`/api/research/${it.dataset.report}`)); $("reportCard").scrollIntoView({behavior: "smooth"}); } catch (ex) { toast(ex.message); }
});
$("saveReport").onclick = async () => {
  if (!currentReport) return;
  try { await api(`/api/research/${currentReport.id}/save`, {method: "POST"}); toast("Saved. The assistant can now answer from this report."); showReport(await api(`/api/research/${currentReport.id}`)); loaders.research(); }
  catch (ex) { toast(ex.message); }
};
$("deleteReport").onclick = async () => {
  if (!currentReport || !confirm("Delete this report? A copy saved to the knowledge base is kept.")) return;
  try { await api(`/api/research/${currentReport.id}`, {method: "DELETE"}); $("reportCard").classList.add("hidden"); currentReport = null; loaders.research(); }
  catch (ex) { toast(ex.message); }
};

// ---------------- Knowledge base ----------------
// Teach AskOwl: answers the team gave, approved with one click so AskOwl answers them itself next time.
async function loadLearn() {
  if (isAgent()) return;
  const [r, a] = await Promise.all([api("/api/learn"), api("/api/analytics?days=30").catch(() => null)]);
  const list = r.suggestions;
  $("learnCard").classList.toggle("hidden", !list.length);
  $("learnCount").textContent = list.length || "";
  $("kbBadge").textContent = list.length; $("kbBadge").classList.toggle("hidden", !list.length);
  $("learnList").innerHTML = list.map(s => `
    <form class="learn-item" data-learn="${s.id}">
      <label>Customer asked<input name="question" value="${esc(s.question)}" maxlength="500"></label>
      <label>${s.by ? `${esc(s.by[0].toUpperCase() + s.by.slice(1))} answered` : "Your team answered"}<textarea name="answer" rows="3" maxlength="3000">${esc(s.answer)}</textarea></label>
      <div class="row"><button class="primary">Teach AskOwl</button><button type="button" class="ghost" data-dismiss="${s.id}">Not useful</button></div>
    </form>`).join("");
  $("learnList").querySelectorAll("[data-learn]").forEach(f => f.onsubmit = async e => {
    e.preventDefault();
    try {
      const out = await api(`/api/learn/${f.dataset.learn}/approve`, {method: "POST", json: {question: f.question.value, answer: f.answer.value}});
      toast(`AskOwl learned it${out.tickets_closed ? ` and closed ${out.tickets_closed} waiting question(s)` : ""}`); loaders.knowledge();
    } catch (ex) { toast(ex.message); }
  });
  $("learnList").querySelectorAll("[data-dismiss]").forEach(b => b.onclick = async () => {
    try { await api(`/api/learn/${b.dataset.dismiss}/dismiss`, {method: "POST"}); toast("Removed"); loadLearn(); } catch (ex) { toast(ex.message); }
  });
  const open = a ? a.knowledge_gaps.filter(g => g.open && !g.answerable_now) : [];
  $("gapsHint").classList.toggle("hidden", !open.length);
  if (open.length) $("gapsHint").innerHTML = `<b>${open.length} question${open.length > 1 ? "s" : ""} customers asked that your documents don't answer yet.</b> <span class="muted small">For example: “${esc(open[0].question.slice(0, 90))}”.</span> <a class="link" data-go="insights">Answer them in Insights</a> and AskOwl answers them from then on.`;
}

loaders.knowledge = async () => {
  loadLearn().catch(() => {});
  const [docs, imports] = await Promise.all([api("/api/documents"), api("/api/documents/imports")]);
  if (imports[0]) showImport(imports[0]);
  if (imports[0]?.status === "running" && !importTimer) watchImport(imports[0].id).catch(() => {});
  $("docTable").querySelector("tbody").innerHTML = docs.length ? docs.map(d => `
    <tr><td>${d.source_url ? `<span class="tag gray">Website</span> <a href="${esc(d.source_url)}" target="_blank" rel="noopener">${esc(d.filename)}</a>` : esc(d.filename)}${d.internal ? ` <span class="tag warn">Team only</span>` : ""}${d.removed ? `<div class="removed">🔒 Removed for safety: ${esc(d.removed)}</div>` : ""}${(d.tips || []).map(t => `<div class="doc-tip">💡 ${esc(t)}</div>`).join("")}</td><td>${d.chunk_count}</td><td>${(d.chars / 1000).toFixed(1)}k chars</td><td>${when(d.created_at)}</td>
    <td class="doc-acts"><button class="ghost small-btn" data-internal="${d.id}" data-on="${d.internal ? 1 : 0}" title="${d.internal ? "Let the assistant use this with customers again" : "Keep it for your team; the assistant never uses it with customers"}">${d.internal ? "Use in answers" : "Team only"}</button><button class="danger" data-del="${d.id}" data-name="${esc(d.filename)}">Remove</button></td></tr>`).join("")
    : `<tr><td colspan="5" class="muted">No documents yet. Upload your FAQs, price list, policies or manuals.</td></tr>`;
};

// Import from your website: start it, then check its progress every 2 seconds until it finishes.
let importTimer = null;
function showImport(j) {
  const box = $("siteStatus");
  const got = j.pages_added + j.pages_updated;
  const counts = `${j.pages_added} added, ${j.pages_updated} updated, ${j.pages_skipped} skipped`;
  if (j.status === "running") {
    box.innerHTML = `<p><span class="tag warn">Importing</span> ${esc(j.url)} · checked ${j.pages_checked} page(s) · ${counts}…</p>`;
  } else {
    const head = j.status === "done"
      ? `<span class="tag ok">Imported</span> ${got} page(s) from ${esc(j.url)} <span class="muted small">(${counts}) · ${when(j.finished_at)}</span>`
      : `<span class="tag bad">Import failed</span> ${esc(j.url)}`;
    box.innerHTML = `<p>${head}</p>${j.error ? `<p class="small ${j.status === "failed" ? "err" : "muted"}">${esc(j.error)}</p>` : ""}
      <button class="link" data-importdetails="${j.id}">Show pages</button><div id="importDetails"></div>`;
  }
  $("siteGo").disabled = j.status === "running";
}
async function watchImport(id) {
  clearTimeout(importTimer);
  const j = await api(`/api/documents/imports/${id}`);
  showImport(j);
  importTimer = null;
  if (j.status === "running") importTimer = setTimeout(() => watchImport(id).catch(() => {}), 2000);
  else { await loaders.knowledge(); if (j.status === "done") toast(`Imported ${j.pages_added + j.pages_updated} page(s)`); }
}
$("siteForm").onsubmit = async e => {
  e.preventDefault();
  const f = e.target, url = f.url.value.trim();
  if (!url || !url.includes(".")) return ($("siteStatus").innerHTML = `<div class="err">Enter your website address, like www.example.com</div>`);
  $("siteGo").disabled = true;
  try {
    const j = await api("/api/documents/import-site", {method: "POST", json: {url, max_pages: +f.max_pages.value}});
    showImport(j); watchImport(j.id);
  } catch (ex) { $("siteStatus").innerHTML = `<div class="err">${esc(ex.message)}</div>`; $("siteGo").disabled = false; }
};
$("siteStatus").addEventListener("click", async e => {
  const id = e.target.dataset.importdetails; if (!id) return;
  const box = $("importDetails");
  if (box.innerHTML) { box.innerHTML = ""; e.target.textContent = "Show pages"; return; }
  const j = await api(`/api/documents/imports/${id}`);
  const label = r => r === "added" ? `<span class="tag ok">Added</span>` : r === "updated" ? `<span class="tag ok">Updated</span>`
    : r === "unchanged" ? `<span class="tag gray">No change</span>` : `<span class="tag gray">Skipped</span> <span class="muted small">${esc(r.replace(/^skipped: /, ""))}</span>`;
  box.innerHTML = `<table class="mt-s"><tbody>${j.details.map(d =>
    `<tr><td class="small hook-url">${esc(d.url)}</td><td>${label(d.result)}</td></tr>`).join("")}</tbody></table>`;
  e.target.textContent = "Hide pages";
});

async function uploadFiles(fileList) {
  if (!fileList.length) return;
  const form = new FormData();
  [...fileList].forEach(f => form.append("files", f));
  $("uploadMsg").innerHTML = `<p class="muted">Uploading ${fileList.length} file(s)…</p>`;
  try {
    const r = await api("/api/documents", {method: "POST", form});
    const errs = r.errors.map(e => `<div class="err">${esc(e.filename)}: ${esc(e.error)}</div>`).join("");
    const cleaned = r.added.filter(d => d.removed);
    const tipped = r.added.filter(d => (d.tips || []).length);
    $("uploadMsg").innerHTML = `<p class="muted">Added ${r.added.length} file(s).</p>${tipped.map(d => `<p class="doc-tip">💡 <b>${esc(d.filename)}:</b> ${d.tips.map(esc).join(" ")}</p>`).join("")}${cleaned.map(d => `<p class="removed">🔒 In ${esc(d.filename)} we removed ${esc(d.removed)} before saving. Customers and the AI never see them.</p>`).join("")}${errs}`;
  } catch (ex) { $("uploadMsg").innerHTML = `<div class="err">${esc(ex.message)}</div>`; }
  $("fileInput").value = "";
  loaders.knowledge();
}

// ---------------- Playground ----------------
// Try it keeps the conversation (like the website chat), so follow-up questions can be tested.
let pgHistory = [];
function pgRender() {
  $("pgThread").innerHTML = pgHistory.map(([role, text, meta]) => role === "customer"
    ? `<div class="bubble visitor"><span class="by">You (as a customer)</span>${esc(text)}</div>`
    : `<div class="bubble ai">${meta || ""}${esc(text)}</div>`).join("");
  $("askReset").classList.toggle("hidden", !pgHistory.length);
  const t = $("pgThread"); t.scrollTop = t.scrollHeight;
}
$("askReset").onclick = () => { pgHistory = []; $("answer").innerHTML = ""; pgRender(); $("q").focus(); };
async function ask(e) {
  e.preventDefault();
  const q = $("q").value.trim();
  if (!q) return ($("answer").innerHTML = `<div class="err">Type a question first.</div>`);
  const btn = e.target.querySelector("button"); btn.disabled = true;
  try {
    const history = pgHistory.map(([r, t]) => [r, t]).slice(-8);
    const a = await api("/api/ask", {method: "POST", json: {question: q, history}});
    const tag = a.handoff ? `<span class="tag warn">Goes to your team</span>` : `<span class="tag ok">Answered by AI</span>`;
    const src = a.sources.length ? ` · Source: ${esc(a.sources[0].section)} (${esc(a.sources[0].source)})` : "";
    const meta = `<span class="by">${tag} <span class="muted small">ticket #${a.ticket_id} · ${howFound(a)}${src}</span></span>`;
    pgHistory.push(["customer", q, ""], ["assistant", a.answer, meta]);
    $("q").value = ""; $("answer").innerHTML = ""; pgRender();
    refreshBadge();
  } catch (ex) { $("answer").innerHTML = `<div class="err">${esc(ex.message)}</div>`; }
  btn.disabled = false; $("q").focus();
}

// ---------------- Tickets ----------------
let ticketStatus = "";
const STATUS = {ai_resolved: ["ok", "Answered by AI"], handoff: ["warn", "Needs a person"], closed: ["gray", "Done"]};

let teamMembers = [], openTicket = null;

const EVENT_TEXT = {
  note: e => `${esc(e.author)} added a note`,
  assigned: e => !e.author ? (e.body ? `AskOwl gave it to ${esc(e.body)} (free at the time)` : "AskOwl unassigned it")
    : e.body ? `${esc(e.author)} assigned it to ${esc(e.body)}` : `${esc(e.author)} unassigned it`,
  closed: e => `${esc(e.author)} marked it done`,
  reopened: e => `${esc(e.author)} reopened it`,
  contact: () => "The customer left contact details",
  reply: e => `${esc(e.author)} replied to the customer by email`,
  notified: e => `${esc(e.author)} emailed the customer that it's taken care of`,
};
const isEmail = c => /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test((c || "").trim());

function contactLink(c) {
  if (/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(c)) return `<a href="mailto:${encodeURIComponent(c)}">${esc(c)}</a>`;
  const digits = c.replace(/[^\d+]/g, "");
  return digits.length >= 7 ? `<a href="tel:${esc(digits)}">${esc(c)}</a>` : esc(c);
}

function assignSelect(t) {
  const cur = t.assigned_to?.id ?? "";
  return `<select data-assign="${t.id}" aria-label="Assigned to"><option value="">Nobody</option>${teamMembers.map(m =>
    `<option value="${m.id}" ${m.id === cur ? "selected" : ""}>${esc(m.name)}</option>`).join("")}</select>`;
}

function fromCell(t) {
  const who = t.contact ? `<div class="small">${esc(t.contact_name || "")} ${contactLink(t.contact)}</div>` : t.caller ? `<div class="muted small">${esc(t.caller)}</div>` : "";
  return `<span class="nowrap">${esc(channelName(t.channel))}</span>${who}`;
}

// Customers who wrote or called in Spanish
const LANG_NAME = {es: "Spanish", fr: "French", de: "German", pt: "Portuguese", it: "Italian", nl: "Dutch", pl: "Polish",
  tr: "Turkish", vi: "Vietnamese", id: "Indonesian", tl: "Tagalog", ru: "Russian", uk: "Ukrainian", el: "Greek", ar: "Arabic",
  fa: "Persian", ur: "Urdu", he: "Hebrew", hi: "Hindi", bn: "Bengali", ta: "Tamil", te: "Telugu", th: "Thai", zh: "Chinese",
  ja: "Japanese", ko: "Korean"};
const langTag = x => x && x.lang && x.lang !== "en" ? ` <span class="tag lang" title="${LANG_NAME[x.lang] || x.lang}">${esc(x.lang.toUpperCase())}</span>` : "";

loaders.tickets = async () => {
  const assigned = $("ticketAssigned").value;
  const qs = new URLSearchParams({limit: "200"});
  if (ticketStatus) qs.set("status", ticketStatus);
  if (assigned) qs.set("assigned", assigned);
  const [rows, members] = await Promise.all([api(`/api/tickets?${qs}`), api("/api/members")]);
  teamMembers = members;
  $("ticketTable").querySelector("tbody").innerHTML = rows.length ? rows.map(t => {
    const [cls, label] = STATUS[t.status] || ["gray", t.status];
    const action = t.status === "handoff" ? `<button class="ghost" data-close="${t.id}" ${isEmail(t.contact) ? "data-mail" : ""}>Mark done</button>`
      : t.status === "closed" ? `<button class="link" data-reopen="${t.id}">Reopen</button>` : "";
    return `<tr class="${openTicket === t.id ? "picked" : ""}"><td>${t.id}</td><td class="small">${when(t.created_at)}</td><td>${fromCell(t)}</td>
      <td>${esc(t.question)}${langTag(t)}${t.after_hours ? ' <span class="tag gray" title="Came in while you were closed">After hours</span>' : ""}${t.question_en ? `<div class="small muted">In English: ${esc(t.question_en)}</div>` : ""}<div class="reply">${esc(t.answer.slice(0, 180))}${t.answer.length > 180 ? "…" : ""}</div></td>
      <td>${t.status === "ai_resolved" ? "" : assignSelect(t)}</td>
      <td><span class="tag ${cls}">${label}</span></td><td><button class="link" data-openticket="${t.id}">Open</button> ${action}</td></tr>`;
  }).join("") : `<tr><td colspan="7" class="muted">Nothing here.</td></tr>`;
  if (openTicket) showTicket(openTicket, false);
};

async function showTicket(id, scroll = true) {
  const t = await api(`/api/tickets/${id}`);
  openTicket = t.id;
  const [cls, label] = STATUS[t.status] || ["gray", t.status];
  const actions = t.status === "handoff" ? `<button class="ghost" data-close="${t.id}" ${isEmail(t.contact) && t.email_on ? "data-mail" : ""}>Mark done</button>`
    : t.status === "closed" ? `<button class="ghost" data-reopen="${t.id}">Reopen</button>` : "";
  const events = t.events.length ? `<ul class="events">${t.events.map(e =>
    `<li><span class="small muted">${when(e.at)}</span> · ${(EVENT_TEXT[e.kind] || (() => esc(e.kind)))(e)}${e.body && e.kind !== "assigned" ? `<div class="reply">${esc(e.body)}</div>` : ""}</li>`).join("")}</ul>`
    : `<p class="muted small">No activity yet.</p>`;
  const contact = t.contact ? `<span><b>Contact:</b> ${esc(t.contact_name || "")} ${contactLink(t.contact)}</span>`
    : t.caller ? `<span><b>Caller:</b> ${esc(t.caller)}</span>` : t.channel === "web" ? `<span class="muted">No contact details left yet</span>` : "";
  const box = $("ticketDetail");
  box.innerHTML = `<div class="title-row"><h2>Ticket #${t.id} <span class="tag ${cls}">${label}</span></h2><button class="x" data-closedetail aria-label="Close">×</button></div>
    <div class="meta small"><span>${esc(channelName(t.channel))} · ${when(t.created_at)}</span>${contact}
      ${t.status === "ai_resolved" ? "" : `<span><b>Assigned to:</b> ${assignSelect(t)}</span>`}</div>
    <div class="q">${esc(t.question)}${langTag(t)}</div>
    ${t.question_en ? `<p class="small muted">In English: ${esc(t.question_en)}</p>` : ""}
    <div class="reply">AI: ${esc(t.answer)}</div>
    ${t.answer_en ? `<details class="small"><summary>The English answer it was translated from</summary><div class="reply">${esc(t.answer_en)}</div></details>` : ""}
    ${t.intake && t.intake.length ? `<dl class="answers">${t.intake.map(x => `<dt>${esc(x.q)}</dt><dd>${esc(x.a)}</dd>`).join("")}</dl>` : ""}
    ${t.call_id && t.channel === "voice" ? `<p class="small"><button class="link" data-opencall="${esc(t.call_id)}">Open the call transcript</button></p>`
      : t.chat_id ? `<p class="small"><button class="link" data-openchat="${t.chat_id}">Open the chat</button></p>` : ""}
    ${replyBox(t)}
    <h3 class="mt">History</h3>${events}
    <form id="noteForm" class="stack" novalidate><textarea name="body" maxlength="2000" placeholder="Add a note for the team, e.g. 'Called back, booked for Friday'"></textarea>
      <div class="row"><button class="ghost">Add note</button>${actions}</div></form>`;
  box.classList.remove("hidden");
  document.querySelectorAll("#ticketTable tbody tr").forEach(tr => tr.classList.toggle("picked", tr.querySelector(`[data-openticket="${t.id}"]`) !== null));
  $("noteForm").onsubmit = async e => {
    e.preventDefault();
    const body = e.target.body.value.trim();
    if (!body) return toast("Write a note first");
    try { await api(`/api/tickets/${t.id}/notes`, {method: "POST", json: {body}}); showTicket(t.id, false); }
    catch (ex) { toast(ex.message); }
  };
  const rf = $("ticketReplyForm");
  if (rf) rf.onsubmit = async e => {
    e.preventDefault();
    const body = rf.body.value.trim(), close = e.submitter?.value === "close";
    if (!body) return toast("Write your reply first");
    rf.querySelectorAll("button").forEach(b => b.disabled = true);
    try {
      await api(`/api/tickets/${t.id}/reply`, {method: "POST", json: {body, close}});
      await teachAfter(rf, t.question, body);
      toast(close ? "Reply sent and ticket marked done" : "Reply sent to the customer");
      loaders.tickets(); refreshBadge();
    } catch (ex) { toast(ex.message); rf.querySelectorAll("button").forEach(b => b.disabled = false); }
  };
  if (scroll) box.scrollIntoView({behavior: "smooth", block: "start"});
}

// How the team can answer this customer: email from the dashboard, a call back, or no way back.
function replyBox(t) {
  if (t.status === "ai_resolved") return "";
  const who = esc(t.contact_name || "the customer");
  if (isEmail(t.contact)) {
    if (!t.email_on) return `<div class="reply-off small">Email isn't set up on this server yet, so you can't reply from here. Write to ${who} at ${contactLink(t.contact)}.</div>`;
    const done = t.status === "handoff" ? `<button class="primary" value="close">Send and mark done</button><button class="ghost" value="send">Send reply</button>`
      : `<button class="primary" value="send">Send reply</button>`;
    return `<form id="ticketReplyForm" class="reply-form" novalidate>
      <h3 class="mt">Reply to ${who}</h3>
      <textarea name="body" maxlength="5000" rows="5" placeholder="Write your answer. It's emailed to ${esc(t.contact.trim())} from your business name."></textarea>
      ${teachBox(t.question)}<div class="row">${done}</div>
      <p class="small muted">If they write back, their answer goes straight to your email inbox.${t.chat_id ? " If their chat is still open, they see it there too." : ""}</p></form>`;
  }
  const phone = (t.contact || t.caller || "").replace(/[^\d+]/g, "");
  if (phone.length >= 7) return `<div class="reply-call"><a class="btn ghost" href="tel:${esc(phone)}">Call back ${esc(t.contact || t.caller)}</a><span class="small muted">${who === "the customer" ? "They" : who} left a phone number, not an email.</span></div>`;
  return `<div class="reply-off small">${t.channel === "web" ? "The customer didn't leave an email or phone number, so there's no way to reply." : ""}</div>`;
}

async function setTicket(id, status, mail = false) {
  const note = status === "closed" ? (prompt("Add a note for your team (optional), e.g. 'Called back, fixed':") ?? null) : "";
  if (note === null) return;
  const notify = status === "closed" && mail && confirm("Also email the customer that their question is taken care of?");
  try { await api(`/api/tickets/${id}`, {method: "PATCH", json: {status, note, notify_customer: notify}}); }
  catch (ex) { return toast(notify ? `${ex.message} The ticket is still open.` : ex.message); }
  toast(status === "closed" ? (notify ? "Ticket closed and the customer was emailed" : "Ticket closed") : "Ticket reopened");
  loaders.tickets(); refreshBadge();
}

document.addEventListener("change", async e => {
  const sel = e.target.closest("[data-assign]"); if (!sel) return;
  try {
    await api(`/api/tickets/${sel.dataset.assign}/assign`, {method: "POST", json: {user_id: sel.value ? Number(sel.value) : null}});
    toast(sel.value ? `Assigned to ${sel.selectedOptions[0].textContent}` : "Unassigned");
    loaders.tickets();
  } catch (ex) { toast(ex.message); }
});
document.addEventListener("click", e => {
  const o = e.target.closest("[data-openticket]");
  if (o) showTicket(Number(o.dataset.openticket)).catch(ex => toast(ex.message));
  if (e.target.closest("[data-closedetail]")) { openTicket = null; $("ticketDetail").classList.add("hidden"); loaders.tickets(); }
});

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
      <td><button class="danger icon-btn" data-delcase="${c.id}" aria-label="Delete this test" title="Delete this test"><svg class="ico" aria-hidden="true"><use href="#i-trash"/></svg></button></td></tr>`;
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


const TOPIC_NAMES = {price: "prices", payment: "payment", location: "location", hours: "hours", contact: "contact details", plans: "plans"};
function howFound(a) {
  // How the answer was found, in plain words (for the team; customers never see it)
  if (a.handoff) return "not sure, passed to your team";
  if (a.mode === "hours") return "from your office hours";
  if (a.mode === "smalltalk") return "small talk";
  if (a.mode === "smalltalk+ai") return "everyday question, written by AI";
  if ((a.mode || "").startsWith("topic:")) return `found by topic: ${TOPIC_NAMES[a.mode.slice(6)] || a.mode.slice(6)}`;
  const mode = (a.mode || "").replace(/\+ai$/, "");
  const found = {hybrid: "found by meaning", semantic: "found by meaning", keyword: "found by keywords", heading: "found by topic"}[mode] || "answered";
  return (a.mode || "").endsWith("+ai") ? `${found}, written by AI` : found;
}


// ---------------- Install ----------------
// Is the chat on their website yet? The widget reports the site it loads on (see services/install.py).
function showInstall(s) {
  const pill = $("installStatus"), hint = $("installHint");
  if (s.widget_host) {
    pill.className = "live-pill on";
    pill.textContent = "Live";
    hint.innerHTML = `Your chat is on <b>${esc(s.widget_host)}</b>, last seen ${esc(ago(s.widget_seen_at))}. Customers can ask questions there now.`;
  } else {
    pill.className = "live-pill";
    pill.textContent = "Not on your website yet";
    hint.textContent = "Three steps, about five minutes. You don't need to be technical.";
  }
  const body = [
    `Hi, could you add our AskOwl chat to our website?`,
    ``,
    `Paste this one line just above </body> on every page (or in the site's footer / custom code settings):`,
    ``,
    s.widget_snippet,
    ``,
    `A chat bubble then appears in the bottom-right corner. Nothing else is needed.`,
    `Thank you!`,
  ].join("\n");
  $("emailDev").href = `mailto:?subject=${encodeURIComponent("Please add our chat to the website")}&body=${encodeURIComponent(body)}`;
}

loaders.install = async () => {
  const [s, u] = await Promise.all([api("/api/settings"), api("/api/voice/usage")]);
  $("snippet").textContent = s.widget_snippet;
  showInstall(s);
  $("webhook").textContent = s.voice_webhook_url;
  $("statusUrl").textContent = s.voice_status_url;
  $("widgetTest").href = s.widget_test_page;
  $("voiceProvider").value = s.voice_provider;
  showProvider(s.voice_provider);
  const f = $("limitsForm");
  f.voice_minutes_limit.value = s.voice_minutes_limit; f.voice_max_call_minutes.value = s.voice_max_call_minutes;
  renderUsage(u);
  await loadNumbers();
};

// ---------------- Phone numbers from AskOwl ----------------
let numbersState = null;
const NUMBER_STATUS = {active: `<span class="tag ok">Answering</span>`, pending: `<span class="tag warn">Setting up</span>`, failed: `<span class="tag bad">Not available</span>`};

async function loadNumbers() {
  const n = numbersState = await api("/api/numbers");
  const working = n.numbers.filter(x => x.status !== "failed").length;
  $("numbersOff").hidden = n.enabled;
  $("numbersAllowed").textContent = n.enabled ? `${working} of ${n.allowed} included in your plan` : "";
  $("numbersIntro").hidden = !n.enabled || working > 0;
  const warn = $("numbersWarn");
  warn.hidden = !(n.release_on && working);
  if (!warn.hidden) {
    const d = new Date(n.release_on).toLocaleDateString(undefined, {weekday: "long", month: "long", day: "numeric"});
    warn.innerHTML = `Your assistant is paused, so calls to ${working === 1 ? "this number" : "these numbers"} aren't being answered. <a href="#billing" data-go="billing">Choose a plan</a> by ${esc(d)} to keep ${working === 1 ? "it" : "them"}; after that ${working === 1 ? "it goes" : "they go"} back to the phone company.`;
  }
  const sel = $("numberCountry");
  if (!sel.options.length) sel.innerHTML = n.countries.map(c => `<option value="${c.code}">${esc(c.name)}</option>`).join("");
  $("numberSearch").classList.toggle("hidden", !n.enabled || !n.can_manage || working >= n.allowed);
  if (working >= n.allowed) $("numberResults").innerHTML = "";
  $("numbersList").innerHTML = n.numbers.map(x => `
    <div class="number-row">
      <div><div class="number-big">${esc(x.display)}</div>
        <div class="muted small">${esc([x.city, x.region].filter(Boolean).join(", ") || x.number)}${x.status === "failed" ? " · the phone company couldn't give us this one" : ""}</div></div>
      <div class="row">${x.status === "active" && n.release_on ? `<span class="tag warn">Paused</span>` : NUMBER_STATUS[x.status] || ""}
        ${x.status === "active" ? `<a class="ghost btnlink" href="tel:${esc(x.number)}">Call it</a>` : ""}
        ${n.can_manage ? `<button class="danger" data-release="${x.id}" data-number="${esc(x.display)}" data-state="${x.status}">${x.status === "failed" ? "Remove" : "Release"}</button>` : ""}</div>
    </div>`).join("");
  $("ownCarrier").open = !n.enabled && !working;
  if (n.numbers.some(x => x.status === "pending")) setTimeout(() => { if (current === "install") loadNumbers().catch(() => {}); }, 4000);
}

async function searchNumbers(e) {
  e.preventDefault();
  const f = e.target, q = new URLSearchParams();
  for (const k of ["country", "area_code", "city", "region"]) if (f[k].value.trim()) q.set(k, f[k].value.trim());
  $("numberErr").textContent = ""; $("numberResults").innerHTML = `<p class="muted small">Looking…</p>`;
  $("numberFind").disabled = true;
  try {
    const r = await api(`/api/numbers/search?${q}`);
    $("numberResults").innerHTML = r.numbers.length ? r.numbers.map(x => `
      <div class="number-pick">
        <div><div class="number-big">${esc(x.display)}</div><div class="muted small">${esc([x.city, x.region].filter(Boolean).join(", "))}</div></div>
        <button class="primary" data-get="${esc(x.number)}" data-display="${esc(x.display)}" data-city="${esc(x.city)}" data-region="${esc(x.region)}" data-country="${esc(x.country)}">Get this number</button>
      </div>`).join("")
      : `<p class="muted small">No numbers there right now. Try a nearby area code, or just a city.</p>`;
  } catch (ex) { $("numberResults").innerHTML = ""; $("numberErr").textContent = ex.message; }
  $("numberFind").disabled = false;
}

async function getNumber(b) {
  if (!confirm(`Get ${b.dataset.display} for your business? It's included in your plan, and calls to it are answered by AskOwl right away.`)) return;
  b.disabled = true; b.textContent = "Getting it…"; $("numberErr").textContent = "";
  try {
    const r = await api("/api/numbers", {method: "POST", json: {phone_number: b.dataset.get, city: b.dataset.city, region: b.dataset.region, country: b.dataset.country}});
    $("numberResults").innerHTML = "";
    toast(r.status === "active" ? `${r.display} is yours. Call it to try it.` : `Setting up ${r.display}…`);
    await loadNumbers();
    $("voiceProvider").value = "telnyx"; showProvider("telnyx");
  } catch (ex) { $("numberErr").textContent = ex.message; b.disabled = false; b.textContent = "Get this number"; await loadNumbers().catch(() => {}); }
}

async function releaseNumber(b) {
  const failed = b.dataset.state === "failed";
  if (!failed && !confirm(`Release ${b.dataset.number}? Calls to it will stop reaching your business straight away, and you may not get this number back.`)) return;
  b.disabled = true;
  try { await api(`/api/numbers/${b.dataset.release}`, {method: "DELETE"}); toast(failed ? "Removed." : `${b.dataset.number} released.`); await loadNumbers(); }
  catch (ex) { $("numberErr").textContent = ex.message; b.disabled = false; }
}

function minutesChart(series) {
  const W = 760, H = 160, pad = 26, n = series.length, bw = (W - pad) / n;
  const max = Math.max(1, ...series.map(d => d.minutes));
  const y = v => (H - 20) - (v / max) * (H - 34);
  const bars = series.map((d, i) => `<g><title>${d.date}: ${d.minutes} min</title><rect class="bar-ai" x="${pad + i * bw + bw * 0.15}" y="${y(d.minutes)}" width="${Math.max(1, bw * 0.7)}" height="${(H - 20) - y(d.minutes)}" rx="2"></rect></g>`).join("");
  const step = Math.ceil(n / 8);
  const labels = series.map((d, i) => i % step === 0 ? `<text class="axis" x="${pad + i * bw + bw / 2}" y="${H - 5}" text-anchor="middle">${d.date.slice(5)}</text>` : "").join("");
  const grid = `<text class="axis" x="0" y="${y(max) + 4}">${max}</text><text class="axis" x="0" y="${H - 20}">0</text><line x1="${pad}" x2="${W}" y1="${H - 20}" y2="${H - 20}" stroke="var(--line)"></line>`;
  return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Call minutes per day">${grid}${bars}${labels}</svg>`;
}

function showProvider(p) {
  document.querySelectorAll("[data-provider]").forEach(el => el.classList.toggle("hidden", el.dataset.provider !== p));
}

const CALL_STATUS = {in_progress: `<span class="tag">On the line</span>`, completed: `<span class="tag ok">Done</span>`, blocked: `<span class="tag warn">Over limit</span>`};

function renderUsage(u) {
  $("v-min").textContent = u.month_minutes;
  $("v-left").textContent = u.minutes_limit ? `${u.minutes_left} of ${u.minutes_limit} left` : "no monthly limit";
  $("v-calls").textContent = u.month_calls;
  $("v-avg").textContent = u.month_calls ? `about ${u.avg_call_minutes} min each` : "no calls yet";
  if (u.askowl_numbers) {  // AskOwl number: calls are part of the plan, nothing to pay per minute
    $("v-cost-label").textContent = "Phone numbers";
    $("v-cost").textContent = u.askowl_numbers;
    $("v-rate").textContent = "included in your plan";
  } else {
    $("v-cost-label").textContent = "Estimated phone cost";
    $("v-cost").textContent = usd(u.month_cost);
    $("v-rate").textContent = `≈ $${Number(u.cost_per_minute).toFixed(3)}/min on ${u.provider === "telnyx" ? "Telnyx" : "Twilio"}`;
  }
  $("v-blocked").textContent = u.month_blocked;
  $("voiceChart").innerHTML = u.series.some(d => d.minutes) ? minutesChart(u.series) : "";
  const len = c => c.seconds < 60 ? `${c.seconds}s` : `${Math.floor(c.seconds / 60)}m ${c.seconds % 60}s`;
  $("callTable").querySelector("tbody").innerHTML = u.calls.length ? u.calls.map(c =>
    `<tr><td class="small">${when(c.started_at)}</td><td>${esc(c.caller || "unknown")}</td><td>${len(c)}</td><td>${c.questions}</td><td>${CALL_STATUS[c.status] || esc(c.status)}</td></tr>`
  ).join("") : `<tr><td colspan="5" class="muted">No calls yet. Call your number to try it.</td></tr>`;
}

async function saveProvider() {
  const p = $("voiceProvider").value;
  showProvider(p);
  try { await api("/api/settings", {method: "PATCH", json: {voice_provider: p}}); toast(`Phone company: ${p === "telnyx" ? "Telnyx" : "Twilio"}`); renderUsage(await api("/api/voice/usage")); }
  catch (ex) { toast(ex.message); }
}

async function saveLimits(e) {
  e.preventDefault();
  const f = e.target, num = v => Math.max(0, parseInt(v, 10) || 0);
  try {
    await api("/api/settings", {method: "PATCH", json: {voice_minutes_limit: num(f.voice_minutes_limit.value), voice_max_call_minutes: num(f.voice_max_call_minutes.value)}});
    $("limitsMsg").textContent = "Saved."; setTimeout(() => ($("limitsMsg").textContent = ""), 2000);
    renderUsage(await api("/api/voice/usage"));
  } catch (ex) { $("limitsMsg").textContent = ex.message; }
}

// ---------------- Team ----------------
loaders.team = async () => {
  const t = await api("/api/team");
  const mine = t.my_role, canOwner = mine === "owner";
  const f = $("inviteForm");
  f.send_email.disabled = !t.email_enabled;
  f.send_email.checked = t.email_enabled;
  $("emailToggle").classList.toggle("muted", !t.email_enabled);
  $("inviteHelp").textContent = `AskOwl makes a private link that works once and stops working after ${t.invite_days} days.` +
    (t.email_enabled ? " We email it to them, and show it here too." : " Send it to them yourself (email, WhatsApp, text).");
  $("emailSetup").innerHTML = t.email_enabled
    ? `Email is on. <button class="link" id="testEmail">Send me a test email</button>`
    : `Email is off on this server, so links are sent by hand. To turn it on, add the <code>SMTP_</code> settings to the server's .env file (see docs/TERMINAL_GUIDE.md).`;
  $("inviteForm").role.querySelector('option[value="owner"]').disabled = !canOwner;
  const roleSelect = m => {
    const locked = m.id === t.me || (m.role === "owner" && !canOwner);
    if (locked) return `<span class="role-pill">${ROLE_NAME[m.role]}${m.id === t.me ? " (you)" : ""}</span>`;
    return `<select data-role="${m.id}">${["agent", "admin", "owner"].map(r =>
      `<option value="${r}" ${r === m.role ? "selected" : ""} ${r === "owner" && !canOwner ? "disabled" : ""}>${ROLE_NAME[r]}</option>`).join("")}</select>`;
  };
  $("memberTable").querySelector("tbody").innerHTML = t.members.map(m => {
    const removable = m.id !== t.me && (m.role !== "owner" || canOwner);
    return `<tr><td>${esc(m.name || "–")}</td><td>${esc(m.email)}</td><td>${roleSelect(m)}</td><td class="small">${when(m.joined_at)}</td>
      <td>${removable ? `<button class="danger" data-remove="${m.id}" data-name="${esc(m.name || m.email)}">Remove</button>` : ""}</td></tr>`;
  }).join("");
  $("pendingTable").querySelector("tbody").innerHTML = t.invites.length ? t.invites.map(i =>
    `<tr><td>${esc(i.email)}</td><td>${ROLE_NAME[i.role]}</td><td class="small">${when(i.expires_at)}</td>
      <td>${i.role !== "owner" || canOwner ? `<button class="ghost" data-cancelinv="${i.id}">Cancel</button>` : ""}</td></tr>`).join("")
    : `<tr><td colspan="4" class="muted">No open invites.</td></tr>`;
};

async function sendInvite(e) {
  e.preventDefault();
  const f = e.target, err = $("inviteErr"), email = f.email.value.trim();
  err.textContent = ""; $("inviteResult").classList.add("hidden");
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) return (err.textContent = "Enter a valid email.");
  $("inviteBtn").disabled = true;
  try {
    const r = await api("/api/team/invites", {method: "POST", json: {email, role: f.role.value, send_email: f.send_email.checked}});
    const who = `<b>${esc(r.email)}</b>`;
    $("inviteStatus").innerHTML = r.emailed
      ? `✓ Invite emailed to ${who}. If it doesn't arrive in a few minutes (check spam), copy the link below and send it yourself.`
      : r.email_error
        ? `<span class="err">The email couldn't be sent: ${esc(r.email_error)}</span> Copy the link and send it to ${who} yourself.`
        : `Send this link to ${who}. You won't see it again here, but you can always make a new invite.`;
    $("inviteLink").textContent = r.link;
    $("inviteResult").classList.remove("hidden");
    f.email.value = "";
    loaders.team();
  } catch (ex) { err.textContent = ex.message; }
  $("inviteBtn").disabled = false;
}

$("memberTable").addEventListener("change", async e => {
  const sel = e.target.closest("[data-role]"); if (!sel) return;
  try { await api(`/api/team/members/${sel.dataset.role}`, {method: "PATCH", json: {role: sel.value}}); toast("Role changed"); }
  catch (ex) { toast(ex.message); }
  loaders.team();
});
document.addEventListener("click", async e => {
  const rm = e.target.closest("[data-remove]"), cx = e.target.closest("[data-cancelinv]");
  const test = e.target.closest("#testEmail");
  try {
    if (test) {
      test.disabled = true;
      const r = await api("/api/team/test-email", {method: "POST"});
      toast(`Test email sent to ${r.sent_to}. Check your inbox (and spam).`);
      test.disabled = false;
    } else if (rm) {
      if (!confirm(`Remove ${rm.dataset.name}? They will be logged out and can't log in again.`)) return;
      await api(`/api/team/members/${rm.dataset.remove}`, {method: "DELETE"}); toast("Removed"); loaders.team();
    } else if (cx) {
      await api(`/api/team/invites/${cx.dataset.cancelinv}`, {method: "DELETE"}); toast("Invite cancelled"); loaders.team();
    }
  } catch (ex) { toast(ex.message); }
});

// ---------------- Connections (webhooks) ----------------
const HOOK_STYLE = {slack: "Slack", discord: "Discord", json: "Any tool"};
const HOOK_EVENT_NAMES = {
  "handoff.created": "New handoff", "handoff.updated": "Handoff changed",
  "appointment.booked": "Appointment booked", "appointment.cancelled": "Appointment cancelled", "appointment.rescheduled": "Appointment moved", "call.ended": "Call ended", "conversation.message": "Team replied (API)", "test": "Test",
};
const hookResult = d => !d ? `<span class="muted">Nothing sent yet</span>`
  : d.ok ? `<span class="tag ok">Delivered</span> <span class="muted small">${esc(HOOK_EVENT_NAMES[d.event] || d.event)} · ${when(d.at)}</span>`
  : `<span class="tag bad">Failed</span> <span class="small">${esc(d.error)}</span> <span class="muted small">${esc(HOOK_EVENT_NAMES[d.event] || d.event)} · ${when(d.at)}</span>`;

// Tools the AI can use (MCP): connect a server, then switch on the tools customers may use.
async function loadTools() {
  const r = await api("/api/tools");
  $("toolsForm").classList.toggle("hidden", !r.available);
  $("toolsErr").textContent = r.available ? "" : "Tools are on the Growth plan and up.";
  $("toolsList").innerHTML = r.servers.map(s => `
    <div class="tool-srv" data-srv="${s.id}">
      <div class="tool-head"><b>${esc(s.name)}</b><span class="muted small">${esc(s.url)}</span>
        <span class="tag ${s.active ? "ok" : "gray"}">${s.active ? "On" : "Paused"}</span>
        <span class="muted small">${s.uses ? `Used ${s.uses} time${s.uses > 1 ? "s" : ""}` : "Not used yet"}${s.last_status ? ` · ${esc(s.last_status)}` : ""}</span></div>
      <div class="tool-list">${s.tools.map(t => `<label class="check"><input type="checkbox" data-tool="${esc(t.name)}" ${t.enabled ? "checked" : ""}>
        <span><b>${esc(t.name)}</b> <span class="muted small">${esc(t.description || "")}</span></span></label>`).join("")}</div>
      <div class="row"><button class="ghost" data-toolact="save">Save tools</button><button class="ghost" data-toolact="refresh">Refresh list</button>
        <button class="ghost" data-toolact="pause">${s.active ? "Pause" : "Turn on"}</button><button class="danger" data-toolact="remove">Remove</button></div>
    </div>`).join("");
  $("toolsList").querySelectorAll("[data-toolact]").forEach(b => b.onclick = async () => {
    const box = b.closest("[data-srv]"), id = box.dataset.srv, act = b.dataset.toolact;
    const s = r.servers.find(x => String(x.id) === id);
    try {
      if (act === "save") {
        const enabled = [...box.querySelectorAll("[data-tool]:checked")].map(x => x.dataset.tool);
        await api(`/api/tools/${id}`, {method: "PATCH", json: {enabled}}); toast(enabled.length ? `${enabled.length} tool(s) on` : "All tools off");
      } else if (act === "refresh") { await api(`/api/tools/${id}/refresh`, {method: "POST"}); toast("Tool list refreshed"); }
      else if (act === "pause") { await api(`/api/tools/${id}`, {method: "PATCH", json: {enabled: s.tools.filter(t => t.enabled).map(t => t.name), active: !s.active}}); toast(s.active ? "Paused" : "Turned on"); }
      else if (act === "remove") { if (!confirm(`Remove ${s.name}? AskOwl stops using its tools.`)) return; await api(`/api/tools/${id}`, {method: "DELETE"}); toast("Removed"); }
      await loadTools();
    } catch (ex) { toast(ex.message); }
  });
}
$("toolsForm").onsubmit = async e => {
  e.preventDefault();
  const f = e.target, btn = $("toolsAdd");
  if (!f.url.value.trim()) return ($("toolsErr").textContent = "Enter the tool server's address.");
  btn.disabled = true; btn.textContent = "Connecting…"; $("toolsErr").textContent = "";
  try {
    const s = await api("/api/tools", {method: "POST", json: {name: f.name.value, url: f.url.value.trim(), key: f.key.value}});
    f.reset(); toast(`Connected: ${s.tools.length} tools found. Switch on the ones customers may use.`); await loadTools();
  } catch (ex) { $("toolsErr").textContent = ex.message; }
  btn.disabled = false; btn.textContent = "Connect and list tools";
};

loaders.connections = async () => {
  loadTools().catch(ex => { $("toolsErr").textContent = ex.message; });
  loadApps().catch(ex => { $("appsErr").textContent = ex.message; });
  loadActions().catch(ex => { $("actionErr").textContent = ex.message; });
  const r = await api("/api/webhooks");
  const box = $("hookEvents");
  if (!box.dataset.ready) {
    box.innerHTML = `<legend>Send these events</legend>` + r.events.map((e, i) =>
      `<label class="check"><input type="checkbox" name="events" value="${esc(e.name)}" ${i < 3 ? "checked" : ""}>
        <span><b>${esc(HOOK_EVENT_NAMES[e.name] || e.name)}</b> <span class="muted small">${esc(e.description)}</span></span></label>`).join("");
    box.dataset.ready = "1";
  }
  $("hookAdd").disabled = r.webhooks.length >= r.limit;
  $("hookErr").textContent = r.webhooks.length >= r.limit ? `You have the maximum of ${r.limit} connections.` : "";
  $("hookSample").textContent = JSON.stringify({
    id: "evt_8f2c…", event: "handoff.created", created_at: "2026-12-14T15:04:05+00:00",
    summary: "Ticket #42: Ana Diaz (ana@example.com) needs a person. Question: “Do you take walk-ins?”",
    business: {id: 3, name: session.get().org.name, slug: session.get().org.slug},
    data: {id: 42, channel: "web", question: "Do you take walk-ins?", contact_name: "Ana Diaz", contact: "ana@example.com",
           status: "handoff", assigned_to: "", change: "created", link: "https://…/app/#tickets"},
  }, null, 2);
  $("hookList").innerHTML = r.webhooks.map(w => `
    <div class="card" data-hook="${w.id}">
      <div class="hook-head">
        <h2>${esc(w.description || (w.style === "json" ? "Connection" : HOOK_STYLE[w.style] + " connection"))}
          ${w.active ? `<span class="tag ok">On</span>` : `<span class="tag warn">Paused</span>`}
          <span class="pill">${HOOK_STYLE[w.style]}</span></h2>
      </div>
      <div class="hook-url">${esc(w.url)}</div>
      ${w.disabled_reason ? `<p class="err small">${esc(w.disabled_reason)} Fix the address or the receiving tool, then turn it back on.</p>` : ""}
      <p class="small">Sends: ${w.events.map(e => esc(HOOK_EVENT_NAMES[e] || e)).join(", ")}</p>
      <p class="small">Last send: ${hookResult(w.last)}</p>
      <div class="row wrap">
        <button class="ghost" data-hooktest="${w.id}">Send test</button>
        <button class="ghost" data-hooktoggle="${w.id}" data-on="${w.active}">${w.active ? "Pause" : "Turn on"}</button>
        <button class="ghost" data-hooklog="${w.id}">Recent sends</button>
        <button class="ghost" data-hooksecret="${w.id}">Show secret</button>
        <button class="danger" data-hookdel="${w.id}">Remove</button>
      </div>
      <div class="hidden mt-s" data-secretbox="${w.id}">
        <p class="small">Signing secret (for developers checking <code>X-AskOwl-Signature</code>):
          <span class="hook-secret">${esc(w.secret)}</span>
          <button class="link" data-hooknewsecret="${w.id}">Make a new secret</button></p>
      </div>
      <div class="hidden mt-s" data-logbox="${w.id}"></div>
    </div>`).join("") || `<div class="card empty muted">No connections yet. Add an address above.</div>`;
};

async function addHook(e) {
  e.preventDefault();
  const f = e.target, err = $("hookErr");
  const events = [...f.querySelectorAll('input[name="events"]:checked')].map(x => x.value);
  err.textContent = "";
  if (!/^https?:\/\/\S+$/.test(f.url.value.trim())) return (err.textContent = "Paste the address, starting with https://");
  if (!events.length) return (err.textContent = "Pick at least one event to send.");
  $("hookAdd").disabled = true;
  try {
    await api("/api/webhooks", {method: "POST", json: {url: f.url.value.trim(), description: f.description.value, events}});
    f.url.value = ""; f.description.value = "";
    toast("Connection added. Press “Send test” to try it.");
    await loaders.connections();
  } catch (ex) { err.textContent = ex.message; $("hookAdd").disabled = false; }
}
$("hookForm").onsubmit = addHook;

$("hookList").addEventListener("click", async e => {
  const b = e.target.closest("button"); if (!b) return;
  const d = b.dataset;
  try {
    if (d.hooktest) {
      b.disabled = true; b.textContent = "Sending…";
      const r = await api(`/api/webhooks/${d.hooktest}/test`, {method: "POST"});
      toast(r.ok ? `Test delivered (answer ${r.status_code}).` : `Test failed: ${r.error}`);
      await loaders.connections();
    } else if (d.hooktoggle) {
      await api(`/api/webhooks/${d.hooktoggle}`, {method: "PATCH", json: {active: d.on !== "true"}});
      toast(d.on === "true" ? "Paused" : "Turned on"); await loaders.connections();
    } else if (d.hooksecret) {
      const box = document.querySelector(`[data-secretbox="${d.hooksecret}"]`);
      box.classList.toggle("hidden"); b.textContent = box.classList.contains("hidden") ? "Show secret" : "Hide secret";
    } else if (d.hooknewsecret) {
      if (!confirm("Make a new secret? Anything checking the old one will start rejecting AskOwl's requests until you update it.")) return;
      await api(`/api/webhooks/${d.hooknewsecret}/secret`, {method: "POST"});
      toast("New secret made"); await loaders.connections();
      document.querySelector(`[data-secretbox="${d.hooknewsecret}"]`)?.classList.remove("hidden");
    } else if (d.hooklog) {
      const box = document.querySelector(`[data-logbox="${d.hooklog}"]`);
      if (!box.classList.contains("hidden")) return box.classList.add("hidden");
      const rows = await api(`/api/webhooks/${d.hooklog}/deliveries`);
      box.innerHTML = rows.length ? `<table><thead><tr><th>Time</th><th>Event</th><th>Result</th><th>Tries</th></tr></thead><tbody>${rows.map(x =>
        `<tr><td class="small">${when(x.at)}</td><td>${esc(HOOK_EVENT_NAMES[x.event] || x.event)}</td>
          <td>${x.ok ? `<span class="tag ok">${x.status_code}</span>` : `<span class="tag bad">${x.status_code || "–"}</span> <span class="small">${esc(x.error)}</span>`}</td>
          <td>${x.attempts}</td></tr>`).join("")}</tbody></table>` : `<p class="muted small">Nothing sent yet.</p>`;
      box.classList.remove("hidden");
    } else if (d.hookdel) {
      if (!confirm("Remove this connection? AskOwl will stop sending to it.")) return;
      await api(`/api/webhooks/${d.hookdel}`, {method: "DELETE"}); toast("Removed"); await loaders.connections();
    }
  } catch (ex) { toast(ex.message); await loaders.connections().catch(() => {}); }
});

// ---------------- WhatsApp, Messenger, Instagram (admins) ----------------
const APP_ID_LABEL = {whatsapp: "Phone number ID", messenger: "Page ID", instagram: "Instagram account ID"};
async function loadApps() {
  const r = await api("/api/channels");
  $("appsWebhook").innerHTML = `Webhook (already set up on the server): <code>${esc(r.webhook_url)}</code>`;
  $("appsForm").classList.toggle("hidden", !r.ready);
  $("appsErr").textContent = r.ready ? "" : "Messaging apps aren't set up on this server yet (the server needs its Meta app keys).";
  $("appsList").innerHTML = r.connected.map(c => `
    <div class="app-row" data-app="${c.id}">
      <span class="app-badge ${c.kind}">${esc(c.kind_name)}</span>
      <div class="grow"><b>${esc(c.label || c.external_id)}</b>
        <div class="small muted">${c.last_message_at ? `Last message ${when(c.last_message_at)}` : "No messages yet"} · ID ${esc(c.external_id)}</div>
        ${c.last_error ? `<div class="small err">Last send failed: ${esc(c.last_error)}</div>` : ""}</div>
      ${c.active ? `<span class="tag ok">On</span>` : `<span class="tag warn">Paused</span>`}
      <button class="ghost" data-apptoggle="${c.id}" data-on="${c.active}">${c.active ? "Pause" : "Turn on"}</button>
      <button class="danger" data-appdel="${c.id}">Disconnect</button>
    </div>`).join("");
}
$("appsForm").kind.onchange = e => { $("appsIdLabel").textContent = APP_ID_LABEL[e.target.value]; };
$("appsForm").onsubmit = async e => {
  e.preventDefault();
  const f = e.target, err = $("appsErr");
  err.textContent = "";
  if (!/^\d{5,40}$/.test(f.external_id.value.trim())) return (err.textContent = `Paste the ${APP_ID_LABEL[f.kind.value]} (digits only).`);
  if (f.token.value.trim().length < 20) return (err.textContent = "Paste the access token from Meta.");
  $("appsAdd").disabled = true; $("appsAdd").textContent = "Checking with Meta…";
  try {
    const c = await api("/api/channels", {method: "POST", json: {kind: f.kind.value, external_id: f.external_id.value.trim(), token: f.token.value.trim()}});
    f.external_id.value = ""; f.token.value = "";
    toast(`${c.kind_name} connected: ${c.label || c.external_id}`);
    await loadApps();
  } catch (ex) { err.textContent = ex.message; }
  $("appsAdd").disabled = false; $("appsAdd").textContent = "Connect";
};
$("appsList").addEventListener("click", async e => {
  const b = e.target.closest("button"); if (!b) return;
  try {
    if (b.dataset.apptoggle) {
      await api(`/api/channels/${b.dataset.apptoggle}`, {method: "PUT", json: {active: b.dataset.on !== "true"}});
      toast(b.dataset.on === "true" ? "Paused" : "Turned on");
    } else if (b.dataset.appdel) {
      if (!confirm("Disconnect this account? AskOwl stops answering messages sent to it.")) return;
      await api(`/api/channels/${b.dataset.appdel}`, {method: "DELETE"}); toast("Disconnected");
    }
    await loadApps();
  } catch (ex) { toast(ex.message); }
});

// ---------------- Order and account lookups (admins) ----------------
let actionRows = [];
async function loadActions() {
  actionRows = await api("/api/actions");
  $("actionsList").innerHTML = actionRows.map(a => `
    <div class="act-row" data-act="${a.id}">
      <div class="grow"><b>${esc(a.name)}</b> ${a.active ? "" : `<span class="tag warn">Paused</span>`}
        <div class="small muted">Starts on: ${esc(a.keywords)} · asks for their ${esc(a.input_label)}</div>
        <div class="small mono">${esc(a.url)}</div>
        <div class="small muted">${a.uses ? `Used ${a.uses} time${a.uses > 1 ? "s" : ""} · last: ${esc(a.last_status)}` : "Not used yet"}</div>
        <div class="hidden small mt-s" data-actsecret="${a.id}">Signing secret: <code>${esc(a.secret)}</code></div>
        <form class="act-test hidden" data-acttestform="${a.id}" novalidate><input name="value" maxlength="100" placeholder="A real ${esc(a.input_label)} to try"><button class="ghost">Try it</button></form>
        <div class="act-out hidden" data-actout="${a.id}"></div></div>
      <div class="act-btns"><button class="ghost" data-acttest="${a.id}">Test</button><button class="ghost" data-actedit="${a.id}">Edit</button>
        <button class="ghost" data-actkey="${a.id}">Secret</button><button class="danger" data-actdel="${a.id}">Remove</button></div>
    </div>`).join("") || `<p class="muted small">No lookups yet. Add one below.</p>`;
}
function actionFormReset() {
  const f = $("actionForm"); f.reset(); f.id.value = "";
  $("actionSave").textContent = "Add lookup"; $("actionCancel").classList.add("hidden"); $("actionErr").textContent = "";
}
$("actionCancel").onclick = actionFormReset;
$("actionForm").onsubmit = async e => {
  e.preventDefault();
  const f = e.target, err = $("actionErr");
  const body = {name: f.name.value.trim(), keywords: f.keywords.value.trim(), input_label: f.input_label.value.trim() || "order number",
                input_kind: f.input_kind.value, url: f.url.value.trim(), active: true};
  err.textContent = "";
  if (!body.name || !body.keywords) return (err.textContent = "Give it a name and at least one word that starts it.");
  if (!body.url.includes("{input}")) return (err.textContent = "Put {input} in the address where the customer's answer goes.");
  try {
    if (f.id.value) { body.active = actionRows.find(a => a.id === +f.id.value)?.active ?? true; await api(`/api/actions/${f.id.value}`, {method: "PUT", json: body}); toast("Saved"); }
    else { await api("/api/actions", {method: "POST", json: body}); toast("Lookup added. Press Test to try it."); }
    actionFormReset(); await loadActions();
  } catch (ex) { err.textContent = ex.message; }
};
$("actionsList").addEventListener("click", async e => {
  const b = e.target.closest("button[data-acttest],button[data-actedit],button[data-actkey],button[data-actdel]"); if (!b) return;
  const d = b.dataset;
  if (d.acttest) { const f = document.querySelector(`[data-acttestform="${d.acttest}"]`); f.classList.toggle("hidden"); f.value.focus(); return; }
  if (d.actkey) { document.querySelector(`[data-actsecret="${d.actkey}"]`).classList.toggle("hidden"); return; }
  if (d.actedit) {
    const a = actionRows.find(x => x.id === +d.actedit), f = $("actionForm");
    f.id.value = a.id; f.name.value = a.name; f.keywords.value = a.keywords; f.input_label.value = a.input_label;
    f.input_kind.value = a.input_kind; f.url.value = a.url;
    $("actionSave").textContent = "Save changes"; $("actionCancel").classList.remove("hidden");
    f.scrollIntoView({behavior: "smooth", block: "center"}); return;
  }
  if (d.actdel) {
    if (!confirm("Remove this lookup?")) return;
    try { await api(`/api/actions/${d.actdel}`, {method: "DELETE"}); toast("Removed"); await loadActions(); } catch (ex) { toast(ex.message); }
  }
});
$("actionsList").addEventListener("submit", async e => {
  e.preventDefault();
  const f = e.target, id = f.dataset.acttestform, out = document.querySelector(`[data-actout="${id}"]`);
  const value = f.value.value.trim(); if (!value) return;
  out.classList.remove("hidden"); out.innerHTML = `<p class="small muted">Asking your system…</p>`;
  try {
    const r = await api(`/api/actions/${id}/test`, {method: "POST", json: {value}});
    out.innerHTML = `<p class="small"><b>Your system answered:</b> ${r.status ? `<span class="tag ${r.status < 300 ? "ok" : r.status === 404 ? "warn" : "bad"}">${r.status}</span>` : `<span class="tag bad">No answer</span>`}</p>
      ${r.body ? `<pre class="small">${esc(r.body)}</pre>` : ""}<p class="small"><b>The customer would read:</b></p><div class="bubble ai">${esc(r.answer)}</div>`;
  } catch (ex) { out.innerHTML = `<p class="err small">${esc(ex.message)}</p>`; }
});

// ---------------- My account ----------------
loaders.account = async () => {
  const s = session.get();
  const pf = $("profileForm");
  pf.name.value = s.user.name || "";
  pf.notify_handoffs.checked = s.user.notify_handoffs !== false;
  pf.notify_calls.checked = s.user.notify_calls !== false;
  $("accName").textContent = s.user.name || s.user.email;
  $("accEmail").textContent = s.user.name ? s.user.email : "";
  $("accRole").textContent = ROLE_NAME[s.user.role] || "";
  $("accOrg").textContent = s.org.name;
  const googleOnly = s.user.google && !s.user.has_password;
  $("googleNote").classList.toggle("hidden", !googleOnly);
  $("currentPwLabel").classList.toggle("hidden", googleOnly);
  $("passwordTitle").textContent = googleOnly ? "Choose a password (optional)" : "Change password";
  showNotifyState();
};

async function saveProfile(e) {
  e.preventDefault();
  const f = e.target, msg = $("profileMsg");
  try {
    const me = await api("/api/auth/me", {method: "PATCH", json: {name: f.name.value.trim(), notify_handoffs: f.notify_handoffs.checked, notify_calls: f.notify_calls.checked}});
    session.set({...session.get(), ...me});
    loaders.account();
    msg.textContent = "Saved."; setTimeout(() => (msg.textContent = ""), 2000);
  } catch (ex) { msg.textContent = ex.message; }
}

async function changePassword(e) {
  e.preventDefault();
  const f = e.target, msg = $("passwordMsg");
  msg.className = "small err";
  if (f.new_password.value.length < 8) return (msg.textContent = "New password must be at least 8 characters.");
  if (f.new_password.value !== f.new_password2.value) return (msg.textContent = "The new passwords don't match.");
  try {
    const s = await api("/api/auth/password", {method: "POST", json: {current_password: f.current_password.value, new_password: f.new_password.value}});
    session.set(s);  // this device stays logged in; others are logged out
    f.reset(); loaders.account();
    msg.className = "small muted"; msg.textContent = "Password saved. Other devices have been logged out.";
  } catch (ex) { msg.textContent = ex.message; }
}

// ---------------- Invoices ----------------
let contractsCache = [];
const AUDIT_STATUS = {review: "Needs review", disputed: "Disputed with vendor", resolved: "Resolved (money back)", approved: "Approved"};

loaders.invoices = async () => {
  const [contracts, hist] = await Promise.all([api("/api/contracts"), api("/api/invoice/audits")]);
  contractsCache = contracts;
  $("a-count").textContent = hist.audits.length;
  $("a-found").textContent = usd(hist.total_found);
  $("a-recovered").textContent = usd(hist.total_recovered);
  $("sampleContract").classList.toggle("hidden", contracts.some(c => c.notes === "Sample contract"));
  $("contracts").innerHTML = contracts.length ? contracts.map(c => `
    <div class="contract-row"><div><b>${esc(c.vendor)}</b>
      <div class="reply">${Object.keys(c.rates).length} item(s)${Object.keys(c.usage).length ? ` · usage for ${Object.keys(c.usage).length}` : ""}${c.notes ? " · " + esc(c.notes) : ""}</div></div>
      <div><button class="ghost" data-editc="${c.id}">Edit</button> <button class="danger" data-delc="${c.id}">Remove</button></div></div>`).join("")
    : `<div class="empty">No contracts yet. Add one with the prices you agreed with a vendor, or try the sample.</div>`;
  const sel = $("auditContract"), keep = sel.value;
  sel.innerHTML = `<option value="">Detect from vendor name</option>` + contracts.map(c => `<option value="${c.id}">${esc(c.vendor)}</option>`).join("");
  sel.value = contracts.some(c => String(c.id) === keep) ? keep : "";
  $("auditTable").querySelector("tbody").innerHTML = hist.audits.length ? hist.audits.map(a => `
    <tr><td class="small">${when(a.created_at)}</td><td>${esc(a.vendor)}</td><td>${esc(a.invoice_number || a.filename)}</td>
      <td class="money">${usd(a.billed_total)}</td><td class="money">${a.potential_savings ? `<b>${usd(a.potential_savings)}</b>` : "–"}</td>
      <td><select class="status" data-status-audit="${a.id}">${Object.entries(AUDIT_STATUS).map(([k, v]) => `<option value="${k}" ${k === a.status ? "selected" : ""}>${v}</option>`).join("")}</select></td>
      <td><button class="link" data-viewaudit="${a.id}">View</button></td></tr>`).join("")
    : `<tr><td colspan="7" class="muted">No invoices checked yet.</td></tr>`;
};

function rateRow(item = "", price = "", used = "") {
  const tr = document.createElement("tr");
  tr.innerHTML = `<td><input name="item" value="${esc(item)}" placeholder="e.g. CDN Bandwidth (GB)"></td>
    <td><input name="price" type="number" step="any" min="0" value="${esc(price)}" placeholder="0.030"></td>
    <td><input name="used" type="number" step="any" min="0" value="${esc(used)}" placeholder="optional"></td>
    <td><button type="button" class="danger" data-delrow>✕</button></td>`;
  $("contractForm").querySelector("tbody").appendChild(tr);
}

function openContractForm(c) {
  const f = $("contractForm");
  f.reset(); f.querySelector("tbody").innerHTML = ""; $("contractErr").textContent = "";
  f.id.value = c ? c.id : "";
  f.vendor.value = c ? c.vendor : "";
  const items = c ? Object.keys(c.rates) : [];
  items.forEach(k => rateRow(k, c.rates[k], c.usage[k] ?? ""));
  if (!items.length) { rateRow(); rateRow(); }
  f.classList.remove("hidden"); f.vendor.focus();
}

async function saveContract(e) {
  e.preventDefault();
  const f = e.target, err = $("contractErr");
  const vendor = f.vendor.value.trim(), rates = {}, usage = {};
  for (const tr of f.querySelectorAll("tbody tr")) {
    const item = tr.querySelector("[name=item]").value.trim();
    const price = tr.querySelector("[name=price]").value, used = tr.querySelector("[name=used]").value;
    if (!item && !price) continue;
    if (!item || price === "" || +price < 0) return (err.textContent = "Every item needs a name and an agreed price.");
    rates[item] = +price;
    if (used !== "") usage[item] = +used;
  }
  if (vendor.length < 2) return (err.textContent = "Enter the vendor name.");
  if (!Object.keys(rates).length) return (err.textContent = "Add at least one item with its agreed price.");
  try {
    const id = f.id.value;
    await api(id ? `/api/contracts/${id}` : "/api/contracts", {method: id ? "PUT" : "POST", json: {vendor, rates, usage}});
    f.classList.add("hidden"); toast("Contract saved"); loaders.invoices();
  } catch (ex) { err.textContent = ex.message; }
}

const FLAG_LABEL = {rate_overcharge: "Price above contract", quantity_over_usage: "More than you used", duplicate: "Charged twice",
  math_error: "Maths error", not_in_contract: "Not in contract", total_mismatch: "Total doesn't add up", vendor_mismatch: "Different vendor"};

function renderInvoice(r) {
  const rows = r.flags.map(f => `<tr><td><span class="tag bad">${FLAG_LABEL[f.type] || esc(f.type)}</span></td><td>${esc(f.item)}<div class="reply">${esc(f.message)}</div></td><td class="money">${usd(f.overcharge)}</td></tr>`).join("");
  $("invOut").innerHTML = `<div class="bubble" style="white-space:normal">
    <div class="title-row"><div><b>${esc(r.vendor)}</b> · ${esc(r.invoice_number || "invoice")}<div class="reply">${r.line_count} line(s) · billed ${usd(r.billed_total)} → should be ${usd(r.expected_total)}</div></div>
    <div style="text-align:right"><div class="savings">${usd(r.potential_savings)}</div><div class="reply">to dispute</div></div></div>
    ${r.flags.length ? `<table style="margin-top:10px"><thead><tr><th>Problem</th><th>Detail</th><th>Amount</th></tr></thead><tbody>${rows}</tbody></table>`
      : `<p><span class="tag ok">Approved</span> Every line matches the contract.</p>`}</div>`;
}

async function runAudit(request) {
  $("invOut").innerHTML = `<p class="muted">Checking…</p>`;
  try { renderInvoice(await request()); loaders.invoices(); }
  catch (ex) { $("invOut").innerHTML = `<div class="err">${esc(ex.message)}</div>`; }
}

$("newContract").onclick = () => openContractForm(null);
$("cancelContract").onclick = () => $("contractForm").classList.add("hidden");
$("addRateRow").onclick = () => rateRow();
$("contractForm").onsubmit = saveContract;
$("contractForm").addEventListener("click", e => { if (e.target.closest("[data-delrow]")) e.target.closest("tr").remove(); });
$("contractForm").addEventListener("input", () => ($("contractErr").textContent = ""));
$("sampleContract").onclick = async () => { try { await api("/api/contracts/sample", {method: "POST"}); toast("Sample contract added"); loaders.invoices(); } catch (ex) { toast(ex.message); } };
$("contracts").addEventListener("click", async (e) => {
  const ed = e.target.closest("[data-editc]"), del = e.target.closest("[data-delc]");
  if (ed) openContractForm(contractsCache.find(c => String(c.id) === ed.dataset.editc));
  if (del && confirm("Remove this contract? Past audits are kept.")) {
    try { await api(`/api/contracts/${del.dataset.delc}`, {method: "DELETE"}); toast("Contract removed"); loaders.invoices(); } catch (ex) { toast(ex.message); }
  }
});
$("togglePaste").onclick = () => $("pasteBox").classList.toggle("hidden");
$("loadSampleInv").onclick = async () => ($("inv").value = (await api("/api/invoice/sample")).text);
$("invBtn").onclick = () => {
  const text = $("inv").value.trim();
  if (!text) return ($("invOut").innerHTML = `<div class="err">Paste an invoice first.</div>`);
  const contract_id = $("auditContract").value ? +$("auditContract").value : null;
  runAudit(() => api("/api/invoice/check", {method: "POST", json: {text, contract_id}}));
};
$("inv").addEventListener("input", () => { if ($("invOut").querySelector(".err")) $("invOut").innerHTML = ""; });
$("invFile").onchange = (e) => {
  const f = e.target.files[0]; if (!f) return;
  const form = new FormData(); form.append("file", f);
  if ($("auditContract").value) form.append("contract_id", $("auditContract").value);
  e.target.value = "";
  runAudit(() => api("/api/invoice/upload", {method: "POST", form}));
};
$("auditTable").addEventListener("change", async (e) => {
  const s = e.target.closest("[data-status-audit]"); if (!s) return;
  try { await api(`/api/invoice/audits/${s.dataset.statusAudit}`, {method: "PATCH", json: {status: s.value}}); toast("Status updated"); loaders.invoices(); }
  catch (ex) { toast(ex.message); }
});
$("auditTable").addEventListener("click", async (e) => {
  const v = e.target.closest("[data-viewaudit]"); if (!v) return;
  try { renderInvoice((await api(`/api/invoice/audits/${v.dataset.viewaudit}`)).result); $("invOut").scrollIntoView({behavior: "smooth", block: "center"}); }
  catch (ex) { toast(ex.message); }
});

// ---------------- Settings ----------------
loaders.settings = async () => {
  const s = await api("/api/settings");
  const f = $("settingsForm");
  f.name.value = s.name; f.greeting.value = s.greeting; f.greeting.placeholder = s.default_greeting;
  f.handoff_number.value = s.handoff_number;
  showBrand(s);
  f.voice_style.innerHTML = s.voices.map(v => `<option value="${v.key}" data-accent="${v.accent}" data-gender="${v.gender}">${esc(v.label)}</option>`).join("");
  f.voice_style.value = s.voice_style;
  f.voice_realtime.checked = !!s.voice_realtime;
  $("engine").innerHTML = `Answers: <b>${esc(s.ai_mode)}</b><br>Search: <b>${esc(s.search_mode)}</b>`;
  await loadBookingSettings();
  await loadIntake();
  await loadLanguages();
  await loadSpam();
  await loadOffice();
};

// ---------------- Office hours (admins) ----------------
function officeHoursRows(hours) {
  $("officeRows").innerHTML = DAYS.map((d, i) => {
    const h = hours.find(x => x.day === i);
    return `<tr><td>${d}</td><td><input type="checkbox" data-oopen="${i}" ${h ? "checked" : ""} aria-label="Open on ${d}"></td>
      <td><input type="time" data-ostart="${i}" value="${h ? h.start : "09:00"}" aria-label="${d} opens"></td>
      <td><input type="time" data-oend="${i}" value="${h ? h.end : "17:00"}" aria-label="${d} closes"></td></tr>`;
  }).join("");
}
function closedRow(c = {}) {
  const row = document.createElement("div");
  row.className = "closed-row";
  row.innerHTML = `<label class="inline">From <input type="date" name="from" value="${esc(c.from || "")}"></label>
    <label class="inline">to <input type="date" name="to" value="${esc(c.to || "")}"></label>
    <input name="note" maxlength="80" placeholder="Reason, e.g. Christmas" value="${esc(c.note || "")}" aria-label="Reason">
    <button type="button" class="link" data-closeddel>Remove</button>`;
  return row;
}
function officeNow(r) {
  const el = $("officeNow");
  el.textContent = r.enabled ? (r.now.open ? "Right now: open. " : "Right now: closed. ") + r.now.text : "Off: customers aren't told about opening hours.";
  el.className = "office-now small " + (r.enabled ? (r.now.open ? "is-open" : "is-closed") : "muted");
}
async function loadOffice() {
  const r = await api("/api/settings/hours"), f = $("officeForm");
  f.enabled.checked = r.enabled; f.timezone.value = r.timezone; f.message.value = r.message; f.after_hours_number.value = r.after_hours_number;
  officeHoursRows(r.hours);
  $("closedRows").innerHTML = ""; r.closed.forEach(c => $("closedRows").appendChild(closedRow(c)));
  officeNow(r); $("officeMsg").textContent = "";
}
$("officeCopy").onclick = async () => { officeHoursRows((await api("/api/booking/settings")).hours); toast("Copied. Save to keep them."); };
$("closedAdd").onclick = () => { const r = closedRow(); $("closedRows").appendChild(r); r.querySelector("input").focus(); };
$("closedRows").addEventListener("click", e => { if (e.target.dataset.closeddel !== undefined) e.target.closest(".closed-row").remove(); });
$("officeForm").onsubmit = async e => {
  e.preventDefault();
  const f = e.target, msg = $("officeMsg");
  const hours = DAYS.map((_, i) => document.querySelector(`[data-oopen="${i}"]`).checked
    ? {day: i, start: document.querySelector(`[data-ostart="${i}"]`).value, end: document.querySelector(`[data-oend="${i}"]`).value} : null).filter(Boolean);
  const closed = [...$("closedRows").children].map(r => ({from: r.querySelector('[name="from"]').value, to: r.querySelector('[name="to"]').value, note: r.querySelector('[name="note"]').value.trim()}))
    .filter(c => c.from || c.to || c.note);
  msg.className = "small err";
  if (closed.some(c => !c.from)) return (msg.textContent = "Each closed period needs a start date.");
  try {
    const r = await api("/api/settings/hours", {method: "PUT", json: {
      enabled: f.enabled.checked, timezone: f.timezone.value.trim(), hours, closed,
      message: f.message.value, after_hours_number: f.after_hours_number.value.trim(),
    }});
    officeNow(r); msg.className = "small muted"; msg.textContent = "Saved.";
    setTimeout(() => { if (msg.textContent === "Saved.") msg.textContent = ""; }, 2000);
  } catch (ex) { msg.textContent = ex.message; }
};

// ---------------- Spam calls (admins) ----------------
function drawSpam(r) {
  document.querySelectorAll('#spamMode input').forEach(i => i.checked = i.value === r.mode);
  $("spamSales").checked = r.end_sales; $("spamAuto").checked = r.auto_block;
  $("spamStat").textContent = `${r.blocked_this_month} spam call${r.blocked_this_month === 1 ? "" : "s"} stopped this month.`;
  $("spamTable").innerHTML = r.numbers.length
    ? `<thead><tr><th>Number</th><th></th><th>Note</th><th>Added</th><th></th></tr></thead><tbody>` + r.numbers.map(n => `<tr>
        <td><code>${esc(n.number)}</code></td>
        <td><span class="tag ${n.kind === "block" ? "bad" : "ok"}">${n.kind === "block" ? "Blocked" : "Always allowed"}</span>${n.auto ? ' <span class="tag gray">Automatic</span>' : ""}</td>
        <td>${esc(n.note)}</td><td class="muted">${when(n.created_at)}</td>
        <td><button class="link" data-spamdel="${n.id}">Remove</button></td></tr>`).join("") + "</tbody>"
    : `<tbody><tr><td class="muted">No numbers yet. Block one here, or from a call on the Calls page.</td></tr></tbody>`;
}
async function loadSpam() { drawSpam(await api("/api/spam")); $("spamMsg").textContent = ""; }
async function saveSpam() {
  const mode = document.querySelector('#spamMode input:checked')?.value || "screen";
  try {
    drawSpam(await api("/api/spam/settings", {method: "PUT", json: {mode, auto_block: $("spamAuto").checked, end_sales: $("spamSales").checked}}));
    toast("Spam settings saved");
  } catch (ex) { $("spamMsg").textContent = ex.message; }
}
document.querySelectorAll("#spamMode input").forEach(i => i.onchange = saveSpam);
$("spamSales").onchange = saveSpam; $("spamAuto").onchange = saveSpam;
$("spamAddForm").onsubmit = async e => {
  e.preventDefault();
  const f = e.target;
  try {
    await api("/api/spam/numbers", {method: "POST", json: {number: f.number.value.trim(), kind: f.kind.value, note: f.note.value.trim()}});
    f.reset(); await loadSpam(); toast("Number added");
  } catch (ex) { $("spamMsg").textContent = ex.message; }
};
$("spamTable").addEventListener("click", async e => {
  const id = e.target.dataset.spamdel; if (!id) return;
  try { await api(`/api/spam/numbers/${id}`, {method: "DELETE"}); await loadSpam(); toast("Removed"); }
  catch (ex) { toast(ex.message); }
});

// ---------------- Tone and any language (admins) ----------------
async function loadTone() {
  const s = await api("/api/settings");
  document.querySelectorAll('#toneCard input[name="tone"]').forEach(x => { x.checked = x.value === s.ai_tone; });
  $("langAny").checked = s.any_language;
  $("langAny").disabled = !s.any_language_ready && !s.any_language;
  $("langAnyMsg").textContent = !s.any_language_ready ? "This needs the AI, which isn't set up on this server."
    : s.any_language ? "On: customers who write in another language are answered in it." : "";
}
document.querySelectorAll('#toneCard input[name="tone"]').forEach(x => x.onchange = async () => {
  try { await api("/api/settings", {method: "PATCH", json: {ai_tone: x.value}}); $("toneMsg").textContent = ""; toast(`Tone: ${x.closest("label").querySelector("b").textContent}`); }
  catch (ex) { $("toneMsg").textContent = ex.message; }
});
$("langAny").onchange = async e => {
  const on = e.target.checked;
  try {
    await api("/api/settings", {method: "PATCH", json: {any_language: on}});
    $("langAnyMsg").textContent = on ? "On: customers who write in another language are answered in it." : "Off: English" + ($("langSpanish").checked ? " and Spanish only." : " only.");
    toast(on ? "Any language is on" : "Any language is off");
  } catch (ex) { e.target.checked = !on; $("langAnyMsg").textContent = ex.message; }
};

// ---------------- Languages (admins) ----------------
async function loadLanguages() {
  loadTone().catch(() => {});
  const r = await api("/api/settings/languages");
  const box = $("langSpanish");
  box.checked = r.spanish;
  box.disabled = !r.translation.available && !r.spanish;
  $("langMsg").textContent = r.translation.available
    ? (r.spanish ? "On: Spanish-speaking customers are answered in Spanish." : "")
    : "Translation isn't installed on this server, so Spanish can't be turned on.";
  $("langPreview").classList.add("hidden");
}
$("langSpanish").onchange = async e => {
  const on = e.target.checked;
  try {
    const r = await api("/api/settings/languages", {method: "PUT", json: {spanish: on}});
    $("langMsg").textContent = on ? "On: Spanish-speaking customers are answered in Spanish." : "Off: everyone is answered in English.";
    const p = $("langPreview");
    if (on && r.preview) {
      p.innerHTML = `<p class="small"><b>Website chat greeting:</b> ${esc(r.preview.greeting)}</p><p class="small"><b>Phone greeting:</b> ${esc(r.preview.phone)}</p>`;
      p.classList.remove("hidden");
    } else p.classList.add("hidden");
    toast(on ? "Spanish is on" : "Spanish is off");
  } catch (ex) { e.target.checked = !on; $("langMsg").textContent = ex.message; }
};

// ---------------- Booking settings (admins) ----------------
const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

async function loadBookingSettings() {
  const b = await api("/api/booking/settings");
  const f = $("bookingForm");
  f.enabled.checked = b.enabled; f.timezone.value = b.timezone;
  f.min_notice_hours.value = b.min_notice_hours; f.days_ahead.value = b.days_ahead;
  f.reminders.checked = b.reminders !== false;
  $("hoursRows").innerHTML = DAYS.map((d, i) => {
    const h = b.hours.find(x => x.day === i);
    return `<tr><td>${d}</td><td><input type="checkbox" data-hopen="${i}" ${h ? "checked" : ""} aria-label="Open on ${d}"></td>
      <td><input type="time" data-hstart="${i}" value="${h ? h.start : "09:00"}" aria-label="${d} opens"></td>
      <td><input type="time" data-hend="${i}" value="${h ? h.end : "17:00"}" aria-label="${d} closes"></td></tr>`;
  }).join("");
  $("serviceTable").querySelector("tbody").innerHTML = b.services.length ? b.services.map(sv =>
    `<tr><td>${esc(sv.name)}</td><td>${sv.duration_minutes} min</td><td>${esc(sv.price || "")}</td>
      <td><button class="danger" data-delservice="${sv.id}" data-name="${esc(sv.name)}">Remove</button></td></tr>`).join("")
    : `<tr><td colspan="4" class="muted">No services yet. Add one below, e.g. "Cleaning, 60 minutes".</td></tr>`;
  try { $("calendarUrl").textContent = (await api("/api/booking/calendar")).url; } catch (ex) { $("calendarUrl").textContent = ex.message; }
}

async function saveBooking(e) {
  e.preventDefault();
  const f = e.target, msg = $("bookingMsg");
  const hours = DAYS.map((_, i) => document.querySelector(`[data-hopen="${i}"]`).checked
    ? {day: i, start: document.querySelector(`[data-hstart="${i}"]`).value, end: document.querySelector(`[data-hend="${i}"]`).value} : null).filter(Boolean);
  msg.className = "small err";
  if (hours.some(h => !h.start || !h.end)) return (msg.textContent = "Fill in the opening and closing time for each open day.");
  try {
    await api("/api/booking/settings", {method: "PUT", json: {
      enabled: f.enabled.checked, timezone: f.timezone.value.trim(),
      min_notice_hours: Math.max(0, parseInt(f.min_notice_hours.value, 10) || 0),
      days_ahead: Math.max(1, parseInt(f.days_ahead.value, 10) || 30), hours, reminders: f.reminders.checked,
    }});
    msg.className = "small muted"; msg.textContent = "Saved."; setTimeout(() => (msg.textContent = ""), 2000);
  } catch (ex) { msg.textContent = ex.message; }
}

async function addService(e) {
  e.preventDefault();
  const f = e.target, err = $("serviceErr");
  err.textContent = "";
  if (!f.name.value.trim()) return (err.textContent = "Give the service a name.");
  try {
    await api("/api/booking/services", {method: "POST", json: {
      name: f.name.value.trim(), duration_minutes: parseInt(f.duration_minutes.value, 10) || 30, price: f.price.value.trim(),
    }});
    f.name.value = ""; f.price.value = ""; loadBookingSettings();
  } catch (ex) { err.textContent = ex.message; }
}

// ---------------- Appointments (everyone) ----------------
let apptScope = "upcoming", bookingInfo = null;

loaders.appointments = async () => {
  const [rows, b] = await Promise.all([api(`/api/appointments?scope=${apptScope}`), api("/api/booking/settings")]);
  bookingInfo = b;
  const active = b.services.filter(x => x.active);
  $("bookingState").innerHTML = b.enabled && active.length
    ? `Online booking is on. Times are shown in ${esc(b.timezone)}.`
    : `Online booking is off, so customers can't book in the chat yet.${isAgent() ? " Ask an admin to turn it on in Settings." : ` <a href="#settings" data-go="settings">Turn it on in Settings</a>.`}`;
  $("apptTable").querySelector("tbody").innerHTML = rows.length ? rows.map(a =>
    `<tr><td>${esc(a.when)}</td><td>${esc(a.service)}</td><td>${esc(a.customer_name)}<div class="small">${contactLink(a.customer_contact)}</div>${a.note ? `<div class="reply">${esc(a.note)}</div>` : ""}</td>
      <td class="small">${a.channel === "web" ? "Website chat" : "Your team"}</td>
      <td>${a.status === "booked" && apptScope === "upcoming" ? `<button class="ghost" data-cancelappt="${a.id}" data-name="${esc(a.customer_name)}">Cancel</button>` : ""}</td></tr>`).join("")
    : `<tr><td colspan="5" class="muted">${apptScope === "upcoming" ? "No upcoming appointments." : "Nothing here."}</td></tr>`;
  const f = $("staffBook");
  f.service_id.innerHTML = active.map(x => `<option value="${x.id}">${esc(x.name)} (${x.duration_minutes} min)</option>`).join("") || `<option value="">Add a service in Settings first</option>`;
  if (!f.day.value) f.day.value = b.today;
  f.day.min = b.today;
  loadStaffSlots();
};

async function loadStaffSlots() {
  const f = $("staffBook");
  if (!f.service_id.value || !f.day.value) { f.slot.innerHTML = ""; return; }
  if (f.outside_hours.checked) {
    const opts = [];
    for (let m = 6 * 60; m <= 22 * 60; m += 15) opts.push(`${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`);
    f.slot.innerHTML = opts.map(t => `<option value="local:${t}">${t}</option>`).join("");
    return;
  }
  try {
    const days = await api(`/api/booking/slots?service_id=${f.service_id.value}&start=${f.day.value}&days=1`);
    const slots = days[0]?.slots || [];
    f.slot.innerHTML = slots.length ? slots.map(t => `<option value="${esc(t.start)}">${esc(t.label)}</option>`).join("") : `<option value="">No free times this day</option>`;
  } catch (ex) { f.slot.innerHTML = `<option value="">${esc(ex.message)}</option>`; }
}

function localToUtcIso(day, hhmm, tz) {
  // Interpret "day hh:mm" in the business time zone and return the UTC instant.
  const guess = new Date(`${day}T${hhmm}:00Z`);
  const parts = new Intl.DateTimeFormat("en-US", {timeZone: tz, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit"})
    .formatToParts(guess).reduce((o, p) => (o[p.type] = p.value, o), {});
  const shown = Date.UTC(+parts.year, +parts.month - 1, +parts.day, +parts.hour, +parts.minute);
  return new Date(guess.getTime() - (shown - guess.getTime())).toISOString();
}

async function staffBook(e) {
  e.preventDefault();
  const f = e.target, msg = $("staffBookMsg");
  msg.className = "small err";
  if (!f.service_id.value) return (msg.textContent = "Add a service in Settings first.");
  if (!f.slot.value) return (msg.textContent = "Pick a free time.");
  if (!f.name.value.trim()) return (msg.textContent = "Enter the customer's name.");
  if (f.contact.value.trim().length < 3) return (msg.textContent = "Enter an email or phone number.");
  const start = f.slot.value.startsWith("local:") ? localToUtcIso(f.day.value, f.slot.value.slice(6), bookingInfo.timezone) : f.slot.value;
  try {
    const a = await api("/api/appointments", {method: "POST", json: {
      service_id: Number(f.service_id.value), start, name: f.name.value.trim(), contact: f.contact.value.trim(),
      note: f.note.value.trim(), outside_hours: f.outside_hours.checked,
    }});
    f.name.value = f.contact.value = f.note.value = "";
    msg.className = "small muted"; msg.textContent = `Booked: ${a.service}, ${a.when}.`;
    loaders.appointments();
  } catch (ex) { msg.textContent = ex.message; }
}

async function saveSettings(e) {
  e.preventDefault();
  const f = e.target;
  try {
    const s = await api("/api/settings", {method: "PATCH", json: {
      name: f.name.value.trim(), greeting: f.greeting.value, handoff_number: f.handoff_number.value.trim(),
      voice_style: f.voice_style.value, voice_realtime: f.voice_realtime.checked,
    }});
    const sess = session.get(); sess.org.name = s.name; session.set(sess); $("orgName").textContent = s.name;
    showBrand(s);
    $("settingsMsg").textContent = "Saved."; setTimeout(() => ($("settingsMsg").textContent = ""), 2000);
  } catch (ex) { $("settingsMsg").textContent = ex.message; }
}

// ---------------- Light / dark (remembered in this browser; dark is the default) ----------------
function showTheme() {
  const light = document.documentElement.dataset.theme === "light";
  $("themeBtn").querySelector(".t-lbl").textContent = light ? "Dark mode" : "Light mode";
  $("themeBtn").setAttribute("aria-label", light ? "Switch to dark mode" : "Switch to light mode");
  document.querySelector('meta[name="theme-color"]').content = light ? "#f6f6f8" : "#07070a";
}
$("themeBtn").addEventListener("click", () => {
  const light = document.documentElement.dataset.theme !== "light";
  if (light) document.documentElement.dataset.theme = "light"; else delete document.documentElement.dataset.theme;
  try { localStorage.setItem("askowl-theme", light ? "light" : "dark"); } catch (e) { /* private mode */ }
  showTheme();
});
showTheme();

// ---------------- "Check my website" (is the chat code on their site?) ----------------
$("installCheck").addEventListener("submit", async (e) => {
  e.preventDefault();
  const out = $("installCheckOut"), btn = e.target.querySelector("button");
  out.className = "check-out"; out.textContent = "Checking your website…"; btn.disabled = true;
  try {
    const r = await api("/api/settings/install-check", {method: "POST", json: {url: e.target.url.value.trim()}});
    out.classList.add(r.status === "found" ? "ok" : r.status === "error" ? "bad" : "warn");
    out.textContent = (r.status === "found" ? "✓ " : "") + r.message;
  } catch (ex) { out.classList.add("bad"); out.textContent = ex.message; }
  finally { btn.disabled = false; }
});

// ---------------- Chat look: logo, colour, live preview ----------------
function paintPreview(color, name, logoUrl, greeting) {
  $("cpHead").style.background = color; $("cpBtn").style.background = color;
  $("cpMe").style.background = color; $("cpSend").style.color = color;
  $("cpName").textContent = name || "Your business";
  if (greeting !== undefined) $("cpGreeting").textContent = greeting;
  const show = !!logoUrl;
  for (const id of ["cpLogo", "logoImg"]) { $(id).hidden = !show; if (show) $(id).src = logoUrl; }
  $("logoEmpty").hidden = show; $("logoRemove").hidden = !show;
  $("brandHex").textContent = color.toUpperCase();
}
let brandState = {};
function showBrand(s) {
  brandState = {color: s.widget_color, name: s.name, logo: s.widget_logo_url || "", greeting: s.greeting || s.default_greeting};
  $("brandColor").value = s.widget_color;
  paintPreview(brandState.color, brandState.name, brandState.logo, brandState.greeting);
}
$("brandColor").addEventListener("input", (e) => paintPreview(e.target.value, brandState.name, brandState.logo));
// Match my website: suggest colour and logo from the homepage, preview them, save on "Use these".
$("matchForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const url = e.target.url.value.trim(), out = $("matchOut"), btn = $("matchGo");
  if (!url) { out.hidden = false; out.innerHTML = `<span class="err">Enter your website address.</span>`; return; }
  btn.disabled = true; btn.textContent = "Reading your website…"; out.hidden = true;
  try {
    const r = await api("/api/settings/match-website", {method: "POST", json: {url}});
    out.hidden = false;
    if (!r.color && !r.logo_url) { out.innerHTML = `<span class="muted">We couldn't find a brand colour or logo on that page. Pick a colour and upload your logo below.</span>`; return; }
    const from = {theme: "your website's theme colour", brand: "your website's brand colour", page: "the colour your buttons and links use"}[r.color_from] || "";
    out.innerHTML = `<div class="match-found">
        ${r.color ? `<span class="swatch" style="background:${esc(r.color)}"></span><span><b>${esc(r.color.toUpperCase())}</b><span class="muted small"> from ${from}</span></span>` : ""}
        ${r.logo_url ? `<img class="match-logo" src="${esc(r.logo_url)}" alt="Logo found on your website" referrerpolicy="no-referrer"><span class="muted small">Logo found</span>` : ""}
      </div>
      <div class="row"><button type="button" class="primary" id="matchUse">Use these</button><span class="muted small">You can still change them below.</span></div>`;
    if (r.color) { $("brandColor").value = r.color; paintPreview(r.color, brandState.name, r.logo_url || brandState.logo); }
    $("matchUse").onclick = async () => {
      try {
        showBrand(await api("/api/settings/match-website/apply", {method: "POST", json: {color: r.color || null, logo_url: r.logo_url || null}}));
        out.innerHTML = `<span class="ok-t">✓ Saved. Your chat now matches your website.</span>`;
      } catch (ex) { out.innerHTML = `<span class="err">${esc(ex.message)}</span>`; }
    };
  } catch (ex) { out.hidden = false; out.innerHTML = `<span class="err">${esc(ex.message)}</span>`; }
  finally { btn.disabled = false; btn.textContent = "Match my website"; }
});
$("brandSave").addEventListener("click", async () => {
  try {
    showBrand(await api("/api/settings", {method: "PATCH", json: {widget_color: $("brandColor").value}}));
    $("brandMsg").textContent = "Saved. Your chat uses it now."; setTimeout(() => ($("brandMsg").textContent = ""), 2500);
  } catch (ex) { $("brandMsg").textContent = ex.message; }
});
$("logoFile").addEventListener("change", async (e) => {
  const file = e.target.files[0]; e.target.value = "";
  if (!file) return;
  if (file.size > 300 * 1024) { $("brandMsg").textContent = "Logos can be up to 300 KB."; return; }
  const form = new FormData(); form.append("file", file, file.name);
  $("brandMsg").textContent = "Uploading…";
  try {
    showBrand(await api("/api/settings/logo", {method: "POST", form}));
    $("brandMsg").textContent = "Logo saved. Your chat shows it now.";
  } catch (ex) { $("brandMsg").textContent = ex.message; }
});
$("logoRemove").addEventListener("click", async () => {
  try { showBrand(await api("/api/settings/logo", {method: "DELETE"})); $("brandMsg").textContent = "Logo removed."; }
  catch (ex) { $("brandMsg").textContent = ex.message; }
});

// ---------------- Inbox ----------------
// One list of customers who need a person. Each conversation shows the next step (join the chat, reply by email,
// call back), who is handling it, and the whole conversation. The open one refreshes every few seconds.
let ibView = "needs", ibRef = null, ibTimer = null, ibData = null, ibSig = "", ibMsgCount = 0;
const STEP = {
  join: ["step-join", "On the website: join"], email: ["step-email", "Reply by email"],
  call: ["step-call", "Call back"], none: ["step-none", "No way to reply"],
};

function waited(iso) {
  const m = Math.max(0, Math.round((Date.now() - new Date(iso)) / 60000));
  return m < 1 ? "just now" : m < 60 ? `${m} min` : m < 1440 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${Math.floor(m / 1440)} days`;
}

function fileBox(f, text) {  // a photo sent in the chat shows small; a PDF is a link (files open in a new tab)
  const link = f.image
    ? `<a class="chat-file" href="${esc(f.url)}" target="_blank" rel="noopener noreferrer"><img src="${esc(f.url)}" alt="${esc(f.name)}" loading="lazy"></a>`
    : `<a class="chat-doc" href="${esc(f.url)}" target="_blank" rel="noopener noreferrer">📄 ${esc(f.name)} <span class="muted small">${Math.max(1, Math.round(f.size / 1024))} KB</span></a>`;
  const label = (f.image ? "📷 " : "📄 ") + f.name;
  return link + (text && text !== label ? `<span class="cap">${esc(text)}</span>` : "");
}

function bubble(m) {
  if (m.sender === "system") return `<div class="sysmsg">${esc(m.text)}</div>`;
  const by = m.sender === "visitor" ? "Customer" : m.sender === "ai" ? "AskOwl (AI)" : esc(m.name || "Team");
  return `<div class="bubble ${m.sender}" dir="auto"><span class="by">${by}</span>${m.file ? fileBox(m.file, m.text) : esc(m.text)}</div>`;
}

const LATE_LABEL = {no_reply: "No reply yet", customer_waiting: "Customer waiting", nobody_free: "Nobody free"};
const secs = s => s == null ? "" : s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`;
const TEAM_STATE = {available: ["ok", "Available"], busy: ["warn", "Busy"], away: ["gray", "Away"], offline: ["off", "Offline"]};
let myStatus = "available";

function drawMyStatus(status, mine, capacity) {
  myStatus = status || myStatus;
  document.querySelectorAll("#myStatus [data-st]").forEach(b => b.classList.toggle("on", b.dataset.st === myStatus));
  $("myStatusHint").textContent = myStatus === "away" ? "New customers go to someone else."
    : capacity ? `You're handling ${mine} of ${capacity}.` : "New customers can come to you.";
}

async function loadTeam() {
  const t = await api("/api/inbox/team").catch(() => null); if (!t) return;
  const me = t.people.find(p => p.id === session.get().user.id);
  if (me) drawMyStatus(me.status, me.handling, t.capacity);
  if (isAgent()) return;
  $("capacity").value = String(t.capacity);
  const f = $("teamRules");
  if (document.activeElement?.closest("#teamRules") == null) {
    f.live_minutes.value = String(t.rules.live_minutes); f.later_minutes.value = String(t.rules.later_minutes); f.action.value = t.rules.action;
  }
  $("teamPeople").innerHTML = t.people.map(p => {
    const [cls, label] = TEAM_STATE[p.state] || ["gray", p.state];
    return `<div class="person ${p.state}"><span class="avatar">${esc(initials(p.name))}</span>
      <div><b>${esc(p.name)}${p.id === session.get().user.id ? " (you)" : ""}</b>
        <div class="small muted">${p.state === "offline" ? (p.last_seen_at ? "Last seen " + when(p.last_seen_at) : "Hasn't opened the dashboard yet")
          : `Handling ${p.handling} of ${p.capacity}`}</div>
        <div class="small muted">${p.replies_today} ${p.replies_today === 1 ? "reply" : "replies"} today${p.first_reply_seconds != null ? ` · answers in ${secs(p.first_reply_seconds)} on average` : ""}</div>
        ${p.ratings ? `<div class="small ${p.happy_percent >= 80 ? "happy" : p.happy_percent >= 50 ? "muted" : "unhappy"}">${p.happy_percent}% happy customers (${p.ratings} rating${p.ratings > 1 ? "s" : ""}, 30 days)</div>` : ""}
        ${p.late_now ? `<div class="late-note">${p.late_now} customer${p.late_now > 1 ? "s" : ""} waiting too long</div>` : ""}</div>
      <span class="state ${cls}">${label}</span></div>`;
  }).join("");
}

$("myStatus").addEventListener("click", async e => {
  const b = e.target.closest("[data-st]"); if (!b || b.dataset.st === myStatus) return;
  try {
    await api("/api/inbox/status", {method: "POST", json: {status: b.dataset.st}});
    toast(b.dataset.st === "away" ? "You're away. New customers go to someone else." : "You're available. New customers can come to you.");
    await loaders.inbox();
  } catch (ex) { toast(ex.message); }
});
$("teamRules").onchange = async () => {
  const f = $("teamRules");
  try {
    await api("/api/inbox/rules", {method: "PUT", json: {live_minutes: Number(f.live_minutes.value), later_minutes: Number(f.later_minutes.value), action: f.action.value}});
    toast("Saved"); loaders.inbox();
  } catch (ex) { toast(ex.message); }
};
$("capacity").onchange = async e => {
  try { await api("/api/inbox/capacity", {method: "PUT", json: {capacity: Number(e.target.value)}}); toast("Saved"); loadTeam(); }
  catch (ex) { toast(ex.message); }
};

let ibQuery = "", ibTagFilter = "";
loaders.inbox = async () => {
  loadTeam();
  loadTagOptions("ibTag", "/api/inbox/tags", ibTagFilter);
  if (ibQuery) return runSearch();
  const [items, counts] = await Promise.all([api(`/api/inbox?view=${ibView}&tag=${encodeURIComponent(ibTagFilter)}`), api("/api/inbox/counts")]);
  $("ibNeeds").textContent = counts.open || ""; $("ibMine").textContent = counts.mine || "";
  document.querySelectorAll("#ibTabs button").forEach(b => b.classList.toggle("on", b.dataset.v === ibView));
  const empty = ibTagFilter ? `Nothing here is tagged “${esc(ibTagFilter)}”.` : {needs: "Nobody needs a person right now. AskOwl is handling everything.", mine: "Nothing is assigned to you.",
    live: "Nobody is on your website right now.", done: "Nothing finished in the last 30 days yet."}[ibView];
  drawIbList(items, empty);
};

async function runSearch() {
  const items = await api(`/api/inbox/search?q=${encodeURIComponent(ibQuery)}`).catch(() => []);
  document.querySelectorAll("#ibTabs button").forEach(b => b.classList.remove("on"));
  drawIbList(ibTagFilter ? items.filter(i => i.tags.includes(ibTagFilter)) : items, `Nothing matches “${esc(ibQuery)}”.`);
}

async function loadTagOptions(id, url, current) {
  const tags = await api(url).catch(() => []);
  const sel = $(id), keep = current || sel.value;
  sel.innerHTML = `<option value="">All tags</option>` + tags.map(t => `<option value="${esc(t.tag)}">${esc(t.tag)} (${t.count})</option>`).join("");
  sel.value = tags.some(t => t.tag === keep) ? keep : "";
}

function drawIbList(items, empty) {
  $("ibList").innerHTML = items.length ? items.map(c => {
    const [cls, label] = c.status === "done" ? ["step-none", "Done"] : STEP[c.next];
    const who = c.handler ? (c.handler.id === session.get().user.id ? "You" : esc(c.handler.name)) : "Unassigned";
    return `<button class="ib-item ${c.ref === ibRef ? "on" : ""}" data-ref="${esc(c.ref)}">
      <div class="top"><b>${c.online ? `<span class="online-dot" title="On the website now"></span>` : ""}${esc(c.name)}${langTag(c)}</b>
        <span class="small muted">${c.status === "done" ? when(c.last_at) : waited(c.since)}</span></div>
      <div class="q">${esc(c.question || "Chatting with AskOwl")}${c.questions > 1 ? ` <span class="muted">+${c.questions - 1} more</span>` : ""}</div>
      <div class="foot">${c.late ? `<span class="step step-late">${LATE_LABEL[c.late.kind]} · ${c.late.minutes} min</span>` : ""}<span class="step ${cls}">${label}</span><span class="small muted">${esc(channelName(c.channel))} · ${who}</span></div>
      ${c.tags?.length ? `<div class="tag-row">${c.tags.map(t => `<span class="chip">${esc(t)}</span>`).join("")}</div>` : ""}
    </button>`;
  }).join("") : `<div class="empty muted">${empty}</div>`;
}

function ibOpen(ref) {
  ibRef = ref; ibSig = ""; ibMsgCount = 0;
  document.querySelectorAll(".ib-item").forEach(b => b.classList.toggle("on", b.dataset.ref === ref));
  $("ibEmpty").classList.add("hidden"); $("ibOpen").classList.remove("hidden");
  $("ibOpen").innerHTML = `<div class="muted small" style="padding:20px">Loading…</div>`;
  ibRefresh(true).then(() => { if (matchMedia("(max-width: 900px)").matches) $("ibPane").scrollIntoView({behavior: "smooth", block: "start"}); });
}

const ibTyping = () => { const a = document.activeElement; return a && a.closest("#ibOpen") && /^(TEXTAREA|INPUT|SELECT)$/.test(a.tagName) && (a.value || a.tagName === "SELECT"); };

async function ibRefresh(force = false) {
  clearTimeout(ibTimer);
  if (!ibRef || current !== "inbox") return;
  try {
    const d = await api(`/api/inbox/${encodeURIComponent(ibRef)}`);
    ibData = d;
    const sig = JSON.stringify([d.status, d.handler?.id, d.online, d.chat_status, d.next, d.tickets.length, d.late?.kind,
      d.tickets.map(t => t.events.length).join(",")]);
    if (force || (sig !== ibSig && !ibTyping())) { ibRender(d); ibSig = sig; }
    else if (d.chat && d.chat.messages.length !== ibMsgCount) ibTranscript(d);
    if ($("ibTyping")) $("ibTyping").textContent = d.chat?.visitor_typing ? `${d.named ? d.name.split(" ")[0] : "The customer"} is typing…` : "";
  } catch (ex) {
    if (ex.status === 404) { ibRef = null; $("ibOpen").classList.add("hidden"); $("ibEmpty").classList.remove("hidden"); return; }
  }
  ibTimer = setTimeout(ibRefresh, document.hidden ? 15000 : 2500);
}

function ibTranscript(d) {
  const t = $("ibTranscript"); if (!t || !d.chat) return;
  const atBottom = t.scrollHeight - t.scrollTop - t.clientHeight < 80;
  t.innerHTML = d.chat.messages.map(bubble).join("");
  if (atBottom || d.chat.messages.length > ibMsgCount) t.scrollTop = t.scrollHeight;
  ibMsgCount = d.chat.messages.length;
}

function ibHandlerSelect(d) {
  if (d.status === "done" || !d.tickets.length) return "";
  const cur = d.handler?.id ?? "";
  return `<label class="ib-handler"><span class="small muted">Handled by</span><select data-ibassign aria-label="Handled by">
    <option value="">Nobody yet</option>${teamMembers.map(m => `<option value="${m.id}" ${m.id === cur ? "selected" : ""}>${m.id === session.get().user.id ? "Me (" + esc(m.name) + ")" : esc(m.name)}</option>`).join("")}</select></label>`;
}

// The one thing to do next for this customer.
function ibNext(d) {
  const me = session.get().user.id;
  const first = d.named ? esc(d.name.split(" ")[0]) : d.channel === "voice" ? "the caller" : "this customer";
  const First = first.charAt(0).toUpperCase() + first.slice(1);
  if (d.status === "done") return `<div class="ib-next done-card"><b>Done.</b> <span class="muted">If they get in touch again, it comes back here.</span></div>`;
  const chat = d.chat, inChat = chat && chat.status === "human";
  if (inChat && chat.agent?.id === me) {
    const where = APP_CHANNELS.has(d.channel)
      ? (d.online ? `Your messages go to their ${channelName(d.channel)}.` : `It's been over 24 hours since their last message, so ${channelName(d.channel)} won't deliver replies until they write again.`)
      : (d.online ? "They're on the website now." : "They left the page. They'll see your messages if they come back.");
    return `<div class="ib-next live-card"><div class="ib-next-head"><b>You're in the chat</b><span class="small muted">${where} AskOwl stays quiet while you're here.</span></div>
      <form id="ibLive" class="ib-compose" novalidate><div class="composer"><textarea name="text" rows="2" maxlength="2000" placeholder="Write a message (Enter to send, Shift+Enter for a new line, / for saved replies)"></textarea>${composerTools(true)}</div><button class="primary">Send</button>${teachBox(lastQuestion(d))}</form>
      <div class="row"><button class="ghost" data-ib="release">Hand back to AskOwl</button><button class="ghost" data-ib="done">Finish and mark done</button></div></div>`;
  }
  if (inChat) return `<div class="ib-next"><b>${esc(chat.agent?.name || "Someone")} is talking with ${first} now.</b> <span class="muted">Only one person can be in a chat, so nobody answers twice.</span></div>`;
  if (d.next === "join") {
    const app = APP_CHANNELS.has(d.channel);
    return `<div class="ib-next join-card"><div class="ib-next-head"><b><span class="online-dot"></span>${app ? `${First} messaged you on ${channelName(d.channel)}` : `${First} is on your website right now`}</b><span class="small muted">${app ? "Join to reply from here; they get your messages in the app. You can reply for 24 hours after their last message." : "Join to talk live."} AskOwl goes quiet while you're in the chat.</span></div>
      <div class="row"><button class="primary" data-ib="join">Join the chat</button>${d.email ? `<button class="ghost" data-ib="showemail">Reply by email instead</button>` : ""}</div>
      ${d.email ? ibEmailForm(d, true) : ""}</div>`;
  }
  if (d.next === "email") return `<div class="ib-next">${ibEmailForm(d)}</div>`;
  if (d.next === "call") {
    return `<div class="ib-next ib-call"><div class="ib-next-head"><b>Call ${first} back</b><span class="small muted">${d.channel === "voice" ? "They called and asked for a person." : "They left a phone number."}</span></div>
      <div class="row"><a class="call-btn" href="tel:${esc(d.phone)}">Call ${esc(d.phone_display || d.phone)}</a></div>
      <form id="ibCalled" class="ib-called" novalidate><input name="outcome" maxlength="500" placeholder="After the call: what happened? (optional) e.g. Booked for Tuesday"><button class="primary">Mark called back</button></form></div>`;
  }
  return `<div class="ib-next"><b>There's no way to reach ${first}.</b> <span class="muted">They didn't leave an email or phone number. If they come back to the chat, it shows up here.</span>
    <div class="row"><button class="ghost" data-ib="done">Mark done</button></div></div>`;
}

function ibEmailForm(d, hidden = false) {
  if (!d.email_on) return `<div class="${hidden ? "hidden ib-email" : ""}"><b>Email ${esc(d.email)}</b><p class="small muted">Email isn't set up on this server yet, so you can't reply from here. Write to them at ${contactLink(d.email)}.</p></div>`;
  return `<form id="ibEmail" class="ib-email ${hidden ? "hidden" : ""}" novalidate>
    <div class="ib-next-head"><b>Reply by email to ${esc(d.email)}</b><span class="small muted">Sent from your business name. If they write back, it comes to your own inbox.</span></div>
    <div class="composer"><textarea name="body" rows="5" maxlength="5000" placeholder="Write your answer… (/ for saved replies)"></textarea>${composerTools()}</div>
    ${teachBox(lastQuestion(d))}<div class="row"><button class="primary" value="close">Send and mark done</button><button class="ghost" value="send">Send</button></div></form>`;
}

function ibRender(d) {
  const me = session.get().user.id;
  const head = `<div class="ib-head">
      <div><h2>${d.online ? `<span class="online-dot" title="On the website now"></span>` : ""}${esc(d.name)}${langTag(d)}</h2>
        <div class="small muted">${[channelName(d.channel), d.email, d.phone_display, d.after_hours ? "Came in after hours" : ""].filter(Boolean).map(esc).join(" · ")}</div>
        ${visitorLine(d)}
        ${d.chat?.rating ? `<div class="rated ${d.chat.rating.value > 0 ? "good" : "bad"}">${d.chat.rating.value > 0 ? "👍 Rated the chat good" : "👎 Rated the chat bad"}${d.chat.rating.comment ? `: “${esc(d.chat.rating.comment)}”` : ""}</div>` : ""}</div>
      <div class="ib-head-actions">${ibHandlerSelect(d)}${d.status === "done" ? `<button class="ghost" data-ib="reopen">Reopen</button>` : d.tickets.length ? `<button class="ghost" data-ib="done">Mark done</button>` : ""}</div>
    </div>`;
  const answers = d.tickets.flatMap(t => t.intake || []);
  const convo = d.chat
    ? `<div class="transcript" id="ibTranscript" aria-live="polite"></div><div class="typing-line" id="ibTyping"></div>`
    : d.tickets.map(t => `<div class="ib-q"><div class="bubble visitor"><span class="by">${d.channel === "voice" ? "Caller" : "Customer"}</span>${esc(t.question)}</div>
        ${t.question_en ? `<p class="small muted">In English: ${esc(t.question_en)}</p>` : ""}<div class="bubble ai"><span class="by">AskOwl (AI)</span>${esc(t.answer)}</div></div>`).join("")
      + (d.call_id ? `<p class="small"><button class="link" data-opencall="${esc(d.call_id)}">Open the call transcript</button></p>` : "");
  const events = d.tickets.flatMap(t => t.events).sort((a, b) => new Date(a.at) - new Date(b.at));
  const history = events.length ? `<ul class="events">${events.map(e =>
    `<li><span class="small muted">${when(e.at)}</span> · ${(EVENT_TEXT[e.kind] || (() => esc(e.kind)))(e)}${e.body && e.kind !== "assigned" ? `<div class="reply">${esc(e.body)}</div>` : ""}</li>`).join("")}</ul>` : "";
  const lateBox = d.late ? `<div class="ib-late"><b>${LATE_LABEL[d.late.kind]} for ${d.late.minutes} minutes.</b> ${d.late.kind === "nobody_free"
      ? "Nobody on the team was free. Take it yourself or set someone to Available."
      : d.late.kind === "customer_waiting" ? `The customer's last message has no answer from ${esc(d.handler?.name || "the team")}.`
      : `${esc(d.handler?.name || "The person handling it")} hasn't joined, written or called yet.`}</div>` : "";
  const tagBox = d.tickets.length ? `<div class="tag-edit" id="ibTags">${d.tags.map(t => `<span class="chip">${esc(t)}<button type="button" data-untag="${esc(t)}" aria-label="Remove tag ${esc(t)}">×</button></span>`).join("")}
      <input id="ibTagInput" maxlength="24" placeholder="${d.tags.length ? "Add a tag" : "Add a tag, e.g. billing"}" aria-label="Add a tag">
      ${d.contact_key ? `<button type="button" class="link" data-profile="${esc(d.contact_key)}">See customer profile</button>` : ""}</div>`
    : d.contact_key ? `<div class="tag-edit"><button type="button" class="link" data-profile="${esc(d.contact_key)}">See customer profile</button></div>` : "";
  $("ibOpen").innerHTML = head + tagBox + lateBox + ibNext(d) + `
    <section class="ib-section"><h3>Conversation</h3>${convo}</section>
    ${answers.length ? `<section class="ib-section"><h3>Their answers</h3><dl class="answers">${answers.map(x => `<dt>${esc(x.q)}</dt><dd>${esc(x.a)}</dd>`).join("")}</dl></section>` : ""}
    ${d.tickets.length ? `<section class="ib-section"><h3>Notes and history <span class="small muted">(only your team sees these)</span></h3>${history}
      <form id="ibNote" class="ib-note" novalidate><input name="body" maxlength="2000" placeholder="Add a note for your team"><button class="ghost">Add note</button></form></section>` : ""}`;
  ibMsgCount = 0;
  if (d.chat) ibTranscript(d);
  ibWire(d, me);
}

function visitorLine(d) {
  const c = d.chat; if (!c) return "";
  const page = (c.current_page || "").replace(/^https?:\/\/[^/]+/, "") || "/";
  const bits = [c.current_page ? `${d.online ? "On" : "Last on"} <b>${esc(page.slice(0, 60))}</b>` : "", esc(c.device || ""),
    c.timezone ? esc(c.timezone.replace(/_/g, " ")) : "",
    c.previous_chats ? `Returning visitor (${c.previous_chats} earlier chat${c.previous_chats > 1 ? "s" : ""})` : "First visit"].filter(Boolean);
  return `<div class="visitor small muted">${bits.join(" · ")}</div>`;
}

function ibWire(d) {
  const tagInput = $("ibTagInput");
  const saveTags = tags => api(`/api/inbox/${encodeURIComponent(d.ref)}/tags`, {method: "PUT", json: {tags}})
    .then(() => { ibSig = ""; ibRefresh(true); loaders.inbox(); }).catch(ex => toast(ex.message));
  if (tagInput) tagInput.addEventListener("keydown", e => {
    if (e.key !== "Enter" && e.key !== ",") return;
    e.preventDefault();
    const t = tagInput.value.trim(); if (t) saveTags([...d.tags, t]);
  });
  $("ibOpen").querySelectorAll("[data-untag]").forEach(b => b.onclick = () => saveTags(d.tags.filter(t => t !== b.dataset.untag)));
  $("ibOpen").querySelectorAll("[data-profile]").forEach(b => b.onclick = () => openContact(b.dataset.profile));
  document.querySelectorAll("#ibOpen .composer").forEach(c => wireComposer(c, d));
  const after = async (p, msg) => {
    try { await p; if (msg) toast(msg); ibSig = ""; await Promise.all([ibRefresh(true), loaders.inbox()]); refreshBadge(); }
    catch (ex) { toast(ex.message); }
  };
  const live = $("ibLive");
  if (live) {
    live.onsubmit = async e => {
      e.preventDefault();
      const box = live.text, text = box.value.trim(); if (!text) return;
      box.disabled = true;
      try { await api(`/api/chats/${d.chat_id}/reply`, {method: "POST", json: {text}}); box.value = ""; await teachAfter(live, lastQuestion(d), text); await ibRefresh(); }
      catch (ex) { toast(ex.message); }
      box.disabled = false; box.focus();
    };
    live.text.addEventListener("keydown", e => {
      if (e.key === "Enter" && !e.shiftKey && !live.querySelector(".sr-pick:not(.hidden)")) { e.preventDefault(); live.requestSubmit(); }
    });
    let lastPing = 0;
    live.text.addEventListener("input", () => {
      if (Date.now() - lastPing < 3000) return;
      lastPing = Date.now();
      api(`/api/chats/${d.chat_id}/typing`, {method: "POST"}).catch(() => {});
    });
    const pick = live.querySelector("[data-filepick]");
    live.querySelector('[data-tool="file"]').onclick = () => pick.click();
    pick.onchange = async () => {
      const file = pick.files[0]; pick.value = "";
      if (!file) return;
      if (file.size > 5 * 1024 * 1024) return toast("Files can be up to 5 MB.");
      const form = new FormData(); form.append("file", file, file.name);
      const caption = live.text.value.trim(); if (caption) form.append("caption", caption);
      toast("Sending…");
      try { await api(`/api/chats/${d.chat_id}/files`, {method: "POST", form}); live.text.value = ""; toast("Sent"); await ibRefresh(); }
      catch (ex) { toast(ex.message); }
    };
    setTimeout(() => live.text.focus(), 50);
  }
  const em = $("ibEmail");
  if (em) em.onsubmit = e => {
    e.preventDefault();
    const body = em.body.value.trim(), close = e.submitter?.value === "close";
    if (!body) return toast("Write your reply first");
    em.querySelectorAll("button").forEach(b => b.disabled = true);
    after(api(`/api/inbox/${encodeURIComponent(d.ref)}/email`, {method: "POST", json: {body, close}}).then(() => teachAfter(em, lastQuestion(d), body)),
      close ? "Reply sent and marked done" : "Reply sent").finally(() => em.querySelectorAll("button").forEach(b => b.disabled = false));
  };
  const called = $("ibCalled");
  if (called) called.onsubmit = e => {
    e.preventDefault();
    after(api(`/api/inbox/${encodeURIComponent(d.ref)}/called`, {method: "POST", json: {outcome: called.outcome.value.trim()}}), "Marked as called back");
  };
  const note = $("ibNote");
  if (note) note.onsubmit = e => {
    e.preventDefault();
    const body = note.body.value.trim(); if (!body) return toast("Write a note first");
    after(api(`/api/inbox/${encodeURIComponent(d.ref)}/notes`, {method: "POST", json: {body}}), "Note added");
  };
  const sel = $("ibOpen").querySelector("[data-ibassign]");
  if (sel) sel.onchange = () => after(api(`/api/inbox/${encodeURIComponent(d.ref)}/assign`, {method: "POST",
    json: {user_id: sel.value ? Number(sel.value) : null}}), sel.value ? `Now handled by ${sel.selectedOptions[0].textContent}` : "Unassigned");
  $("ibOpen").querySelectorAll("[data-ib]").forEach(b => b.onclick = async () => {
    const act = b.dataset.ib, ref = encodeURIComponent(d.ref);
    if (act === "showemail") { $("ibEmail")?.classList.remove("hidden"); b.remove(); return $("ibEmail")?.body.focus(); }
    if (act === "join") return after(api(`/api/chats/${d.chat_id}/join`, {method: "POST"}), "You joined the chat");
    if (act === "release") return after(api(`/api/chats/${d.chat_id}/release`, {method: "POST"}), "AskOwl is answering again");
    if (act === "reopen") return after(api(`/api/inbox/${ref}/reopen`, {method: "POST"}), "Reopened");
    if (act === "done") {
      const inChat = d.chat && d.chat.status === "human";
      let notify = false;
      if (!inChat && d.email && d.email_on) notify = confirm(`Also email ${d.email} that their question is taken care of?`);
      else if (inChat && !confirm("Finish? The chat ends for the customer and this is marked done.")) return;
      return after(api(`/api/inbox/${ref}/done`, {method: "POST", json: {notify_customer: notify}}), notify ? "Done, and the customer was emailed" : "Marked done");
    }
  });
}

// ---- Reply box tools: saved replies ("/" or the menu) and an AI-suggested draft ----
let savedReplies = null;
async function loadSaved(force = false) {
  if (!savedReplies || force) savedReplies = await api("/api/saved-replies").catch(() => []);
  return savedReplies;
}

function composerTools(files = false) {
  return `<div class="composer-tools">
    <button type="button" class="tool" data-tool="saved">Saved replies</button>
    ${files ? `<button type="button" class="tool" data-tool="file">📎 Photo or PDF</button><input type="file" class="hidden" data-filepick accept="image/jpeg,image/png,image/gif,image/webp,application/pdf">` : ""}
    <button type="button" class="tool" data-tool="suggest">✨ Suggest a reply</button>
    <span class="tool-note small muted"></span></div>
    <div class="sr-pick hidden" role="listbox" aria-label="Saved replies"></div>`;
}

function fillName(body, d) {
  const first = d.named ? d.name.split(" ")[0] : "";
  return first ? body.replaceAll("{name}", first) : body.replace(/,\s*\{name\}/g, "").replace(/\s*\{name\}/g, "");
}

function wireComposer(box, d) {
  const ta = box.querySelector("textarea"), pick = box.querySelector(".sr-pick"), note = box.querySelector(".tool-note");
  let items = [], at = 0;
  const close = () => { pick.classList.add("hidden"); pick.innerHTML = ""; };
  const insert = r => {
    const text = fillName(r.body, d);
    ta.value = ta.value.replace(/(^|\s)\/[\w-]*$/, "$1").trimEnd();
    ta.value = (ta.value ? ta.value + " " : "") + text;
    close(); ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length);
    ta.dispatchEvent(new Event("input"));
  };
  const show = async query => {
    const all = await loadSaved();
    items = all.filter(r => !query || r.shortcut.startsWith(query) || r.title.toLowerCase().includes(query));
    at = 0;
    pick.innerHTML = items.length ? items.map((r, i) => `<button type="button" role="option" class="sr-item ${i === at ? "on" : ""}" data-i="${i}">
        <b>/${esc(r.shortcut)}</b> <span>${esc(r.title || "")}</span><div class="small muted">${esc(fillName(r.body, d).slice(0, 110))}</div></button>`).join("")
      : `<div class="small muted sr-empty">No saved reply starts with “/${esc(query)}”.</div>`;
    pick.insertAdjacentHTML("beforeend", `<button type="button" class="link sr-manage">Manage saved replies</button>`);
    pick.classList.remove("hidden");
  };
  const move = step => {
    if (!items.length) return;
    at = (at + step + items.length) % items.length;
    pick.querySelectorAll(".sr-item").forEach((b, i) => b.classList.toggle("on", i === at));
  };
  ta.addEventListener("input", () => {
    const m = ta.value.match(/(?:^|\s)\/([\w-]*)$/);
    if (m) show(m[1].toLowerCase()); else if (!pick.classList.contains("hidden") && !pick.dataset.menu) close();
  });
  ta.addEventListener("keydown", e => {
    if (pick.classList.contains("hidden")) return;
    if (e.key === "ArrowDown") { e.preventDefault(); move(1); }
    else if (e.key === "ArrowUp") { e.preventDefault(); move(-1); }
    else if ((e.key === "Enter" || e.key === "Tab") && items[at]) { e.preventDefault(); e.stopImmediatePropagation(); insert(items[at]); }
    else if (e.key === "Escape") { e.preventDefault(); close(); }
  });
  pick.addEventListener("click", e => {
    const b = e.target.closest(".sr-item"); if (b) return insert(items[+b.dataset.i]);
    if (e.target.closest(".sr-manage")) { close(); openSavedDialog(); }
  });
  box.querySelector('[data-tool="saved"]').onclick = async () => {
    if (!pick.classList.contains("hidden")) return close();
    pick.dataset.menu = "1"; await show(""); delete pick.dataset.menu;
  };
  box.querySelector('[data-tool="suggest"]').onclick = async e => {
    const b = e.currentTarget; b.disabled = true; note.textContent = "Writing a draft…";
    try {
      const r = await api(`/api/inbox/${encodeURIComponent(d.ref)}/suggest`, {method: "POST"});
      if (r.text) { ta.value = r.text; ta.focus(); ta.dispatchEvent(new Event("input")); }
      note.textContent = r.note + (r.sources?.length ? ` Source: ${r.sources[0]}` : "");
    } catch (ex) { note.textContent = ex.message; }
    b.disabled = false;
  };
}

// ---- Managing saved replies (owners and admins edit; everyone can see them) ----
async function openSavedDialog() {
  const dlg = $("srDialog");
  await drawSaved(true);
  if (!dlg.open) dlg.showModal();
}
async function drawSaved(force) {
  const list = await loadSaved(force);
  $("srList").innerHTML = list.length ? list.map(r => `<li><div><b>/${esc(r.shortcut)}</b> <span class="muted">${esc(r.title)}</span><div class="small">${esc(r.body)}</div></div>
      ${isAgent() ? "" : `<div class="row"><button type="button" class="link" data-sredit="${r.id}">Edit</button><button type="button" class="link danger-link" data-srdel="${r.id}">Delete</button></div>`}</li>`).join("")
    : `<li class="muted small">No saved replies yet.</li>`;
}
$("srDialog").addEventListener("click", async e => {
  const dlg = $("srDialog"), f = $("srForm");
  if (e.target === dlg || e.target.closest("[data-srclose]")) return dlg.close();
  if (e.target.closest("[data-srreset]")) return f.reset();
  const ed = e.target.closest("[data-sredit]");
  if (ed) {
    const r = savedReplies.find(x => x.id === +ed.dataset.sredit);
    f.id.value = r.id; f.shortcut.value = r.shortcut; f.title.value = r.title; f.body.value = r.body; return f.body.focus();
  }
  const del = e.target.closest("[data-srdel]");
  if (del && confirm("Delete this saved reply?")) {
    try { await api(`/api/saved-replies/${del.dataset.srdel}`, {method: "DELETE"}); await drawSaved(true); toast("Deleted"); }
    catch (ex) { toast(ex.message); }
  }
});
$("srForm").onsubmit = async e => {
  e.preventDefault();
  const f = e.target, json = {shortcut: f.shortcut.value.trim(), title: f.title.value.trim(), body: f.body.value.trim()};
  if (!json.shortcut || !json.body) return toast("Add a shortcut and the reply");
  try {
    await api(f.id.value ? `/api/saved-replies/${f.id.value}` : "/api/saved-replies", {method: f.id.value ? "PUT" : "POST", json});
    f.reset(); await drawSaved(true); toast("Saved");
  } catch (ex) { toast(ex.message); }
};

// ---- Sound when a customer is given to you or is waiting (each person can turn it off) ----
const soundOn = () => { try { return localStorage.getItem("askowl_sound") !== "off"; } catch { return true; } };
function drawSound() {
  const on = soundOn();
  $("soundBtn").textContent = on ? "🔔 Sound on" : "🔕 Sound off";
  $("soundBtn").setAttribute("aria-pressed", String(on));
}
$("soundBtn").onclick = () => {
  try { localStorage.setItem("askowl_sound", soundOn() ? "off" : "on"); } catch {}
  drawSound(); if (soundOn()) chime();
};
drawSound();
let audioCtx = null;
function chime() {
  if (!soundOn()) return;
  try {
    audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
    const t = audioCtx.currentTime;
    [[880, 0], [1320, 0.14]].forEach(([f, at]) => {
      const o = audioCtx.createOscillator(), g = audioCtx.createGain();
      o.type = "sine"; o.frequency.value = f;
      g.gain.setValueAtTime(0.0001, t + at); g.gain.exponentialRampToValueAtTime(0.18, t + at + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, t + at + 0.35);
      o.connect(g).connect(audioCtx.destination); o.start(t + at); o.stop(t + at + 0.4);
    });
  } catch {}
}

$("ibList").addEventListener("click", e => { const b = e.target.closest("[data-ref]"); if (b) ibOpen(b.dataset.ref); });
$("ibTabs").addEventListener("click", e => {
  const b = e.target.closest("[data-v]"); if (!b) return;
  ibView = b.dataset.v; ibQuery = ""; $("ibSearch").value = ""; loaders.inbox();
});
let ibSearchTimer = null;
$("ibSearch").addEventListener("input", e => {
  clearTimeout(ibSearchTimer);
  ibSearchTimer = setTimeout(() => { ibQuery = e.target.value.trim().length >= 2 ? e.target.value.trim() : ""; loaders.inbox(); }, 300);
});
$("ibTag").onchange = e => { ibTagFilter = e.target.value; loaders.inbox(); };
// Make sure the team list is ready for "Handled by".
const _ibLoad = loaders.inbox;
loaders.inbox = async () => { if (!teamMembers.length) teamMembers = await api("/api/members").catch(() => []); return _ibLoad(); };

// ---------------- Contacts ----------------
// One profile per customer (by email or phone), with everything that happened, newest first.
let ctKey = null, ctQuery = "", ctTagFilter = "";
const CT_STATUS = {open: ["warn", "Needs a person"], done: ["gray", "Done"]};

loaders.contacts = async () => {
  const people = await api(`/api/contacts?q=${encodeURIComponent(ctQuery)}&tag=${encodeURIComponent(ctTagFilter)}`);
  const tags = {};
  people.forEach(p => p.tags.forEach(t => tags[t] = (tags[t] || 0) + 1));
  const sel = $("ctTag"), keep = ctTagFilter;
  if (!ctQuery && !ctTagFilter) sel.innerHTML = `<option value="">All tags</option>` + Object.entries(tags).sort().map(([t, n]) => `<option value="${esc(t)}">${esc(t)} (${n})</option>`).join("");
  sel.value = keep;
  $("ctList").innerHTML = people.length ? people.map(p => `
    <button class="ib-item ${p.key === ctKey ? "on" : ""}" data-ct="${esc(p.key)}">
      <div class="top"><b>${esc(p.name || p.email || p.phone)}</b><span class="small muted">${ago(p.last)}</span></div>
      <div class="q small muted">${esc([p.email, p.phone].filter(Boolean).join(" · "))}</div>
      <div class="foot">${p.open ? `<span class="step step-call">Needs a person</span>` : ""}
        <span class="small muted">${[p.chats && `${p.chats} chat${p.chats > 1 ? "s" : ""}`, p.calls && `${p.calls} call${p.calls > 1 ? "s" : ""}`,
          p.bookings && `${p.bookings} booking${p.bookings > 1 ? "s" : ""}`].filter(Boolean).join(" · ") || `${p.questions} question${p.questions > 1 ? "s" : ""}`}</span></div>
      ${p.tags.length ? `<div class="tag-row">${p.tags.map(t => `<span class="chip">${esc(t)}</span>`).join("")}</div>` : ""}
    </button>`).join("")
    : `<div class="empty muted">${ctQuery || ctTagFilter ? "Nobody matches." : "No customers yet. When someone leaves an email or phone number, or calls, they appear here."}</div>`;
  if (ctKey) showContact(ctKey, false);
};

async function showContact(key, scroll = true) {
  ctKey = key;
  document.querySelectorAll("#ctList [data-ct]").forEach(b => b.classList.toggle("on", b.dataset.ct === key));
  let p;
  try { p = await api(`/api/contacts/profile?key=${encodeURIComponent(key)}`); }
  catch (ex) { return toast(ex.message); }
  $("ctEmpty").classList.add("hidden"); $("ctOpen").classList.remove("hidden");
  const line = e => {
    if (e.kind === "conversation") return `<li><span class="tl-kind">${e.channel === "voice" ? "Call" : "Chat"}</span>
      <div><b>${esc(e.title)}</b><div class="small muted">${when(e.at)} · ${CT_STATUS[e.status]?.[1] || ""}${e.handler ? " · " + esc(e.handler) : ""}${e.rating ? (e.rating.value > 0 ? " · 👍 rated good" : " · 👎 rated bad") : ""}</div></div>
      <button class="link" data-ctopen="${esc(e.ref)}">Open</button></li>`;
    if (e.kind === "booking") return `<li><span class="tl-kind">Booking</span><div><b>${esc(e.title)}</b><div class="small muted">For ${when(e.start)} · ${e.status === "cancelled" ? "Cancelled" : "Booked"} ${when(e.at)}</div></div>
      <button class="link" data-go="appointments">Open</button></li>`;
    return `<li><span class="tl-kind">Call</span><div><b>${esc(e.title)}</b><div class="small muted">${when(e.at)} · ${Math.round(e.seconds / 60)} min</div></div>
      <button class="link" data-ctcall="${e.id}">Open</button></li>`;
  };
  $("ctOpen").innerHTML = `
    <div class="ib-head"><div><h2>${esc(p.name || p.email || p.phone)}</h2>
      <div class="small muted">${[p.email && contactLink(p.email), p.phone && contactLink(p.phone)].filter(Boolean).join(" · ")}</div>
      <div class="small muted">First seen ${ago(p.first)} · last seen ${ago(p.last)}</div></div></div>
    <form id="ctForm" class="ct-form" novalidate>
      <div class="sr-row"><label>Name<input name="name" maxlength="100" value="${esc(p.name || "")}"></label>
        <label>Tags<input name="tags" maxlength="200" value="${esc(p.tags.join(", "))}" placeholder="vip, new customer"></label></div>
      <label>Notes for your team<textarea name="notes" rows="3" maxlength="5000" placeholder="e.g. Prefers morning appointments">${esc(p.notes)}</textarea></label>
      <div class="row"><button class="primary">Save</button></div>
    </form>
    <section class="ib-section"><h3>History</h3>${p.timeline.length ? `<ul class="timeline">${p.timeline.map(line).join("")}</ul>` : `<p class="muted small">Nothing yet.</p>`}</section>`;
  $("ctForm").onsubmit = async e => {
    e.preventDefault();
    const f = e.target;
    try {
      await api(`/api/contacts/profile?key=${encodeURIComponent(key)}`, {method: "PUT",
        json: {name: f.name.value.trim(), notes: f.notes.value, tags: f.tags.value.split(",").map(t => t.trim()).filter(Boolean)}});
      toast("Saved"); loaders.contacts();
    } catch (ex) { toast(ex.message); }
  };
  if (scroll && matchMedia("(max-width: 900px)").matches) $("ctPane").scrollIntoView({behavior: "smooth"});
}

function openContact(key) { go("contacts"); setTimeout(() => showContact(key), 250); }

$("ctList").addEventListener("click", e => { const b = e.target.closest("[data-ct]"); if (b) showContact(b.dataset.ct); });
$("ctOpen").addEventListener("click", async e => {
  const o = e.target.closest("[data-ctopen]");
  if (o) { go("inbox"); return setTimeout(() => ibOpen(o.dataset.ctopen), 250); }
  const c = e.target.closest("[data-ctcall]");
  if (c) { go("calls"); setTimeout(() => showCall(+c.dataset.ctcall), 300); }
});
let ctTimer = null;
$("ctSearch").addEventListener("input", e => { clearTimeout(ctTimer); ctTimer = setTimeout(() => { ctQuery = e.target.value.trim(); loaders.contacts(); }, 300); });
$("ctTag").onchange = e => { ctTagFilter = e.target.value; loaders.contacts(); };

// ---------------- Reports ----------------
let rpDays = 30;
const pctOr = v => v == null ? "–" : `${v}%`;
loaders.reports = async () => {
  const r = await api(`/api/reports?days=${rpDays}`);
  $("rpSummary").checked = r.daily_summary;
  document.querySelectorAll("#rpDays button").forEach(b => b.classList.toggle("on", +b.dataset.d === rpDays));
  const maxDay = Math.max(1, ...r.by_day.map(d => d.ai + d.team)), maxHour = Math.max(1, ...r.by_hour);
  const kpi = (label, value, sub) => `<div class="card kpi"><div class="label">${label}</div><div class="value">${value}</div><div class="sub">${sub || ""}</div></div>`;
  const hourName = h => h === 0 ? "12a" : h < 12 ? `${h}a` : h === 12 ? "12p" : `${h - 12}p`;
  $("rpBody").innerHTML = `
    <div class="kpis rp-kpis">
      ${kpi("Questions", r.questions, `${r.chats} chats · ${r.calls} calls`)}
      ${kpi("Answered by AskOwl", pctOr(r.ai_rate), `${r.answered_by_ai} answered, ${r.passed_to_team} to your team`)}
      ${kpi("Team's first reply", r.first_reply_seconds == null ? "–" : secs(r.first_reply_seconds), `${r.late} late`)}
      ${kpi("Happy customers", pctOr(r.happy_percent), `${r.ratings} rating${r.ratings === 1 ? "" : "s"}`)}
      ${kpi("Bookings", r.bookings, r.cancelled ? `${r.cancelled} cancelled` : "")}
      ${kpi("Call minutes", r.call_minutes, `${r.calls} calls`)}
    </div>
    <div class="rp-grid">
      <section class="card rp-card"><h2>Questions each day</h2>
        <div class="rp-bars" role="img" aria-label="Questions per day, answered by AskOwl and passed to the team">${r.by_day.map(d => `
          <div class="rp-bar" title="${d.date}: ${d.ai} answered by AskOwl, ${d.team} to your team">
            <span class="team" style="height:${100 * d.team / maxDay}%"></span><span class="ai" style="height:${100 * d.ai / maxDay}%"></span></div>`).join("")}</div>
        <div class="legend small muted"><span class="dot ai"></span>Answered by AskOwl <span class="dot team"></span>Passed to your team <span class="spacer"></span>${esc(r.from)} to ${esc(r.to)}</div></section>
      <section class="card rp-card"><h2>Busiest hours</h2>
        <div class="rp-bars hours" role="img" aria-label="Questions by hour of day">${r.by_hour.map((n, h) => `
          <div class="rp-bar" title="${hourName(h)}: ${n}"><span class="ai" style="height:${100 * n / maxHour}%"></span><i>${h % 3 === 0 ? hourName(h) : ""}</i></div>`).join("")}</div></section>
    </div>
    <div class="rp-grid">
      <section class="card rp-card"><h2>Your team</h2>${r.people.length ? `<div class="table-wrap"><table class="rp-table"><thead><tr><th>Person</th><th>Customers</th><th>Replies</th><th>First reply</th><th>Late</th><th>Happy</th></tr></thead><tbody>
        ${r.people.map(p => `<tr><td>${esc(p.name)}</td><td>${p.handled}</td><td>${p.replies}</td><td>${p.first_reply_seconds == null ? "–" : secs(p.first_reply_seconds)}</td>
          <td class="${p.late ? "unhappy" : ""}">${p.late}</td><td>${p.ratings ? `${p.happy_percent}% (${p.ratings})` : "–"}</td></tr>`).join("")}</tbody></table></div>`
        : `<p class="muted small">Nobody on the team handled a customer in this period.</p>`}</section>
      <section class="card rp-card"><h2>Asked your team most</h2>${r.top_team_questions.length ? `<ol class="top-q">${r.top_team_questions.map(a => `<li>${esc(a.question)} <span class="muted">(${a.count})</span></li>`).join("")}</ol>
        <p class="small muted">Add the answers to your <a data-go="knowledge">Knowledge base</a> and AskOwl will answer these itself.</p>` : `<p class="muted small">Nothing was passed to your team.</p>`}</section>
    </div>`;
};
$("rpDays").addEventListener("click", e => { const b = e.target.closest("[data-d]"); if (b) { rpDays = +b.dataset.d; loaders.reports(); } });
$("rpSummary").onchange = async e => {
  try { await api("/api/reports/summary", {method: "PUT", json: {on: e.target.checked}}); toast(e.target.checked ? "You'll get a summary each morning" : "Morning summary turned off"); }
  catch (ex) { toast(ex.message); e.target.checked = !e.target.checked; }
};

// ---------------- Questions before a handoff (Settings) ----------------
const INTAKE_KINDS = {text: "Short answer", long: "Longer answer", choice: "Pick one option", phone: "Phone number", email: "Email"};
const INTAKE_WHERE = {both: "Chat and phone", web: "Chat only", phone: "Phone only"};
let intakeMax = 6;

function intakeRow(q = {}) {
  const sel = (name, opts, val) => `<select name="${name}">${Object.entries(opts).map(([k, v]) =>
    `<option value="${k}" ${k === val ? "selected" : ""}>${v}</option>`).join("")}</select>`;
  const d = document.createElement("div");
  d.className = "intake-row"; d.dataset.id = q.id || "";
  d.innerHTML = `<div class="line"><input name="label" maxlength="200" placeholder="e.g. What's the address for the visit?" value="${esc(q.label || "")}">
      <div class="moves"><button type="button" class="ghost" data-move="-1" aria-label="Move up">↑</button><button type="button" class="ghost" data-move="1" aria-label="Move down">↓</button>
      <button type="button" class="danger" data-remove aria-label="Remove question">Remove</button></div></div>
    <div class="line">${sel("kind", INTAKE_KINDS, q.kind || "text")}${sel("channel", INTAKE_WHERE, q.channel || "both")}
      <label class="check"><input type="checkbox" name="required" ${q.required ? "checked" : ""}> Required</label></div>
    <div class="line options-line ${q.kind === "choice" ? "" : "hidden"}"><input name="options" maxlength="600" placeholder="Options, separated by commas: Today, This week, No rush" value="${esc((q.options || []).join(", "))}"></div>`;
  d.querySelector('[name="kind"]').onchange = e => d.querySelector(".options-line").classList.toggle("hidden", e.target.value !== "choice");
  return d;
}

async function loadIntake() {
  const r = await api("/api/settings/intake");
  intakeMax = r.max;
  const box = $("intakeRows"); box.innerHTML = "";
  r.questions.forEach(q => box.appendChild(intakeRow(q)));
  intakeEmpty();
}
function intakeEmpty() {
  const n = $("intakeRows").children.length;
  $("intakeAdd").disabled = n >= intakeMax;
  $("intakeMsg").textContent = n ? "" : "No questions yet: AskOwl only asks for a name and an email or phone.";
}
$("intakeAdd").onclick = () => { $("intakeRows").appendChild(intakeRow()); intakeEmpty(); $("intakeRows").lastChild.querySelector("input").focus(); };
$("intakeRows").addEventListener("click", e => {
  const row = e.target.closest(".intake-row"); if (!row) return;
  if (e.target.dataset.remove !== undefined) { row.remove(); intakeEmpty(); }
  const mv = +e.target.dataset.move;
  if (mv === -1 && row.previousElementSibling) row.parentNode.insertBefore(row, row.previousElementSibling);
  if (mv === 1 && row.nextElementSibling) row.parentNode.insertBefore(row.nextElementSibling, row);
});
$("intakeSave").onclick = async () => {
  const questions = [...$("intakeRows").children].map(r => ({
    id: r.dataset.id, label: r.querySelector('[name="label"]').value.trim(), kind: r.querySelector('[name="kind"]').value,
    channel: r.querySelector('[name="channel"]').value, required: r.querySelector('[name="required"]').checked,
    options: r.querySelector('[name="options"]').value.split(",").map(s => s.trim()).filter(Boolean),
  }));
  try {
    await api("/api/settings/intake", {method: "PUT", json: {questions}});
    await loadIntake(); toast("Questions saved");
  } catch (ex) { $("intakeMsg").textContent = ex.message; }
};

// ---------------- Calls ----------------
let openCall = null;
const CALL_TAG = {answered: "ok", handed_off: "warn", transferred: "warn", no_question: "gray", blocked: "bad", spam: "bad"};
let callFilter = "real";
document.querySelectorAll("#callFilter button").forEach(b => b.onclick = () => {
  callFilter = b.dataset.f;
  document.querySelectorAll("#callFilter button").forEach(x => x.classList.toggle("on", x === b));
  loaders.calls();
});
const callTag = c => c.outcome_label ? `<span class="tag ${CALL_TAG[c.outcome] || "gray"}">${esc(c.outcome_label)}</span>` : "";

loaders.calls = async () => {
  const all = await api("/api/calls?days=30");
  const spamN = all.filter(c => c.outcome === "spam").length;
  $("spamCount").textContent = spamN ? `(${spamN})` : "";
  const list = all.filter(c => !callFilter || (callFilter === "spam") === (c.outcome === "spam"));
  const none = callFilter === "spam" ? "No spam calls in the last 30 days." : "No calls in the last 30 days. Connect a phone number in Website &amp; phone.";
  $("callList").innerHTML = list.length ? list.map(c => `
    <button class="chat-item ${c.id === openCall ? "on" : ""}" data-call="${c.id}">
      <div class="top"><b>${esc(c.caller || "Unknown number")}${langTag(c)}</b>${c.test ? `<span class="tag gray">Test</span>` : ""}${callTag(c)}</div>
      <div class="q">${esc(c.summary || (c.status === "in_progress" ? "Call in progress…" : c.status === "screening" ? "At the press-1 check…" : ""))}</div>
      <div class="muted small">${when(c.started_at)}${c.length ? " · " + esc(c.length) : ""}</div>
    </button>`).join("") : `<div class="empty muted">${none}</div>`;
  if (openCall) showCall(openCall, false);
};

async function showCall(id, scroll = true) {
  const c = await api(`/api/calls/${id}`);
  openCall = c.id;
  document.querySelectorAll("#callList .chat-item").forEach(b => b.classList.toggle("on", +b.dataset.call === openCall));
  $("callEmpty").classList.add("hidden"); $("callOpen").classList.remove("hidden");
  $("callWho").textContent = c.caller || "Unknown number";
  $("callTag").innerHTML = callTag(c) || `<span class="tag gray">In progress</span>`;
  $("callMeta").textContent = [when(c.started_at), c.length, `${c.questions} question${c.questions === 1 ? "" : "s"}`].filter(Boolean).join(" · ");
  $("callSummary").innerHTML = `<b>Summary</b>${esc(c.summary || "Nothing yet.")}`;
  const isSpam = c.outcome === "spam", hasNumber = !!(c.caller && /\d{3}/.test(c.caller));
  $("callSpamWhy").textContent = c.spam_reason ? (isSpam ? "Why it was blocked: " : "Spam check: ") + c.spam_reason : "";
  $("callSpamWhy").classList.toggle("hidden", !c.spam_reason);
  $("callNotSpam").classList.toggle("hidden", !(isSpam && hasNumber));
  $("callBlock").classList.toggle("hidden", isSpam || !hasNumber);
  $("callTranscript").innerHTML = c.transcript.length ? c.transcript.map(t => t.speaker === "event"
    ? `<div class="sysmsg">${esc(t.text)}</div>`
    : `<div class="bubble ${t.speaker}"><span class="by">${t.speaker === "caller" ? "Caller" : "AskOwl"}</span>${esc(t.text)}${t.speaker === "caller" && t.ticket_id
        ? `<button class="link tlink" data-ticketlink="${t.ticket_id}">Ticket #${t.ticket_id}</button>` : ""}</div>`).join("")
    : `<div class="sysmsg">No transcript for this call.</div>`;
  if (scroll && innerWidth < 900) $("callPane").scrollIntoView({behavior: "smooth"});
}
$("callList").addEventListener("click", e => { const b = e.target.closest("[data-call]"); if (b) showCall(b.dataset.call); });
$("callBlock").onclick = async () => {
  if (!confirm("Block this number? Its calls will be rejected without being answered. You can undo this in Settings.")) return;
  try { await api(`/api/spam/calls/${openCall}/block`, {method: "POST"}); toast("Number blocked"); showCall(openCall, false); }
  catch (ex) { toast(ex.message); }
};
$("callNotSpam").onclick = async () => {
  try { await api(`/api/spam/calls/${openCall}/not-spam`, {method: "POST"}); toast("Marked not spam. This number will always get through."); loaders.calls(); }
  catch (ex) { toast(ex.message); }
};
$("callTranscript").addEventListener("click", e => {
  const id = e.target.dataset.ticketlink; if (!id) return;
  go("tickets"); setTimeout(() => showTicket(+id), 300);
});

// From a ticket: open the call or chat it came from.
document.addEventListener("click", async e => {
  const b = e.target.closest("[data-opencall],[data-openchat]"); if (!b) return;
  if (b.dataset.openchat) { go("inbox"); setTimeout(() => ibOpen(`chat:${b.dataset.openchat}`), 300); return; }
  const found = await api(`/api/calls?call_id=${encodeURIComponent(b.dataset.opencall)}`).catch(() => []);
  if (!found.length) return toast("That call's record isn't available.");
  go("calls"); setTimeout(() => showCall(found[0].id), 300);
});

// ---------------- Live dashboard ----------------
// Every few seconds the dashboard asks the server for a tiny summary (/api/pulse). When something changed,
// the badge updates, the screen you're on refreshes, and new handoffs and bookings pop up.
// If you're typing on that screen, it waits and shows "New updates" instead of losing your text.
let liveTimer = null, livePrev = null, liveFails = 0, pendingRefresh = false;
const LIVE_VIEWS = {tickets: ["ticket", "event"], overview: ["ticket", "event", "appointment"], appointments: ["appointment"],
  insights: ["ticket"], knowledge: ["kb"], inbox: ["ticket", "event", "chat"], calls: ["ticket"]};

function stopLive() { clearTimeout(liveTimer); liveTimer = null; livePrev = null; }
function startLive() { stopLive(); liveTick(); }

function scheduleLive() {
  clearTimeout(liveTimer);
  liveTimer = setTimeout(liveTick, document.hidden ? 30000 : 4000);
}

function typingInView() {
  if (current === "inbox") return false;  // the list refresh never touches the open conversation
  const a = document.activeElement;
  return a && a.closest(".view:not(.hidden)") && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName) && a.type !== "checkbox";
}

function refreshView() {
  pendingRefresh = false; $("updatesBar").classList.add("hidden");
  loaders[current]?.();
}

async function liveTick() {
  if (!session.get()) return;
  try {
    const p = await api("/api/pulse");
    liveFails = 0; $("liveDot").classList.remove("off");
    if (livePrev) {
      const changed = new Set();
      if (p.last_ticket !== livePrev.last_ticket || p.open_handoffs !== livePrev.open_handoffs) changed.add("ticket");
      if (p.last_event !== livePrev.last_event) changed.add("event");
      if (p.last_appointment !== livePrev.last_appointment || p.cancelled_appointments !== livePrev.cancelled_appointments) changed.add("appointment");
      if (p.kb_version !== livePrev.kb_version) changed.add("kb");
      if (p.last_chat_message !== livePrev.last_chat_message || p.waiting_chats !== livePrev.waiting_chats) changed.add("chat");
      if (p.latest_waiting_chat && p.latest_waiting_chat !== livePrev.latest_waiting_chat && p.waiting_chats > livePrev.waiting_chats) {
        alertUser("A customer wants to chat with a person", "Open the Inbox to join the chat.", "inbox");
      }
      if (p.mine_latest && p.mine_latest > (livePrev.mine_latest || 0)) {
        alertUser("A customer is yours", "AskOwl gave you a customer who needs a person. Open the Inbox.", "inbox");
        changed.add("ticket");
      }
      if (p.inbox_open !== livePrev.inbox_open || p.inbox_mine !== livePrev.inbox_mine || p.inbox_late !== livePrev.inbox_late) changed.add("ticket");
      if (!isAgent() && p.inbox_late > (livePrev.inbox_late || 0)) {
        alertUser("A customer is waiting too long", "Someone hasn't replied in time. Open the Inbox to see who.", "inbox");
      }
      const h = p.latest_handoff, b = p.latest_booking;
      if (h && h.id > (livePrev.latest_handoff?.id || 0) && h.id > livePrev.last_ticket && !h.assigned) {
        alertUser("A customer is waiting for a person", `Nobody was free, so they're waiting: “${h.question}”`, "inbox");
      }
      if (b && b.id > livePrev.last_appointment) {
        alertUser("New booking", `${b.service} for ${b.customer_name}, ${when(b.start)}`, "appointments");
      }
      if (changed.has("ticket") || changed.has("event")) refreshBadge();
      const watch = LIVE_VIEWS[current] || [];
      if (watch.some(k => changed.has(k))) {
        if (typingInView()) { pendingRefresh = true; $("updatesBar").classList.remove("hidden"); }
        else refreshView();
      }
    }
    livePrev = p;
    $("inboxBadge").textContent = p.inbox_open;
    $("inboxBadge").classList.toggle("hidden", !p.inbox_open);
    const total = p.inbox_open;
    $("mobileBadge").textContent = total; $("mobileBadge").classList.toggle("hidden", !total);
    document.title = (p.inbox_open ? `(${p.inbox_open}) ` : "") + `${session.get().org.name} – AskOwl AI`;
  } catch (ex) {
    if (ex.status === 401) return stopLive();
    if (++liveFails >= 2) $("liveDot").classList.add("off");
  }
  scheduleLive();
}

function alertUser(title, body, view) {
  toast(`${title}: ${body}`);
  chime();
  if (document.hidden) flashTitle(title);
  try {
    // With push on, this device already gets a notification from the server; don't show two.
    if (!localStorage.getItem("askowl_push") && "Notification" in window && Notification.permission === "granted" && document.hidden) {
      const n = new Notification(title, {body, tag: "askowl-" + view});
      n.onclick = () => { window.focus(); go(view); n.close(); };
    }
  } catch {}
}

let flashTimer = null;
function flashTitle(text) {
  clearInterval(flashTimer);
  const base = document.title; let on = false;
  flashTimer = setInterval(() => { document.title = (on = !on) ? `🔔 ${text}` : base; }, 1200);
  const stop = () => { if (!document.hidden) { clearInterval(flashTimer); document.title = base; document.removeEventListener("visibilitychange", stop); } };
  document.addEventListener("visibilitychange", stop);
}

// ---------------- Phone app: install, push notifications ----------------
const isStandalone = () => matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
const isIOS = () => /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const pushSupported = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
let installEvent = null, swReady = null;

if ("serviceWorker" in navigator) {
  swReady = navigator.serviceWorker.register("/app/sw.js", {scope: "/app/"}).then(() => navigator.serviceWorker.ready).catch(() => null);
  navigator.serviceWorker.addEventListener("message", e => {  // a notification was tapped while the app was open
    if (e.data?.askowl === "open") { const v = new URL(e.data.url).hash.slice(1); if (loaders[v]) go(v); }
  });
}
window.addEventListener("beforeinstallprompt", e => { e.preventDefault(); installEvent = e; $("installBtn").classList.remove("hidden"); });
window.addEventListener("appinstalled", () => { installEvent = null; $("installBtn").classList.add("hidden"); toast("AskOwl is installed"); });
$("installBtn").onclick = async () => {
  if (!installEvent) return;
  installEvent.prompt(); await installEvent.userChoice.catch(() => {}); installEvent = null; $("installBtn").classList.add("hidden");
};

function deviceLabel() {
  const ua = navigator.userAgent;
  const os = /iPhone/.test(ua) ? "iPhone" : /iPad/.test(ua) || isIOS() && !/iPhone/.test(ua) && navigator.maxTouchPoints > 1 ? "iPad"
    : /Android/.test(ua) ? "Android" : /Mac/.test(ua) ? "Mac" : /Windows/.test(ua) ? "Windows" : "Computer";
  const app = isStandalone() ? "app" : /Edg\//.test(ua) ? "Edge" : /Chrome\//.test(ua) ? "Chrome" : /Firefox\//.test(ua) ? "Firefox" : /Safari\//.test(ua) ? "Safari" : "browser";
  return `${os} (${app})`;
}

function b64ToBytes(b64) {
  const s = atob((b64 + "=".repeat((4 - b64.length % 4) % 4)).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(s, c => c.charCodeAt(0));
}

async function currentPushSub() {
  if (!pushSupported() || !swReady) return null;
  const reg = await swReady; return reg ? reg.pushManager.getSubscription() : null;
}

async function showNotifyState() {
  const btn = $("notifyBtn"), msg = $("notifyMsg");
  const os = isStandalone() ? "installed" : isIOS() ? "ios" : /Android/.test(navigator.userAgent) ? "android" : "desktop";
  document.querySelectorAll("#installHelp [data-os]").forEach(d => d.classList.toggle("hidden", d.dataset.os !== os));
  msg.textContent = ""; btn.disabled = false;
  if (!pushSupported()) {
    btn.disabled = true;
    msg.textContent = isIOS() && !isStandalone() ? "On iPhone, add AskOwl to your home screen first (see above), then open it from there." : "This browser can't get notifications.";
  } else if (Notification.permission === "denied") {
    btn.disabled = true;
    msg.textContent = "Notifications are blocked for this site. Allow them in your browser or phone settings, then come back.";
  } else {
    const sub = await currentPushSub().catch(() => null);
    btn.textContent = sub ? "Turn off notifications on this device" : "Turn on notifications on this device";
    btn.className = sub ? "ghost" : "primary";
    $("notifyTest").classList.toggle("hidden", !sub);
    try { sub ? localStorage.setItem("askowl_push", "1") : localStorage.removeItem("askowl_push"); } catch {}
  }
  try {
    const list = await api("/api/push/devices");
    $("deviceList").innerHTML = list.length ? `<div class="muted small">Getting notifications:</div>` + list.map(d =>
      `<div class="device-row"><span>${esc(d.label)} <span class="muted small">since ${when(d.created_at)}</span></span><button class="link" data-unsub="${d.id}">Remove</button></div>`).join("") : "";
  } catch {}
}

$("notifyBtn").onclick = async () => {
  const msg = $("notifyMsg"); $("notifyBtn").disabled = true;
  try {
    const reg = await swReady;
    const existing = await reg.pushManager.getSubscription();
    if (existing) {
      await api("/api/push/unsubscribe", {method: "POST", json: {endpoint: existing.endpoint}}).catch(() => {});
      await existing.unsubscribe();
      toast("Notifications are off on this device");
    } else {
      if (await Notification.requestPermission() !== "granted") throw new Error("Notifications weren't allowed.");
      const {public_key} = await api("/api/push/key");
      const sub = await reg.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: b64ToBytes(public_key)});
      await api("/api/push/subscribe", {method: "POST", json: {...sub.toJSON(), label: deviceLabel()}});
      toast("Notifications are on for this device");
    }
  } catch (ex) { msg.textContent = ex.message || "Couldn't change notifications."; }
  await showNotifyState();
};
$("notifyTest").onclick = async () => {
  try { await api("/api/push/test", {method: "POST"}); toast("Test sent. It should arrive in a few seconds."); } catch (ex) { toast(ex.message); }
};
$("deviceList").addEventListener("click", async e => {
  const id = e.target.dataset.unsub; if (!id) return;
  await api("/api/push/unsubscribe", {method: "POST", json: {id: +id}}).catch(ex => toast(ex.message));
  showNotifyState();
});

// Small screens: the menu slides out from the left.
function setMenu(open) {
  $("sideNav").classList.toggle("open", open);
  $("scrim").hidden = !open;
  $("menuBtn").setAttribute("aria-expanded", String(open));
}
$("menuBtn").onclick = () => setMenu(!$("sideNav").classList.contains("open"));
$("scrim").onclick = () => setMenu(false);
document.addEventListener("keydown", e => { if (e.key === "Escape") setMenu(false); });
$("updatesShow").onclick = refreshView;
document.addEventListener("visibilitychange", () => { if (!document.hidden && liveTimer) { clearTimeout(liveTimer); liveTick(); } });

// ---------------- Wiring ----------------
document.querySelectorAll(".seg [data-mode]").forEach(b => (b.onclick = () => {
  setAuthMode(b.dataset.mode);
  if (googleClientId) drawGoogleButton("googleBox", "googleBtn", b.dataset.mode === "signup" ? "signup_with" : "continue_with");
}));
$("authForm").onsubmit = submitAuth;
$("authForm").addEventListener("input", () => ($("authErr").textContent = ""));
$("logout").onclick = async () => {
  try {  // stop this device getting the previous person's notifications
    const sub = await currentPushSub();
    if (sub) { await api("/api/push/unsubscribe", {method: "POST", json: {endpoint: sub.endpoint}}).catch(() => {}); await sub.unsubscribe(); }
    localStorage.removeItem("askowl_push");
  } catch {}
  session.clear(); showAuth(); try { google.accounts.id.disableAutoSelect(); } catch {}
};
window.addEventListener("askowl:logout", showAuth);

document.querySelectorAll("#nav a[data-view]").forEach(a => (a.onclick = () => go(a.dataset.view)));
document.addEventListener("click", async (e) => {
  const t = e.target.closest("[data-go],[data-del],[data-internal],[data-close],[data-reopen],[data-delcase],[data-copy],[data-status]");
  if (!t) return;
  try {
    if (t.dataset.go) {
      go(t.dataset.go);
      const f = t.dataset.focus && $(t.dataset.focus);
      if (f) setTimeout(() => { f.scrollIntoView({behavior: "smooth", block: "center"}); (f.querySelector?.("input") || f).focus?.(); if (f.type === "file") f.click(); }, 250);
    }
    else if (t.dataset.del) {
      if (!confirm(`Remove ${t.dataset.name}? The assistant will stop using it.`)) return;
      await api(`/api/documents/${t.dataset.del}`, {method: "DELETE"}); toast("Removed"); loaders.knowledge();
    }
    else if (t.dataset.internal) {
      const on = t.dataset.on !== "1";
      await api(`/api/documents/${t.dataset.internal}`, {method: "PATCH", json: {internal: on}});
      toast(on ? "Team only: the assistant won't use it with customers" : "The assistant uses it again"); loaders.knowledge();
    }
    else if (t.dataset.close) await setTicket(t.dataset.close, "closed", "mail" in t.dataset);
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
// A starter document in the shape that answers best: one topic per heading, exact facts, FAQs as questions.
$("kbTemplate").onclick = () => {
  const name = session.get()?.org?.name || "Our business";
  const text = `# ${name}\n\n## About us\nWhat you do, who for, and what makes you different, in two or three sentences.\n\n## Opening hours\nMonday to Friday: 9am to 6pm\nSaturday: 10am to 2pm\nSunday: closed\nHolidays: say which days you close.\n\n## Address and parking\nStreet, city, and where to park. Mention public transport if useful.\n\n## Services and prices\n- Service one: $00, takes 30 minutes. What's included.\n- Service two: $00, takes 60 minutes. What's included.\n\n## Booking, changes and cancellations\nHow to book, how much notice you need to change or cancel, and any fee.\n\n## Payment\nWhich cards and payment methods you take, deposits, and insurance if it applies.\n\n## Do you take walk-ins?\nYes or no, and when.\n\n## Do you have a refund policy?\nWhen refunds are given and how long they take.\n\n## (Add the questions customers ask you most, each as its own heading)\nThe answer, with the exact facts.\n`;
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], {type: "text/markdown"}));
  a.download = "AskOwl starter template.md"; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000);
};
const drop = $("drop");
["dragenter", "dragover"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", e => uploadFiles(e.dataTransfer.files));

$("askForm").onsubmit = ask;
$("q").addEventListener("input", () => { if ($("answer").querySelector(".err")) $("answer").innerHTML = ""; });
$("caseForm").onsubmit = (e) => addCase(e).catch(ex => toast(ex.message));
$("runEval").onclick = runEval;
$("settingsForm").onsubmit = saveSettings;
$("voiceHear").onclick = () => {
  // Preview the greeting with the closest browser voice for the chosen accent
  const f = $("settingsForm"), o = f.voice_style.selectedOptions[0];
  if (!o || !window.askowlVoice) return;
  const text = f.greeting.value.trim() || f.greeting.placeholder;
  window.askowlVoice.say(text, o.dataset.accent, o.dataset.gender);
};
$("voiceProvider").onchange = saveProvider;
$("numberSearch").onsubmit = searchNumbers;
document.querySelectorAll("[data-jump]").forEach(a => a.onclick = e => {
  e.preventDefault();
  const el = $(a.dataset.jump);
  (el.closest(".card") || el).scrollIntoView({behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start"});
});

$("numberResults").onclick = e => { const b = e.target.closest("[data-get]"); if (b) getNumber(b); };
$("numbersList").onclick = e => { const b = e.target.closest("[data-release]"); if (b) releaseNumber(b); };
$("limitsForm").onsubmit = saveLimits;
$("inviteForm").onsubmit = sendInvite;
$("passwordForm").onsubmit = changePassword;
$("profileForm").onsubmit = saveProfile;
$("bookingForm").onsubmit = saveBooking;
$("serviceForm").onsubmit = addService;
$("staffBook").onsubmit = staffBook;
["service_id", "day", "outside_hours"].forEach(n => ($("staffBook")[n].onchange = loadStaffSlots));
$("apptFilter").addEventListener("click", e => {
  const b = e.target.closest("[data-scope]"); if (!b) return;
  apptScope = b.dataset.scope;
  document.querySelectorAll("#apptFilter button").forEach(x => x.classList.toggle("on", x === b));
  loaders.appointments();
});
$("renewCalendar").onclick = async () => {
  if (!confirm("Make a new calendar link? Calendars using the old link will stop updating until you add the new one.")) return;
  try { $("calendarUrl").textContent = (await api("/api/booking/calendar/renew", {method: "POST"})).url; toast("New link made"); }
  catch (ex) { toast(ex.message); }
};
document.addEventListener("click", async e => {
  const c = e.target.closest("[data-cancelappt]"), d = e.target.closest("[data-delservice]");
  try {
    if (c) {
      if (!confirm(`Cancel the appointment for ${c.dataset.name}? Remember to let them know.`)) return;
      await api(`/api/appointments/${c.dataset.cancelappt}/cancel`, {method: "POST"}); toast("Appointment cancelled"); loaders.appointments();
    } else if (d) {
      if (!confirm(`Remove ${d.dataset.name}? Customers won't be able to book it. Existing appointments stay.`)) return;
      await api(`/api/booking/services/${d.dataset.delservice}`, {method: "DELETE"}); loadBookingSettings();
    }
  } catch (ex) { toast(ex.message); }
});
$("ticketAssigned").onchange = () => loaders.tickets();
$("joinForm").onsubmit = submitJoin;
$("forgotLink").onclick = () => showForgot(true);
$("forgotBack").onclick = () => showForgot(false);
$("forgotForm").onsubmit = submitForgot;
$("resetForm").onsubmit = submitReset;
$("resetToLogin").onclick = () => { try { history.replaceState(null, "", "#"); } catch {} showAuth(); };
$("joinToLogin").onclick = () => { try { history.replaceState(null, "", "#"); } catch {} showAuth(); };

// ---------------- Plans and billing ----------------
const STATUS_TAG = {trial: ["ok", "Free trial"], trial_ended: ["bad", "Trial ended"], active: ["ok", "Active"],
  past_due: ["warn", "Payment failed"], canceled: ["bad", "Cancelled"], early_access: ["ok", "Early access"]};
let billPeriod = "month", billing = null;
const longDate = iso => iso ? new Date(iso).toLocaleDateString(undefined, {month: "long", day: "numeric", year: "numeric"}) : "";

function planText(b) {
  const days = b.days_left === 1 ? "1 day" : `${b.days_left} days`;
  if (b.status === "trial") return `Your free trial has ${days} left, with everything in Growth, ${b.limits.minutes} phone minutes and 1 team member besides you. Choose a plan any time; billing starts when the trial ends on ${longDate(b.trial_ends_at)}.`;
  if (b.status === "trial_ended") return "Your free trial has ended, so your assistant isn't answering customers right now. Choose a plan and it starts again straight away; everything you set up is still here.";
  if (b.status === "past_due") return "Your last payment didn't go through. Update your card in Manage billing to keep your assistant answering.";
  if (b.status === "canceled") return b.answering ? `Your plan is cancelled and keeps working until ${longDate(b.period_end)}.` : "Your plan has ended, so your assistant isn't answering customers. Choose a plan to start again.";
  if (b.status === "early_access") return "You joined during early access, so you have every feature with no limits. Thank you for being early.";
  return `Renews ${b.interval === "year" ? "yearly" : "monthly"}${b.period_end ? " on " + longDate(b.period_end) : ""}. Change plan or cancel any time.`;
}

async function refreshPlan() {
  try { billing = await api("/api/billing"); } catch { return; }
  const b = billing, bar = $("planBar");
  let text = "", kind = "";
  if (b.status === "trial") text = `Free trial: ${b.days_left === 1 ? "1 day" : b.days_left + " days"} left.`;
  if (b.status === "trial_ended" && !b.answering) { text = "Your free trial has ended and your assistant is paused."; kind = "bad"; }
  if (b.status === "past_due") { text = "Your last payment failed. Update your card to keep answering."; kind = "warn"; }
  if (b.status === "canceled" && !b.answering) { text = "Your plan has ended and your assistant is paused."; kind = "bad"; }
  $("orgPlan").textContent = b.plan_name;
  const calm = text && !kind;  // a running trial: a quiet note in the sidebar, not a banner on every page
  $("planCardText").textContent = calm ? text.replace(/\.$/, "") : "";
  $("planCard").classList.toggle("hidden", !calm);
  $("planBarText").textContent = text;
  $("planBarLink").textContent = b.status === "past_due" ? "Update card" : "Choose a plan";
  bar.className = "plan-bar" + (kind ? " " + kind : "") + (text && kind ? "" : " hidden");
}
$("planBarLink").onclick = () => go("billing");

function meter(id, used, limit) {
  $(id).textContent = limit ? `${used.toLocaleString()} of ${limit.toLocaleString()}` : `${used.toLocaleString()}, no limit`;
  const fill = $(id + "Bar");
  if (fill) { const pct = limit ? Math.min(100, Math.round(used / limit * 100)) : 0; fill.style.width = pct + "%"; fill.classList.toggle("full", pct >= 90); }
}

function drawBilling(b) {
  const tag = STATUS_TAG[b.status] || ["gray", b.status];
  $("billPlan").textContent = b.plan_name;
  $("billStatus").className = "tag " + tag[0]; $("billStatus").textContent = tag[1];
  $("billText").textContent = planText(b);
  meter("mMinutes", b.usage.minutes, b.usage.minutes_limit);
  meter("mSeats", b.usage.seats, b.limits.seats);
  meter("mAi", b.usage.ai_replies || 0, b.usage.ai_replies_limit || 0);
  $("billAiOver").classList.toggle("hidden", !b.usage.ai_over);
  $("mPages").textContent = `Up to ${b.limits.pages}`;
  $("billManage").classList.toggle("hidden", !(b.has_customer && b.can_manage && b.billing_on));
  $("billOff").classList.toggle("hidden", b.billing_on);
  const paid = ["active", "past_due"].includes(b.status);
  $("billPlans").innerHTML = b.plans.map(p => {
    const isCurrent = paid && p.id === b.plan && (b.interval || "month") === billPeriod;
    const price = billPeriod === "year" ? p.yearly : p.monthly;
    const label = isCurrent ? "Your plan" : paid ? `Switch to ${p.name}` : `Choose ${p.name}`;
    return `<div class="bplan ${p.popular ? "popular" : ""} ${isCurrent ? "current" : ""}">
      ${p.popular ? '<span class="flag">Most popular</span>' : ""}
      <h3>${esc(p.name)}</h3><p class="for">${esc(p.blurb)}</p>
      <div><span class="amt">$${price}</span> <span class="per">${billPeriod === "year" ? "a year" : "a month"}</span></div>
      <ul>${p.points.map(x => `<li>${esc(x)}</li>`).join("")}</ul>
      <button class="${p.popular ? "primary" : "ghost"}" data-choose="${p.id}" ${isCurrent || !b.can_manage || !b.billing_on ? "disabled" : ""}>${label}</button>
    </div>`;
  }).join("");
}

loaders.billing = async () => { billing = await api("/api/billing"); drawBilling(billing); };
document.querySelectorAll("#billPeriod button").forEach(btn => btn.onclick = () => {
  billPeriod = btn.dataset.period;
  document.querySelectorAll("#billPeriod button").forEach(x => x.classList.toggle("on", x === btn));
  if (billing) drawBilling(billing);
});
$("billPlans").addEventListener("click", async e => {
  const b = e.target.closest("[data-choose]"); if (!b) return;
  const name = b.textContent;
  b.disabled = true; b.textContent = "Opening secure checkout…";
  try {
    const r = await api("/api/billing/checkout", {method: "POST", json: {plan: b.dataset.choose, interval: billPeriod}});
    if (r.url) { location.href = r.url; return; }
    toast("Plan changed"); await loaders.billing(); refreshPlan();
  } catch (ex) { toast(ex.message); b.disabled = false; b.textContent = name; }
});
$("billManage").onclick = async () => {
  try { const r = await api("/api/billing/portal", {method: "POST"}); location.href = r.url; }
  catch (ex) { toast(ex.message); }
};
async function checkoutDone() {
  try { history.replaceState(null, "", "#billing"); } catch {}
  toast("Thank you! Your plan is being set up.");
  for (let i = 0; i < 6; i++) {  // Stripe tells the server within a few seconds
    await new Promise(r => setTimeout(r, 2000));
    await refreshPlan();
    if (billing && ["active", "past_due"].includes(billing.status)) { if (current === "billing") drawBilling(billing); toast(`You're on ${billing.plan_name}.`); return; }
  }
}

// ---------------- Developers (admins) ----------------
function drawKeys(d) {
  $("devBase").textContent = d.base_url;
  $("devSpec").textContent = d.spec_url.replace(/^https?:\/\//, ""); $("devSpec").href = d.spec_url;
  $("devCurl").textContent = `curl ${d.base_url}/answers \\\n  -H "Authorization: Bearer $ASKOWL_API_KEY" \\\n  -H "Content-Type: application/json" \\\n  -d '{"question": "What are your opening hours?"}'`;
  $("keyForm").classList.toggle("hidden", !d.included);
  if (!d.included) showLocked("developers", "The developer API is part of the Growth and Pro plans. Choose a plan in Billing to create keys.");
  $("keyTable").innerHTML = d.keys.length
    ? `<thead><tr><th>Name</th><th>Key</th><th>Created</th><th>Last used</th><th></th></tr></thead><tbody>` + d.keys.map(k => `<tr class="${k.revoked ? "muted" : ""}">
        <td>${esc(k.name)}</td><td><code>${esc(k.prefix)}…</code></td><td>${when(k.created_at)}</td>
        <td>${k.last_used_at ? when(k.last_used_at) : '<span class="muted">Never</span>'}</td>
        <td>${k.revoked ? '<span class="tag gray">Revoked</span>' : `<button class="danger" data-revoke="${k.id}" data-name="${esc(k.name)}">Revoke</button>`}</td></tr>`).join("") + "</tbody>"
    : `<tbody><tr><td class="muted">No keys yet.</td></tr></tbody>`;
}
loaders.developers = async () => { const d = await api("/api/developer"); drawKeys(d); return d.included ? null : "locked"; };
$("keyForm").onsubmit = async e => {
  e.preventDefault();
  const f = e.target; $("keyErr").textContent = "";
  try {
    const k = await api("/api/developer/keys", {method: "POST", json: {name: f.name.value.trim()}});
    f.reset();
    $("newKeyValue").textContent = k.key; $("newKey").classList.remove("hidden");
    await loaders.developers();
  } catch (ex) { $("keyErr").textContent = ex.message; }
};
$("copyKey").onclick = async () => {
  try { await navigator.clipboard.writeText($("newKeyValue").textContent); toast("Key copied"); }
  catch { toast("Select the key and copy it"); }
};
$("keyTable").addEventListener("click", async e => {
  const b = e.target.closest("[data-revoke]"); if (!b) return;
  if (!confirm(`Revoke "${b.dataset.name}"? Anything using this key stops working straight away.`)) return;
  try { await api(`/api/developer/keys/${b.dataset.revoke}`, {method: "DELETE"}); toast("Key revoked"); loaders.developers(); }
  catch (ex) { toast(ex.message); }
});
document.querySelectorAll("[data-view-link]").forEach(a => a.onclick = () => go(a.dataset.viewLink));

// A feature the plan doesn't include: say so on the screen, with a way to upgrade.
function showLocked(view, message) {
  const el = document.querySelector(`.view[data-view="${view}"]`);
  if (!el || el.querySelector(".locked")) return;
  const box = document.createElement("div");
  box.className = "locked";
  box.innerHTML = `<h2>Not included in your plan</h2><p>${esc(message)}</p><button class="primary">See plans</button>`;
  box.querySelector("button").onclick = () => go("billing");
  const h1 = el.querySelector("h1");
  if (h1) h1.after(box); else el.prepend(box);
}

// Catch-all so a failed screen load shows a message instead of failing silently.
for (const k of Object.keys(loaders)) {
  const fn = loaders[k];
  loaders[k] = () => fn().then(result => {
    if (result !== "locked") document.querySelector(`.view[data-view="${k}"] .locked`)?.remove();  // the plan includes it now
  }).catch(ex => {
    if (ex.status === 402) return showLocked(k, ex.message);
    if (ex.status !== 401) toast(ex.message);
  });
}

function route() {
  if (location.hash === "#signup" && !session.get()) {  // "Start free" on the homepage
    try { history.replaceState(null, "", "#"); } catch {}
    showAuth(); setAuthMode("signup"); return;
  }
  const m = location.hash.match(/^#invite=([A-Za-z0-9_-]+)$/);
  if (m) return showJoin(m[1]);
  const r = location.hash.match(/^#reset=([A-Za-z0-9_-]+)$/);
  if (r) return showReset(r[1]);
  const v = location.hash.match(/^#verify=([A-Za-z0-9_-]+)$/);
  if (v) return confirmEmail(v[1]);
  session.get() ? startApp() : showAuth();
}
route();
window.addEventListener("hashchange", () => { if (/^#(invite|reset|verify)=/.test(location.hash)) route(); });
