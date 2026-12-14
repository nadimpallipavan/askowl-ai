/* REST client, session storage and small helpers. */
const $ = (id) => document.getElementById(id);
const pct = (x) => (x == null ? "–" : Math.round(x * 100) + "%");
const usd = (x) => "$" + Number(x).toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2});
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const when = (iso) => { const d = new Date(iso); return d.toLocaleDateString(undefined, {month:"short", day:"numeric"}) + " " + d.toLocaleTimeString(undefined, {hour:"2-digit", minute:"2-digit"}); };

const session = {
  get() { try { return JSON.parse(localStorage.getItem("askowl_session") || "null"); } catch { return null; } },
  set(s) { try { localStorage.setItem("askowl_session", JSON.stringify(s)); } catch {} },
  clear() { try { localStorage.removeItem("askowl_session"); } catch {} },
};

class ApiError extends Error { constructor(status, message) { super(message); this.status = status; } }

async function api(path, {method = "GET", json, form} = {}) {
  const headers = {};
  const s = session.get();
  if (s?.token) headers.Authorization = `Bearer ${s.token}`;
  let body;
  if (json !== undefined) { headers["Content-Type"] = "application/json"; body = JSON.stringify(json); }
  if (form) body = form;
  const r = await fetch(window.APP_CONFIG.API_BASE + path, {method, headers, body});
  if (r.status === 204) return null;
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    let msg = data.detail || `Request failed (${r.status})`;
    if (Array.isArray(msg)) msg = msg.map(e => `${(e.loc || []).slice(-1)[0]}: ${e.msg}`).join("; ");
    // Only log out if this request used the login we still have (a late reply from an old login must not end a new one).
    if (r.status === 401 && s && session.get()?.token === s.token) { session.clear(); window.dispatchEvent(new Event("askowl:logout")); }
    throw new ApiError(r.status, msg);
  }
  return data;
}

function toast(msg) {
  const t = $("toast"); t.textContent = msg; t.classList.remove("hidden");
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.add("hidden"), 2600);
}
