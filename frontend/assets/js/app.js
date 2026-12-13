/* Dashboard logic: assistant, invoice audit, evaluation report, tickets. */

const EXAMPLES = {
  demo_streaming: ["My TV says no signal", "What channel is ESPN?", "My remote won't pair", "When is the property billed?", "What's the weather tomorrow?", "I want a real person"],
  demo_dental: ["What time do you open Saturday?", "Do you take Delta Dental?", "How much is a cleaning?", "Can you book me a flight?"],
};

async function loadInfo() {
  const i = await api("/api/info");
  $("brand").textContent = i.brand; document.title = `${i.brand} – Dashboard`;
  $("meta").innerHTML = `${esc(i.tenant_name)} · ${i.chunks} knowledge sections · LLM: ${esc(i.llm)}`;
  (EXAMPLES[i.tenant] || []).forEach(t => {
    const b = document.createElement("button"); b.className = "chip"; b.textContent = t;
    b.onclick = () => { $("q").value = t; ask(); }; $("examples").appendChild(b);
  });
}

async function loadStats() {
  const s = await api("/api/stats");
  const e = s.eval;
  if (e) {
    $("k-acc").textContent = pct(e.accuracy);
    $("k-hal").textContent = pct(e.hallucination_rate);
    $("k-cost").textContent = usd(e.cost.blended_cost_per_call);
    $("k-cost-sub").textContent = `AI only ${usd(e.cost.ai_cost_per_call)} vs human ${usd(e.cost.human_cost_per_call)}`;
    $("k-save").textContent = pct(e.cost.savings_pct);
  }
  const t = s.tickets;
  if (t.total) { $("k-res").textContent = pct(t.ai_resolution_rate); $("k-res-sub").textContent = `${t.ai_resolved} of ${t.total} live tickets`; }
  else if (e) { $("k-res").textContent = pct(e.ai_resolution_rate); $("k-res-sub").textContent = "on the test set"; }
}

async function ask() {
  const q = $("q").value.trim(); if (!q) { $("answer").innerHTML = `<div class="src" style="color:var(--bad)">Type a question first.</div>`; return; }
  $("askBtn").disabled = true;
  try {
    const a = await api("/api/ask", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({question: q})});
    const tag = a.handoff ? `<span class="tag warn">Handed to a human</span>` : `<span class="tag ok">Solved by AI</span>`;
    const src = a.sources.length ? `Source: ${esc(a.sources[0].section)} (${a.sources[0].source})` : "Caller asked for a person";
    $("answer").innerHTML = `<div class="bubble">${tag} <span class="src">ticket #${a.ticket_id} · confidence ${a.confidence}</span>\n\n${esc(a.answer)}</div><div class="src">${src}</div>`;
    loadTickets(); loadStats();
  } catch (err) { $("answer").innerHTML = `<div class="src" style="color:var(--bad)">${esc(err.message)}</div>`; }
  $("askBtn").disabled = false;
}

function renderInvoice(r) {
  if (r.error) { $("invOut").innerHTML = `<div class="src" style="color:var(--bad)">${esc(r.error)}</div>`; return; }
  const rows = r.flags.map(f => `<tr><td><span class="tag bad">${esc(f.type.replaceAll("_"," "))}</span></td><td>${esc(f.item)}<div class="src">${esc(f.message)}</div></td><td class="money">${usd(f.overcharge)}</td></tr>`).join("");
  $("invOut").innerHTML = `
    <div class="bubble" style="white-space:normal">
      <div style="display:flex;justify-content:space-between;align-items:baseline">
        <div>${esc(r.vendor)} · ${esc(r.invoice_number)}<div class="src">Billed ${usd(r.billed_total)} → should be ${usd(r.expected_total)}</div></div>
        <div style="text-align:right"><div class="savings">${usd(r.potential_savings)}</div><div class="src">potential overcharge</div></div>
      </div>
      ${r.flags.length ? `<table style="margin-top:10px"><thead><tr><th>Issue</th><th>Detail</th><th>Amount</th></tr></thead><tbody>${rows}</tbody></table>` : `<p><span class="tag ok">Approved</span> No issues found.</p>`}
    </div>`;
}

async function checkInvoice() {
  $("invBtn").disabled = true;
  try { renderInvoice(await api("/api/invoice/check", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({text: $("inv").value})})); }
  catch (err) { $("invOut").innerHTML = `<div class="src" style="color:var(--bad)">${esc(err.message)}</div>`; }
  $("invBtn").disabled = false;
}

async function uploadInvoice(ev) {
  const f = ev.target.files[0]; if (!f) return;
  const fd = new FormData(); fd.append("file", f);
  try { renderInvoice(await api("/api/invoice/upload", {method: "POST", body: fd})); }
  catch (err) { $("invOut").innerHTML = `<div class="src" style="color:var(--bad)">${esc(err.message)}</div>`; }
}

function renderEval(e) {
  if (!e || !e.rows) return;
  $("evalMeta").textContent = `${e.total} test questions · run ${new Date(e.run_at).toLocaleString()} · mode: ${e.llm_mode}`;
  $("evalTable").querySelector("tbody").innerHTML = e.rows.map(r => `
    <tr><td>${esc(r.question)}</td>
    <td>${r.correct ? '<span class="tag ok">Pass</span>' : `<span class="tag bad">Fail</span><div class="src">${esc(r.reason)}</div>`}${r.handoff ? ' <span class="tag warn">handoff</span>' : ''}</td>
    <td>${r.grounded === null ? "–" : (r.grounded ? "Yes" : '<span class="tag bad">No</span>')}</td>
    <td>${r.confidence}</td><td class="src" style="margin:0">${esc(r.answer.slice(0, 140))}${r.answer.length > 140 ? "…" : ""}</td></tr>`).join("");
}

async function runEval() {
  $("evalBtn").disabled = true;
  try { renderEval(await api("/api/eval/run", {method: "POST"})); await loadStats(); }
  finally { $("evalBtn").disabled = false; }
}

async function loadTickets() {
  const t = await api("/api/tickets?limit=30");
  $("ticketTable").querySelector("tbody").innerHTML = t.length ? t.map(x => `
    <tr><td>${x.id}</td><td>${new Date(x.created_at).toLocaleTimeString()}</td><td>${esc(x.channel)}</td><td>${esc(x.question)}</td>
    <td>${x.status === "ai_resolved" ? '<span class="tag ok">AI resolved</span>' : '<span class="tag warn">Human handoff</span>'}</td><td>${x.confidence.toFixed(2)}</td></tr>`).join("")
    : `<tr><td colspan="6" class="src">No tickets yet. Ask a question or call the phone number.</td></tr>`;
}

$("askBtn").onclick = ask;
$("q").addEventListener("keydown", e => { if (e.key === "Enter") ask(); });
$("q").addEventListener("input", () => { if ($("answer").querySelector('[style*="--bad"]')) $("answer").innerHTML = ""; });
$("invBtn").onclick = checkInvoice;
$("invFile").onchange = uploadInvoice;
$("evalBtn").onclick = runEval;
$("refreshBtn").onclick = () => { loadTickets(); loadStats(); };

(async () => {
  await loadInfo();
  api("/api/invoice/sample").then(s => { $("inv").value = s.text || "Item | Qty | Unit Price | Amount\n"; });
  api("/api/eval/latest").then(renderEval);
  loadStats(); loadTickets();
})();
