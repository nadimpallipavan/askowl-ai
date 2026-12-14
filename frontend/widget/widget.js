/*
 * AskOwl AI chat widget. Businesses paste one line on their website:
 *   <script src="https://YOUR-SERVER/widget/widget.js" data-business="your-slug" defer></script>
 * Self-contained: no dependencies, styles scoped in a Shadow DOM so it never clashes with the host site.
 */
(function () {
  var script = document.currentScript || document.querySelector('script[data-business]');
  if (!script) return;
  var slug = script.getAttribute("data-business");
  var api = script.getAttribute("data-api") || new URL(script.src).origin;
  if (!slug || window.__askowlLoaded) return;
  window.__askowlLoaded = true;

  var host = document.createElement("div");
  host.style.cssText = "position:fixed;right:20px;bottom:20px;z-index:2147483000";
  document.body.appendChild(host);
  var root = host.attachShadow({ mode: "open" });

  root.innerHTML =
    '<style>' +
    '*{box-sizing:border-box;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}' +
    '.btn{width:56px;height:56px;border-radius:50%;border:0;color:#fff;cursor:pointer;box-shadow:0 6px 20px rgba(0,0,0,.2);font-size:24px}' +
    '.panel{display:none;position:absolute;right:0;bottom:70px;width:340px;max-width:calc(100vw - 40px);height:460px;max-height:calc(100vh - 110px);background:#fff;border-radius:14px;box-shadow:0 12px 40px rgba(0,0,0,.22);overflow:hidden;flex-direction:column}' +
    '.panel.open{display:flex}' +
    '.head{padding:14px 16px;color:#fff;font-weight:600;font-size:15px;display:flex;justify-content:space-between;align-items:center}' +
    '.x{background:none;border:0;color:#fff;font-size:20px;cursor:pointer}' +
    '.msgs{flex:1;overflow-y:auto;padding:14px;background:#f7f7f9;display:flex;flex-direction:column;gap:8px}' +
    '.m{max-width:85%;padding:9px 12px;border-radius:12px;font-size:14px;line-height:1.45;white-space:pre-wrap;word-wrap:break-word}' +
    '.bot{background:#fff;border:1px solid #e6e6ea;align-self:flex-start;color:#1b1b1f}' +
    '.me{align-self:flex-end;color:#fff}' +
    '.note{font-size:12px;color:#6b6b76;align-self:flex-start}' +
    'form{display:flex;border-top:1px solid #e6e6ea}' +
    'input{flex:1;border:0;padding:12px 14px;font-size:14px;outline:none}' +
    'button.send{border:0;background:none;padding:0 14px;font-weight:600;cursor:pointer}' +
    '.foot{font-size:11px;color:#9a9aa5;text-align:center;padding:4px 0 6px;background:#fff}' +
    '.cform{align-self:stretch;background:#fff;border:1px solid #e6e6ea;border-radius:12px;padding:10px;display:flex;flex-direction:column;gap:6px;border-top:1px solid #e6e6ea}' +
    '.cform p{margin:0;font-size:13px;color:#1b1b1f}' +
    '.cform input{border:1px solid #d9d9e0;border-radius:8px;padding:8px 10px;font-size:14px;flex:none}' +
    '.cform button{border:0;border-radius:8px;padding:9px;color:#fff;font-weight:600;cursor:pointer;font-size:14px}' +
    '.cform .cerr{font-size:12px;color:#b42318;min-height:0}' +
    '</style>' +
    '<div class="panel" role="dialog" aria-label="Chat">' +
    '  <div class="head"><span class="title">Chat with us</span><button class="x" aria-label="Close">×</button></div>' +
    '  <div class="msgs" aria-live="polite"></div>' +
    '  <form class="ask"><input placeholder="Type your question…" aria-label="Your question" maxlength="1000"><button class="send" type="submit">Send</button></form>' +
    '  <div class="foot">AI assistant · answers from this business\'s own information</div>' +
    '</div>' +
    '<button class="btn" aria-label="Open chat">💬</button>';

  var $ = function (s) { return root.querySelector(s); };
  var panel = $(".panel"), msgs = $(".msgs"), input = $("input"), color = "#4f46e5", greeted = false;

  function add(text, who) {
    var d = document.createElement("div");
    d.className = who === "me" ? "m me" : who === "note" ? "note" : "m bot";
    if (who === "me") d.style.background = color;
    d.textContent = text;
    msgs.appendChild(d);
    msgs.scrollTop = msgs.scrollHeight;
    return d;
  }

  fetch(api + "/api/public/" + encodeURIComponent(slug) + "/config")
    .then(function (r) { return r.ok ? r.json() : null; })
    .then(function (cfg) {
      if (!cfg) return;
      color = cfg.color || color;
      $(".btn").style.background = color;
      $(".head").style.background = color;
      $(".send").style.color = color;
      $(".title").textContent = cfg.name;
      panel.dataset.greeting = cfg.greeting;
    });
  $(".btn").style.background = color;
  $(".head").style.background = color;

  $(".btn").onclick = function () {
    panel.classList.toggle("open");
    if (panel.classList.contains("open")) {
      if (!greeted) { add(panel.dataset.greeting || "Hi! How can I help?", "bot"); greeted = true; }
      input.focus();
    }
  };
  $(".x").onclick = function () { panel.classList.remove("open"); };

  // Lets the page open the chat from its own button: window.AskOwlChat.open()
  window.AskOwlChat = { open: function () { if (!panel.classList.contains("open")) $(".btn").onclick(); } };

  function askContact(ticketId, key) {
    var f = document.createElement("form");
    f.className = "cform";
    f.setAttribute("novalidate", "");
    f.innerHTML =
      '<p>Leave your email or phone and the team will get back to you.</p>' +
      '<input name="name" placeholder="Your name (optional)" maxlength="100" autocomplete="name" aria-label="Your name">' +
      '<input name="contact" placeholder="Email or phone" maxlength="200" autocomplete="email" aria-label="Email or phone">' +
      '<div class="cerr" aria-live="polite"></div>' +
      '<button type="submit">Send my details</button>';
    f.querySelector("button").style.background = color;
    f.onsubmit = function (e) {
      e.preventDefault();
      var name = f.elements.name.value.trim(), contact = f.elements.contact.value.trim(), err = f.querySelector(".cerr");
      if (contact.length < 3) { err.textContent = "Please enter an email or phone number."; return; }
      f.querySelector("button").disabled = true;
      fetch(api + "/api/public/" + encodeURIComponent(slug) + "/tickets/" + ticketId + "/contact", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ key: key, name: name, contact: contact }),
      })
        .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
        .then(function (res) {
          if (!res.ok) { err.textContent = res.j.detail || "Sorry, that didn't work."; f.querySelector("button").disabled = false; return; }
          f.remove();
          add("Thanks" + (name ? ", " + name : "") + "! We'll contact you at " + contact + ". Reference #" + ticketId, "note");
        })
        .catch(function () { err.textContent = "Sorry, I can't connect right now."; f.querySelector("button").disabled = false; });
    };
    msgs.appendChild(f);
    msgs.scrollTop = msgs.scrollHeight;
  }

  $("form.ask").onsubmit = function (e) {
    e.preventDefault();
    var q = input.value.trim();
    if (!q) return;
    input.value = "";
    add(q, "me");
    var typing = add("…", "bot");
    fetch(api + "/api/public/" + encodeURIComponent(slug) + "/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: q }),
    })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (res) {
        typing.textContent = res.ok ? res.j.answer : (res.j.detail || "Sorry, something went wrong.");
        if (res.ok && res.j.handoff) {
          if (res.j.contact_key) askContact(res.j.ticket_id, res.j.contact_key);
          else add("A team member will follow up. Reference #" + res.j.ticket_id, "note");
        }
      })
      .catch(function () { typing.textContent = "Sorry, I can't connect right now. Please try again."; });
  };
})();
