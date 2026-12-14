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
    '.btn{position:relative;width:56px;height:56px;border-radius:50%;border:0;color:#fff;cursor:pointer;box-shadow:0 6px 20px rgba(0,0,0,.2);font-size:24px}' +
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
    '.cform input,.cform textarea,.cform select{border:1px solid #d9d9e0;border-radius:8px;padding:8px 10px;font-size:14px;flex:none;font-family:inherit;background:#fff;color:#1b1b1f}' +
    '.cform label{font-size:12px;color:#4b4b55;display:flex;flex-direction:column;gap:3px}' +
    '.cform textarea{resize:vertical;min-height:54px}' +
    '.cform button{border:0;border-radius:8px;padding:9px;color:#fff;font-weight:600;cursor:pointer;font-size:14px}' +
    '.cform .cerr{font-size:12px;color:#b42318;min-height:0}' +
    '.bk{align-self:stretch;background:#fff;border:1px solid #e6e6ea;border-radius:12px;padding:10px;display:flex;flex-direction:column;gap:8px;font-size:14px;color:#1b1b1f}' +
    '.bk p{margin:0}.bk .opts{display:flex;flex-wrap:wrap;gap:6px}' +
    '.bk .opt{border:1px solid #d9d9e0;background:#fff;border-radius:8px;padding:7px 10px;font-size:13px;cursor:pointer;text-align:left;color:#1b1b1f}' +
    '.bk .opt:hover,.bk .opt:focus-visible{border-color:currentColor;outline:none}' +
    '.bk .opt small{display:block;color:#6b6b76;font-size:12px}' +
    '.bk .back{background:none;border:0;padding:0;font-size:12px;color:#6b6b76;cursor:pointer;align-self:flex-start;text-decoration:underline}' +
    '.bk input{border:1px solid #d9d9e0;border-radius:8px;padding:8px 10px;font-size:14px;flex:none}' +
    '.bk .go{border:0;border-radius:8px;padding:9px;color:#fff;font-weight:600;cursor:pointer;font-size:14px}' +
    '.bk .cerr{font-size:12px;color:#b42318}' +
    '.who{display:block;font-size:11px;color:#6b6b76;margin-bottom:2px;font-weight:600}' +
    '.person{border-color:#c7c7d1}' +
    '.unread{position:absolute;top:-2px;right:-2px;width:14px;height:14px;border-radius:50%;background:#e11d48;border:2px solid #fff;display:none}' +
    '.unread.on{display:block}' +
    '.status{font-size:12px;font-weight:400;opacity:.9;display:block}' +
    '.bookbtn{background:rgba(255,255,255,.18);border:0;color:#fff;border-radius:8px;padding:5px 10px;font-size:13px;font-weight:600;cursor:pointer;margin-left:auto;margin-right:8px}' +
    '</style>' +
    '<div class="panel" role="dialog" aria-label="Chat">' +
    '  <div class="head"><span><span class="title">Chat with us</span><span class="status"></span></span><button class="bookbtn" type="button" hidden>Book a time</button><button class="x" aria-label="Close">×</button></div>' +
    '  <div class="msgs" aria-live="polite"></div>' +
    '  <form class="ask"><input placeholder="Type your question…" aria-label="Your question" maxlength="1000"><button class="send" type="submit">Send</button></form>' +
    '  <div class="foot">AI assistant · answers from this business\'s own information</div>' +
    '</div>' +
    '<button class="btn" aria-label="Open chat">💬<span class="unread" aria-hidden="true"></span></button>';

  var $ = function (s) { return root.querySelector(s); };
  var panel = $(".panel"), msgs = $(".msgs"), input = $("input"), color = "#4f46e5", greeted = false;

  function add(text, who, name) {
    var d = document.createElement("div");
    d.className = who === "me" ? "m me" : who === "note" ? "note" : "m bot" + (name ? " person" : "");
    if (who === "me") d.style.background = color;
    if (name) { var n = document.createElement("span"); n.className = "who"; n.textContent = name; d.appendChild(n); }
    d.appendChild(document.createTextNode(text));
    msgs.appendChild(d);
    msgs.scrollTop = msgs.scrollHeight;
    return d;
  }

  // ---------- live chat: one conversation per visitor, kept while they browse the site ----------
  // The team can join from the dashboard; the widget checks for their replies every few seconds.
  var storeKey = "askowl-chat-" + slug, chat = null, shown = {}, pollTimer = null, chatStatus = "ai";
  try { chat = JSON.parse(sessionStorage.getItem(storeKey) || "null"); } catch (e) { chat = null; }
  function saveChat() { try { chat ? sessionStorage.setItem(storeKey, JSON.stringify(chat)) : sessionStorage.removeItem(storeKey); } catch (e) {} }
  function markShown(id) { if (id) { shown[id] = 1; if (id > chat.last) chat.last = id; saveChat(); } }

  function setStatus(status, agent) {
    chatStatus = status;
    var s = $(".status");
    s.textContent = status === "human" ? (agent || "Someone") + " from the team is here" : "";
    input.placeholder = status === "human" ? "Message " + (agent || "the team") + "…" : "Type your question…";
    $(".foot").textContent = status === "human" ? "You're chatting with a person" : "AI assistant · answers from this business's own information";
  }

  function render(m) {
    if (shown[m.id]) return;
    if (m.sender === "system") add(m.text, "note");
    else if (m.sender === "visitor") add(m.text, "me");
    else add(m.text, "bot", m.sender === "agent" ? m.name : "");
    markShown(m.id);
    if (m.sender === "agent" && !panel.classList.contains("open")) $(".unread").classList.add("on");
  }

  function poll(history) {
    if (!chat) return;
    fetch(base() + "/chats/" + chat.id + "?after=" + (history ? 0 : chat.last) + (history ? "&history=1" : ""), { headers: { "X-Chat-Key": chat.key } })
      .then(function (r) { if (r.status === 404) { chat = null; saveChat(); return null; } return r.ok ? r.json() : null; })
      .then(function (s) {
        if (!s) return;
        s.messages.forEach(render);
        setStatus(s.status, s.agent);
        if (s.status === "closed") { chat = null; saveChat(); setStatus("ai"); }
      })
      .catch(function () {})
      .then(schedule);
  }
  function schedule() {
    clearTimeout(pollTimer);
    if (!chat) return;
    pollTimer = setTimeout(function () { poll(false); }, panel.classList.contains("open") ? 3000 : 10000);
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
      intakeQs = cfg.intake || [];
      if (cfg.booking) { $(".bookbtn").hidden = false; $(".bookbtn").onclick = function () { startBooking(); }; }
    });
  $(".btn").style.background = color;
  $(".head").style.background = color;

  $(".btn").onclick = function () {
    panel.classList.toggle("open");
    $(".unread").classList.remove("on");
    if (panel.classList.contains("open")) {
      if (!greeted) {
        add(panel.dataset.greeting || "Hi! How can I help?", "bot"); greeted = true;
        if (chat) poll(true);  // came back to the site in the same tab: show the conversation so far
      }
      input.focus();
    }
  };
  if (chat) schedule();
  $(".x").onclick = function () { panel.classList.remove("open"); };

  // Lets the page open the chat from its own button: window.AskOwlChat.open()
  window.AskOwlChat = {
    open: function () { if (!panel.classList.contains("open")) $(".btn").onclick(); },
    book: function () { this.open(); startBooking(); },
  };

  var intakeQs = [];  // the business's own questions, asked in the contact form after a handoff

  function intakeField(q) {
    var label = el("label", null, q.label + (q.required ? " *" : ""));
    var input;
    if (q.kind === "long") { input = document.createElement("textarea"); input.maxLength = 1000; }
    else if (q.kind === "choice") {
      input = document.createElement("select");
      input.appendChild(new Option("Choose…", ""));
      (q.options || []).forEach(function (o) { input.appendChild(new Option(o, o)); });
    } else {
      input = document.createElement("input"); input.maxLength = 300;
      input.type = q.kind === "email" ? "email" : q.kind === "phone" ? "tel" : "text";
      if (q.kind === "email") input.autocomplete = "email";
      if (q.kind === "phone") input.autocomplete = "tel";
    }
    input.dataset.q = q.id;
    if (q.required) input.required = true;
    label.appendChild(input);
    return label;
  }

  function askContact(ticketId, key) {
    var f = document.createElement("form");
    f.className = "cform";
    f.setAttribute("novalidate", "");
    f.innerHTML =
      '<p>Leave your email or phone and the team will get back to you.</p>' +
      '<input name="name" placeholder="Your name (optional)" maxlength="100" autocomplete="name" aria-label="Your name">' +
      '<input name="contact" placeholder="Email or phone" maxlength="200" autocomplete="email" aria-label="Email or phone">';
    intakeQs.forEach(function (q) { f.appendChild(intakeField(q)); });
    f.appendChild(el("div", "cerr")).setAttribute("aria-live", "polite");
    var send = el("button", null, "Send my details"); send.type = "submit"; f.appendChild(send);
    f.querySelector("button").style.background = color;
    f.onsubmit = function (e) {
      e.preventDefault();
      var name = f.elements.name.value.trim(), contact = f.elements.contact.value.trim(), err = f.querySelector(".cerr");
      if (contact.length < 3) { err.textContent = "Please enter an email or phone number."; return; }
      var answers = {}, missing = null;
      f.querySelectorAll("[data-q]").forEach(function (i) {
        var v = i.value.trim(); if (v) answers[i.dataset.q] = v; else if (i.required && !missing) missing = i;
      });
      if (missing) { err.textContent = "Please answer: " + missing.parentNode.firstChild.textContent.replace(/ \*$/, ""); missing.focus(); return; }
      f.querySelector("button").disabled = true;
      fetch(api + "/api/public/" + encodeURIComponent(slug) + "/tickets/" + ticketId + "/contact", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ key: key, name: name, contact: contact, answers: answers }),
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

  // ---------- booking: service -> day -> time -> name and contact -> confirmed ----------
  function base() { return api + "/api/public/" + encodeURIComponent(slug); }
  function getJSON(url) { return fetch(url).then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); }); }
  function el(tag, cls, txt) { var d = document.createElement(tag); if (cls) d.className = cls; if (txt != null) d.textContent = txt; return d; }

  function startBooking() {
    var card = el("div", "bk");
    msgs.appendChild(card);
    var state = {};
    function show(nodes) {
      card.innerHTML = "";
      nodes.forEach(function (n) { card.appendChild(n); });
      msgs.scrollTop = msgs.scrollHeight;
    }
    function back(fn) { var b = el("button", "back", "Back"); b.type = "button"; b.onclick = fn; return b; }
    function opt(label, small, fn) {
      var b = el("button", "opt"); b.type = "button";
      b.appendChild(document.createTextNode(label));
      if (small) b.appendChild(el("small", null, small));
      b.onclick = fn; return b;
    }

    function services() {
      show([el("p", null, "Loading…")]);
      getJSON(base() + "/booking").then(function (res) {
        if (!res.ok || !res.j.enabled) { show([el("p", null, "Online booking isn't available right now.")]); return; }
        state.tz = res.j.timezone; state.today = res.j.today;
        var row = el("div", "opts");
        res.j.services.forEach(function (s) {
          row.appendChild(opt(s.name, s.duration_minutes + " min" + (s.price ? ", " + s.price : ""), function () { state.service = s; days(state.today); }));
        });
        show([el("p", null, "What would you like to book?"), row]);
      }).catch(function () { show([el("p", null, "Sorry, I can't connect right now.")]); });
    }

    function days(start) {
      show([el("p", null, "Finding free times…")]);
      getJSON(base() + "/slots?service_id=" + state.service.id + "&start=" + start + "&days=7").then(function (res) {
        if (!res.ok) { show([el("p", null, res.j.detail || "Booking isn't available."), back(services)]); return; }
        state.week = res.j;
        var row = el("div", "opts"), any = false;
        res.j.forEach(function (d) {
          if (!d.slots.length) return;
          any = true;
          row.appendChild(opt(d.label, d.slots.length + " free", function () { times(d); }));
        });
        var last = res.j[res.j.length - 1].date, next = new Date(last + "T12:00:00");
        next.setDate(next.getDate() + 1);
        var later = opt("Later dates", null, function () { days(next.toISOString().slice(0, 10)); });
        show([back(services), el("p", null, state.service.name + ": pick a day" + (any ? "" : ". No free times this week.")), row, later]);
      }).catch(function () { show([el("p", null, "Sorry, I can't connect right now."), back(services)]); });
    }

    function times(day) {
      var row = el("div", "opts");
      day.slots.forEach(function (t) { row.appendChild(opt(t.label, null, function () { state.slot = t; state.day = day; details(); })); });
      show([back(function () { days(state.week[0].date); }), el("p", null, day.label + ": pick a time"), row]);
    }

    function details() {
      var f = el("form"); f.setAttribute("novalidate", "");
      f.style.cssText = "display:flex;flex-direction:column;gap:6px;border:0";
      var name = el("input"); name.placeholder = "Your name"; name.maxLength = 100; name.autocomplete = "name"; name.setAttribute("aria-label", "Your name");
      var contact = el("input"); contact.placeholder = "Email or phone"; contact.maxLength = 200; contact.autocomplete = "email"; contact.setAttribute("aria-label", "Email or phone");
      var err = el("div", "cerr"); err.setAttribute("aria-live", "polite");
      var go = el("button", "go", "Book " + state.day.label + ", " + state.slot.label); go.type = "submit"; go.style.background = color;
      [name, contact, err, go].forEach(function (n) { f.appendChild(n); });
      f.onsubmit = function (e) {
        e.preventDefault();
        if (!name.value.trim()) { err.textContent = "Please enter your name."; return; }
        if (contact.value.trim().length < 3) { err.textContent = "Please enter an email or phone number."; return; }
        go.disabled = true; err.textContent = "";
        fetch(base() + "/appointments", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ service_id: state.service.id, start: state.slot.start, name: name.value.trim(), contact: contact.value.trim() }),
        }).then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
          .then(function (res) {
            if (!res.ok) { err.textContent = res.j.detail || "Sorry, that didn't work."; go.disabled = false; return; }
            card.remove();
            add("You're booked: " + res.j.service + ", " + res.j.when + "." + (res.j.emailed ? " A confirmation is on its way to your email." : ""), "bot");
          })
          .catch(function () { err.textContent = "Sorry, I can't connect right now."; go.disabled = false; });
      };
      show([back(function () { times(state.day); }), el("p", null, state.service.name + ", " + state.day.label + " at " + state.slot.label), f]);
      name.focus();
    }

    services();
  }

  $("form.ask").onsubmit = function (e) {
    e.preventDefault();
    var q = input.value.trim();
    if (!q) return;
    input.value = "";
    add(q, "me");
    var typing = chatStatus === "human" ? null : add("…", "bot");
    var headers = { "Content-Type": "application/json" };
    if (chat) headers["X-Chat-Key"] = chat.key;
    fetch(api + "/api/public/" + encodeURIComponent(slug) + "/ask", {
      method: "POST",
      headers: headers,
      body: JSON.stringify({ question: q, chat_id: chat ? chat.id : null, page: location.href.slice(0, 300) }),
    })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (res) {
        if (res.ok && res.j.chat_key) { chat = { id: res.j.chat_id, key: res.j.chat_key, last: 0 }; shown = {}; saveChat(); }
        if (res.ok) { markShown(res.j.message_id); schedule(); }
        if (res.ok && res.j.human) { if (typing) typing.remove(); return; }  // a person from the team will reply
        if (!typing) typing = add("…", "bot");
        typing.textContent = res.ok ? res.j.answer : (res.j.detail || "Sorry, something went wrong.");
        if (res.ok && res.j.booking) { startBooking(); return; }
        if (res.ok && res.j.handoff) {
          if (res.j.contact_key) askContact(res.j.ticket_id, res.j.contact_key);
          else add("A team member will follow up. Reference #" + res.j.ticket_id, "note");
          add("If someone from the team is available, they can join this chat.", "note");
        }
      })
      .catch(function () { typing.textContent = "Sorry, I can't connect right now. Please try again."; });
  };
})();
