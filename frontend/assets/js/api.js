/* Thin wrapper around the backend REST API. */
const $ = (id) => document.getElementById(id);
const pct = (x) => (x == null ? "–" : Math.round(x * 100) + "%");
const usd = (x) => "$" + Number(x).toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2});
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));

const api = async (path, opts = {}) => {
  const r = await fetch(window.APP_CONFIG.API_BASE + path, opts);
  if (!r.ok) throw new Error(await r.text());
  return r.json();
};
