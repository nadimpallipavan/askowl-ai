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

  // ---------- words, in English and Spanish ----------
  var WORDS = {
    en: {
      title: "Chat with us", book: "Book a time", ask: "Type your question…", askLabel: "Your question", send: "Send",
      foot: "AI assistant · answers from this business's own information", footHuman: "You're chatting with a person",
      here: "{name} from the team is here", someone: "Someone", messageTo: "Message {name}…", theTeam: "the team",
      hi: "Hi! How can I help?", powered: "Powered by", open: "Open chat", close: "Close", other: "Español", otherLabel: "Cambiar a español",
      leave: "Leave your email or phone and the team will get back to you.", yourNameOpt: "Your name (optional)",
      yourName: "Your name", contact: "Email or phone", sendDetails: "Send my details", choose: "Choose…",
      needContact: "Please enter an email or phone number.", needName: "Please enter your name.", answer: "Please answer: ",
      failed: "Sorry, that didn't work.", offline: "Sorry, I can't connect right now.", offlineAsk: "Sorry, I can't connect right now. Please try again.",
      wrong: "Sorry, something went wrong.", thanks: "Thanks{name}! We'll contact you at {contact}. Reference #{id}",
      typing: "{name} is typing…", rateQ: "How was your chat with {name}?", good: "Good", bad: "Bad",
      rateMore: "Anything to add? (optional)", rateSend: "Send", rateThanks: "Thanks for your feedback!",
      followUp: "A team member will follow up. Reference #{id}", canJoin: "If someone from the team is available, they can join this chat.",
      back: "Back", loading: "Loading…", noBooking: "Online booking isn't available right now.", what: "What would you like to book?",
      finding: "Finding free times…", free: "{n} free", later: "Later dates", pickDay: "{service}: pick a day", noTimes: ". No free times this week.",
      pickTime: "{day}: pick a time", bookIt: "Book {day}, {time}", summary: "{service}, {day} at {time}", min: "min",
      booked: "You're booked: {service}, {when}.", emailed: " A confirmation is on its way to your email.",
      leaveRouted: "In case you need to go, leave your email or phone and they'll reply there.",
      attach: "Send a photo or PDF", tooBig: "Files can be up to 5 MB.", sending: "Sending…", openFile: "Open",
    },
    es: {
      title: "Chatee con nosotros", book: "Hacer una cita", ask: "Escriba su pregunta…", askLabel: "Su pregunta", send: "Enviar",
      foot: "Asistente con IA · responde con la información de este negocio", footHuman: "Está chateando con una persona",
      here: "{name} del equipo está aquí", someone: "Alguien", messageTo: "Mensaje para {name}…", theTeam: "el equipo",
      hi: "¡Hola! ¿En qué le puedo ayudar?", powered: "Con la tecnología de", open: "Abrir el chat", close: "Cerrar", other: "English", otherLabel: "Switch to English",
      leave: "Deje su correo o teléfono y el equipo se comunicará con usted.", yourNameOpt: "Su nombre (opcional)",
      yourName: "Su nombre", contact: "Correo o teléfono", sendDetails: "Enviar mis datos", choose: "Elija…",
      needContact: "Escriba un correo o un número de teléfono.", needName: "Escriba su nombre.", answer: "Por favor responda: ",
      failed: "Lo sentimos, no funcionó.", offline: "Lo sentimos, no me puedo conectar ahora.", offlineAsk: "Lo sentimos, no me puedo conectar ahora. Inténtelo de nuevo.",
      wrong: "Lo sentimos, algo salió mal.", thanks: "¡Gracias{name}! Le contactaremos en {contact}. Referencia #{id}",
      typing: "{name} está escribiendo…", rateQ: "¿Qué tal su chat con {name}?", good: "Bien", bad: "Mal",
      rateMore: "¿Algo más? (opcional)", rateSend: "Enviar", rateThanks: "¡Gracias por su opinión!",
      followUp: "Alguien del equipo le dará seguimiento. Referencia #{id}", canJoin: "Si alguien del equipo está disponible, puede unirse a este chat.",
      back: "Atrás", loading: "Cargando…", noBooking: "Las citas en línea no están disponibles ahora.", what: "¿Qué le gustaría reservar?",
      finding: "Buscando horarios libres…", free: "{n} libres", later: "Más fechas", pickDay: "{service}: elija un día", noTimes: ". No hay horarios libres esta semana.",
      pickTime: "{day}: elija una hora", bookIt: "Reservar {day}, {time}", summary: "{service}, {day} a las {time}", min: "min",
      booked: "Su cita está confirmada: {service}, {when}.", emailed: " Le enviamos la confirmación por correo.",
      leaveRouted: "Por si tiene que irse, deje su correo o teléfono y le responderán allí.",
      attach: "Enviar una foto o PDF", tooBig: "Los archivos pueden tener hasta 5 MB.", sending: "Enviando…", openFile: "Abrir",
    },
  };
  var langKey = "askowl-lang-" + slug, lang = "en", langs = ["en"];
  try { lang = localStorage.getItem(langKey) || ""; } catch (e) { lang = ""; }
  if (!lang) lang = /^es\b/i.test(navigator.language || "") ? "es" : "en";
  function T(key, vars) {
    var text = (WORDS[lang] || WORDS.en)[key] || WORDS.en[key] || key;
    Object.keys(vars || {}).forEach(function (k) { text = text.split("{" + k + "}").join(vars[k]); });
    return text;
  }
  function q(sep) { return (sep || "?") + "lang=" + lang; }

  root.innerHTML =
    '<style>' +
    '*{box-sizing:border-box;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}' +
    '.btn{position:relative;width:58px;height:58px;border-radius:50%;border:0;color:#fff;cursor:pointer;box-shadow:0 10px 30px rgba(0,0,0,.25);display:grid;place-items:center;transition:transform .15s}.btn:hover{transform:scale(1.05)}' +
    '.panel{display:none;position:absolute;right:0;bottom:70px;width:340px;max-width:calc(100vw - 40px);height:540px;max-height:calc(100vh - 110px);background:#fff;border-radius:20px;box-shadow:0 24px 60px rgba(0,0,0,.28),0 0 0 1px rgba(0,0,0,.04);overflow:hidden;flex-direction:column}' +
    '.panel.open{display:flex}' +
    '.head{padding:14px 14px 14px 16px;color:#fff;font-weight:650;font-size:15.5px;display:flex;justify-content:space-between;align-items:center;gap:10px;background-image:linear-gradient(135deg,rgba(255,255,255,.16),rgba(0,0,0,.08))}.head>span{display:flex;align-items:center;gap:10px;min-width:0}.hlogo{width:36px;height:36px;flex:none;border-radius:10px;background:#fff;object-fit:contain;padding:3px;box-shadow:0 1px 4px rgba(0,0,0,.15)}.hlogo[hidden]{display:none}.tt{display:flex;flex-direction:column;min-width:0}.title{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}' +
    '.x{background:none;border:0;color:#fff;font-size:20px;cursor:pointer}' +
    '.msgs{flex:1;overflow-y:auto;padding:14px;background:#f7f7f9;display:flex;flex-direction:column;gap:8px}' +
    '.m{max-width:85%;padding:9px 13px;border-radius:16px;font-size:14px;line-height:1.45;white-space:pre-wrap;word-wrap:break-word}' +
    '.bot{background:#fff;border:1px solid #e6e6ea;align-self:flex-start;color:#1b1b1f}' +
    '.me{align-self:flex-end;color:#fff}' +
    '.note{font-size:12px;color:#6b6b76;align-self:flex-start}' +
    'form{display:flex;border-top:1px solid #e6e6ea}' +
    'input{flex:1;border:0;padding:12px 14px;font-size:14px;outline:none}' +
    'button.send{border:0;background:none;padding:0 14px;font-weight:600;cursor:pointer}' +
    '.foot{font-size:11px;color:#9a9aa5;text-align:center;padding:6px 10px 0;background:#fff}' +
    '.brand{display:flex;align-items:center;justify-content:center;gap:5px;font-size:11.5px;color:#6b6b76;padding:3px 0 9px;background:#fff;text-decoration:none}.brand b{color:#1b1b1f;font-weight:650}.brand svg{flex:none}.brand:hover b{text-decoration:underline}.brand[hidden]{display:none}' +
    // Phones: the chat fills the screen like an app (no page peeking out), big enough to type without zooming
    '@media (max-width:480px){.panel{position:fixed;left:0;right:0;top:0;bottom:0;width:100%;max-width:none;height:100%;max-height:none;border-radius:0}' +
    '.head{padding-top:max(14px,env(safe-area-inset-top))}.bookbtn,.langbtn{white-space:nowrap}.lnk{color:inherit;text-decoration:underline;font-weight:600;word-break:break-all}.bookbtn{padding:6px 10px}' +
    '.title{font-size:16px}input,textarea,select{font-size:16px!important}.brand{padding-bottom:max(9px,env(safe-area-inset-bottom))}' +
    '.btn.away{display:none}}' +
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
    '.bookbtn{white-space:nowrap;flex:none;background:rgba(255,255,255,.18);border:0;color:#fff;border-radius:8px;padding:5px 10px;font-size:13px;font-weight:600;cursor:pointer;margin-left:auto;margin-right:8px}' +
    '.typing{font-size:12px;color:#6b6b76;align-self:flex-start;font-style:italic}' +
    '.rate{align-self:stretch;background:#fff;border:1px solid #e6e6ea;border-radius:12px;padding:10px;display:flex;flex-direction:column;gap:8px;font-size:14px;color:#1b1b1f}' +
    '.rate p{margin:0}.rate .row{display:flex;gap:8px}' +
    '.rate .r{flex:1;border:1px solid #d9d9e0;background:#fff;border-radius:8px;padding:8px;font-size:14px;cursor:pointer;color:#1b1b1f}' +
    '.rate .r.on{border-color:currentColor;font-weight:600}' +
    '.rate textarea{border:1px solid #d9d9e0;border-radius:8px;padding:8px 10px;font-size:14px;font-family:inherit;resize:vertical;min-height:48px}' +
    '.rate .go{border:0;border-radius:8px;padding:9px;color:#fff;font-weight:600;cursor:pointer;font-size:14px}' +
    'button.clip{border:0;background:none;padding:0 4px 0 12px;cursor:pointer;color:#6b6b76;display:flex;align-items:center}button.clip:hover{color:#1b1b1f}button.clip[hidden]{display:none}' +
    '.m .pic{display:block;max-width:220px;max-height:220px;border-radius:8px;margin:2px 0}' +
    '.m .doc{display:inline-flex;align-items:center;gap:6px;color:inherit;font-weight:600;text-decoration:underline}' +
    '.m .cap{display:block;margin-top:4px}' +
    '.langbtn{background:none;border:1px solid rgba(255,255,255,.55);color:#fff;border-radius:8px;padding:4px 8px;font-size:12px;font-weight:600;cursor:pointer;margin-right:6px}' +
    '.bookbtn+.langbtn{margin-left:0}.head>span+.langbtn{margin-left:auto}' +
    '</style>' +
    '<div class="panel" role="dialog" aria-label="Chat">' +
    '  <div class="head"><span><img class="hlogo" alt="" hidden><span class="tt"><span class="title">Chat with us</span><span class="status"></span></span></span><button class="bookbtn" type="button" hidden>Book a time</button><button class="langbtn" type="button" hidden></button><button class="x" aria-label="Close">×</button></div>' +
    '  <div class="msgs" aria-live="polite"></div>' +
    '  <form class="ask"><button class="clip" type="button" hidden><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21.4 11.1l-9.2 9.2a6 6 0 01-8.5-8.5l9.2-9.2a4 4 0 015.7 5.7l-9.2 9.2a2 2 0 01-2.8-2.8l8.5-8.5"/></svg></button><input class="q" placeholder="Type your question…" aria-label="Your question" maxlength="1000"><button class="send" type="submit">Send</button><input class="pick" type="file" accept="image/jpeg,image/png,image/gif,image/webp,application/pdf" hidden></form>' +
    '  <div class="foot">AI assistant · answers from this business\'s own information</div>' +
    '  <a class="brand" target="_blank" rel="noopener" hidden><svg width="13" height="13" viewBox="0 0 24 24" aria-hidden="true"><path fill="#f0b96b" d="M13 2 4 14h7l-1 8 9-12h-7z"/></svg><span class="pw">Powered by</span> <b>AskOwl AI</b></a>' +
    '</div>' +
    '<button class="btn" aria-label="Open chat"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a8.5 8.5 0 0 1-12.3 7.6L3 21l1.4-5.4A8.5 8.5 0 1 1 21 12z"/></svg><span class="unread" aria-hidden="true"></span></button>';

  var $ = function (s) { return root.querySelector(s); };
  var panel = $(".panel"), msgs = $(".msgs"), input = $("input.q"), color = "#4f46e5", greeted = false, greetingEl = null;
  var officeNote = "", closedEl = null;  // "We're closed right now..." outside office hours

  function words() {  // the fixed words on screen, in the current language
    root.host.lang = lang;
    $(".bookbtn").textContent = T("book");
    $(".send").textContent = T("send");
    $(".x").setAttribute("aria-label", T("close"));
    $(".btn").setAttribute("aria-label", T("open"));
    input.setAttribute("aria-label", T("askLabel"));
    $(".clip").setAttribute("aria-label", T("attach")); $(".clip").title = T("attach");
    $(".pw").textContent = T("powered");
    $(".langbtn").textContent = T("other");
    $(".langbtn").setAttribute("aria-label", T("otherLabel"));
    $(".langbtn").setAttribute("lang", lang === "es" ? "en" : "es");
    setStatus(chatStatus, agentName);
  }

  function add(text, who, name) {
    var d = document.createElement("div");
    d.className = who === "me" ? "m me" : who === "note" ? "note" : "m bot" + (name ? " person" : "");
    if (who === "me") d.style.background = color;
    d.dir = "auto";  // Arabic, Hebrew… read right to left
    if (name) { var n = document.createElement("span"); n.className = "who"; n.textContent = name; d.appendChild(n); }
    if (who === "me") d.appendChild(document.createTextNode(text));
    else linkify(d, text);
    msgs.appendChild(d);
    msgs.scrollTop = msgs.scrollHeight;
    return d;
  }

  // Web addresses in replies become links (built as elements, never as HTML, and only http/https).
  function linkify(d, text) {
    var re = /https?:\/\/[^\s<>"']+/g, last = 0, m;
    text = String(text == null ? "" : text);
    while ((m = re.exec(text))) {
      var url = m[0].replace(/[.,;:!?)\]]+$/, "");
      if (m.index > last) d.appendChild(document.createTextNode(text.slice(last, m.index)));
      var a = document.createElement("a");
      a.href = url; a.target = "_blank"; a.rel = "noopener noreferrer"; a.className = "lnk";
      a.textContent = url.replace(/^https?:\/\//, "").replace(/\/$/, "");
      d.appendChild(a);
      last = m.index + url.length;
    }
    if (last < text.length) d.appendChild(document.createTextNode(text.slice(last)));
  }

  // ---------- live chat: one conversation per visitor, kept while they browse the site ----------
  // The team can join from the dashboard; the widget checks for their replies every few seconds.
  var storeKey = "askowl-chat-" + slug, chat = null, shown = {}, pollTimer = null, chatStatus = "ai", agentName = "";
  try { chat = JSON.parse(sessionStorage.getItem(storeKey) || "null"); } catch (e) { chat = null; }
  // The same browser keeps the same visitor id, so the team can see a returning customer.
  var visitorId = "";
  try {
    visitorId = localStorage.getItem("askowl-vid") || "";
    if (!visitorId) { visitorId = "v" + Math.random().toString(36).slice(2, 12) + Date.now().toString(36); localStorage.setItem("askowl-vid", visitorId); }
  } catch (e) {}
  var visitorTz = "";
  try { visitorTz = Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch (e) {}
  function saveChat() { $(".clip").hidden = !chat; try { chat ? sessionStorage.setItem(storeKey, JSON.stringify(chat)) : sessionStorage.removeItem(storeKey); } catch (e) {} }
  function markShown(id) { if (id) { shown[id] = 1; if (id > chat.last) chat.last = id; saveChat(); } }

  function setStatus(status, agent) {
    chatStatus = status; agentName = agent || "";
    var s = $(".status");
    s.textContent = status === "human" ? T("here", { name: agent || T("someone") }) : "";
    input.placeholder = status === "human" ? T("messageTo", { name: agent || T("theTeam") }) : T("ask");
    $(".foot").textContent = status === "human" ? T("footHuman") : T("foot");
  }

  function addFile(f, text, who, name) {  // a photo shows small; a PDF is a link
    var d = add("", who, name);
    var a = document.createElement("a"); a.href = f.url; a.target = "_blank"; a.rel = "noopener noreferrer";
    if (f.image) { var img = document.createElement("img"); img.className = "pic"; img.onload = function () { msgs.scrollTop = msgs.scrollHeight; }; img.src = f.url; img.alt = f.name; a.appendChild(img); }
    else { a.className = "doc"; a.textContent = "📄 " + f.name; }
    d.appendChild(a);
    var label = (f.image ? "📷 " : "📄 ") + f.name;
    if (text && text !== label) d.appendChild(el("span", "cap", text));
    msgs.scrollTop = msgs.scrollHeight;
    return d;
  }

  function render(m) {
    if (shown[m.id]) return;
    if (m.file) addFile(m.file, m.text, m.sender === "visitor" ? "me" : "bot", m.sender === "agent" ? m.name : "");
    else if (m.sender === "system") add(m.text, "note");
    else if (m.sender === "visitor") add(m.text, "me");
    else add(m.text, "bot", m.sender === "agent" ? m.name : "");
    markShown(m.id);
    if (m.sender === "agent" && !panel.classList.contains("open")) $(".unread").classList.add("on");
  }

  // "Sam is typing…" while the person in the chat writes.
  var typingEl = null;
  function showTyping(name) {
    if (!name) { if (typingEl) { typingEl.remove(); typingEl = null; } return; }
    if (!typingEl) { typingEl = document.createElement("div"); typingEl.className = "typing"; }
    typingEl.textContent = T("typing", { name: name });
    msgs.appendChild(typingEl);  // always last
    msgs.scrollTop = msgs.scrollHeight;
  }

  // Tell the person in the chat that the customer is typing (at most every 3 seconds).
  var lastTypingPing = 0;
  input.addEventListener("input", function () {
    if (!chat || chatStatus !== "human" || Date.now() - lastTypingPing < 3000) return;
    lastTypingPing = Date.now();
    fetch(base() + "/chats/" + chat.id + "/typing", { method: "POST", headers: { "X-Chat-Key": chat.key } }).catch(function () {});
  });

  // After a person from the team helped: "How was your chat with Sam?" Good / Bad, with an optional comment.
  var rated = {};
  function askRating(id, key, name) {
    if (rated[id]) return;
    rated[id] = 1;
    var card = el("div", "rate"), pick = 0;
    card.appendChild(el("p", null, T("rateQ", { name: name })));
    var row = el("div", "row"), good = el("button", "r", "👍 " + T("good")), bad = el("button", "r", "👎 " + T("bad"));
    good.type = bad.type = "button";
    var more = document.createElement("textarea"); more.maxLength = 500; more.placeholder = T("rateMore"); more.hidden = true;
    var go = el("button", "go", T("rateSend")); go.type = "button"; go.style.background = color; go.hidden = true;
    function choose(v) {
      pick = v; good.classList.toggle("on", v > 0); bad.classList.toggle("on", v < 0);
      more.hidden = go.hidden = false; more.focus();
    }
    good.onclick = function () { choose(1); }; bad.onclick = function () { choose(-1); };
    go.onclick = function () {
      go.disabled = true;
      fetch(base() + "/chats/" + id + "/rate", {
        method: "POST", headers: { "Content-Type": "application/json", "X-Chat-Key": key },
        body: JSON.stringify({ rating: pick, comment: more.value.trim() }),
      }).catch(function () {}).then(function () { card.replaceWith(el("div", "note", T("rateThanks"))); });
    };
    row.appendChild(good); row.appendChild(bad);
    card.appendChild(row); card.appendChild(more); card.appendChild(go);
    msgs.appendChild(card); msgs.scrollTop = msgs.scrollHeight;
  }

  function poll(history) {
    if (!chat) return;
    fetch(base() + "/chats/" + chat.id + "?after=" + (history ? 0 : chat.last) + (history ? "&history=1" : "") +
      "&page=" + encodeURIComponent(location.href.slice(0, 300)), { headers: { "X-Chat-Key": chat.key } })
      .then(function (r) { if (r.status === 404) { chat = null; saveChat(); return null; } return r.ok ? r.json() : null; })
      .then(function (s) {
        if (!s) return;
        s.messages.forEach(render);
        showTyping(s.agent_typing ? s.agent : "");
        if (s.status === "closed" && s.can_rate) askRating(chat.id, chat.key, agentName || T("theTeam"));
        setStatus(s.status, s.agent);
        if (s.status === "closed") { chat = null; saveChat(); setStatus("ai"); showTyping(""); }
      })
      .catch(function () {})
      .then(schedule);
  }
  function schedule() {
    clearTimeout(pollTimer);
    if (!chat) return;
    pollTimer = setTimeout(function () { poll(false); }, panel.classList.contains("open") ? 3000 : 10000);
  }

  function loadConfig() {
    return fetch(api + "/api/public/" + encodeURIComponent(slug) + "/config" + q())
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (cfg) {
        if (!cfg) return;
        color = cfg.color || color;
        langs = cfg.languages || ["en"];
        lang = cfg.lang || "en";  // the business may not offer the language the browser asked for
        $(".btn").style.background = color;
        $(".head").style.background = color;
        $(".send").style.color = color;
        $(".title").textContent = cfg.name;
        panel.dataset.greeting = cfg.greeting;
        if (greetingEl && greetingEl.parentNode) greetingEl.textContent = cfg.greeting;
        intakeQs = cfg.intake || [];
        officeNote = (cfg.office && !cfg.office.open && cfg.office.message) || "";
        if (closedEl && closedEl.parentNode) closedEl.textContent = officeNote;
        $(".langbtn").hidden = langs.length < 2;
        $(".hlogo").onerror = function () { this.hidden = true; };
        if (cfg.logo) { $(".hlogo").src = cfg.logo; $(".hlogo").alt = cfg.name; $(".hlogo").hidden = false; } else { $(".hlogo").hidden = true; }
        if (cfg.branding && cfg.brand_url) { $(".brand").href = cfg.brand_url; $(".brand").hidden = false; }
        if (cfg.booking) { $(".bookbtn").hidden = false; $(".bookbtn").onclick = function () { startBooking(); }; }
        words();
      });
  }
  function setLang(next, remember) {
    if (next === lang || langs.indexOf(next) < 0) return;
    lang = next;
    if (remember) { try { localStorage.setItem(langKey, lang); } catch (e) {} }
    words();
    loadConfig();
  }
  $(".langbtn").onclick = function () { setLang(lang === "es" ? "en" : "es", true); input.focus(); };
  words();
  loadConfig();
  $(".clip").hidden = !chat;
  $(".btn").style.background = color;
  $(".head").style.background = color;

  $(".btn").onclick = function () {
    panel.classList.toggle("open");
    $(".btn").classList.toggle("away", panel.classList.contains("open"));
    $(".unread").classList.remove("on");
    if (panel.classList.contains("open")) {
      if (!greeted) {
        greetingEl = add(panel.dataset.greeting || T("hi"), "bot"); greeted = true;
        if (officeNote) closedEl = add(officeNote, "note");
        if (chat) poll(true);  // came back to the site in the same tab: show the conversation so far
      }
      input.focus();
    }
  };
  if (chat) schedule();
  $(".x").onclick = function () { panel.classList.remove("open"); $(".btn").classList.remove("away"); };

  // Lets the page open the chat from its own button: window.AskOwlChat.open()
  window.AskOwlChat = {
    open: function () { if (!panel.classList.contains("open")) $(".btn").onclick(); },
    book: function () { this.open(); startBooking(); },
  };

  var intakeQs = [];  // the business's own questions, asked in the contact form after a handoff

  function intakeField(q) {
    var label = el("label", null, q.label + (q.required ? " *" : ""));
    label.dataset.label = q.label;
    var input;
    if (q.kind === "long") { input = document.createElement("textarea"); input.maxLength = 1000; }
    else if (q.kind === "choice") {
      input = document.createElement("select");
      input.appendChild(new Option(T("choose"), ""));
      (q.options || []).forEach(function (o, i) { input.appendChild(new Option((q.option_labels || [])[i] || o, o)); });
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

  function askContact(ticketId, key, routed) {
    var f = document.createElement("form");
    f.className = "cform";
    f.setAttribute("novalidate", "");
    f.innerHTML =
      '<p></p><input name="name" maxlength="100" autocomplete="name"><input name="contact" maxlength="200" autocomplete="email">';
    f.querySelector("p").textContent = T(routed ? "leaveRouted" : "leave");
    f.elements.name.placeholder = T("yourNameOpt"); f.elements.name.setAttribute("aria-label", T("yourName"));
    f.elements.contact.placeholder = T("contact"); f.elements.contact.setAttribute("aria-label", T("contact"));
    intakeQs.forEach(function (q) { f.appendChild(intakeField(q)); });
    f.appendChild(el("div", "cerr")).setAttribute("aria-live", "polite");
    var send = el("button", null, T("sendDetails")); send.type = "submit"; f.appendChild(send);
    f.querySelector("button").style.background = color;
    f.onsubmit = function (e) {
      e.preventDefault();
      var name = f.elements.name.value.trim(), contact = f.elements.contact.value.trim(), err = f.querySelector(".cerr");
      if (contact.length < 3) { err.textContent = T("needContact"); return; }
      var answers = {}, missing = null;
      f.querySelectorAll("[data-q]").forEach(function (i) {
        var v = i.value.trim(); if (v) answers[i.dataset.q] = v; else if (i.required && !missing) missing = i;
      });
      if (missing) { err.textContent = T("answer") + missing.parentNode.dataset.label; missing.focus(); return; }
      f.querySelector("button").disabled = true;
      fetch(api + "/api/public/" + encodeURIComponent(slug) + "/tickets/" + ticketId + "/contact" + q(), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ key: key, name: name, contact: contact, answers: answers }),
      })
        .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
        .then(function (res) {
          if (!res.ok) { err.textContent = res.j.detail || T("failed"); f.querySelector("button").disabled = false; return; }
          f.remove();
          add(T("thanks", { name: name ? ", " + name : "", contact: contact, id: ticketId }), "note");
        })
        .catch(function () { err.textContent = T("offline"); f.querySelector("button").disabled = false; });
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
    function back(fn) { var b = el("button", "back", T("back")); b.type = "button"; b.onclick = fn; return b; }
    function opt(label, small, fn) {
      var b = el("button", "opt"); b.type = "button";
      b.appendChild(document.createTextNode(label));
      if (small) b.appendChild(el("small", null, small));
      b.onclick = fn; return b;
    }

    function services() {
      show([el("p", null, T("loading"))]);
      getJSON(base() + "/booking" + q()).then(function (res) {
        if (!res.ok || !res.j.enabled) { show([el("p", null, T("noBooking"))]); return; }
        state.tz = res.j.timezone; state.today = res.j.today;
        var row = el("div", "opts");
        res.j.services.forEach(function (s) {
          row.appendChild(opt(s.name, s.duration_minutes + " " + T("min") + (s.price ? ", " + s.price : ""), function () { state.service = s; days(state.today); }));
        });
        show([el("p", null, T("what")), row]);
      }).catch(function () { show([el("p", null, T("offline"))]); });
    }

    function days(start) {
      show([el("p", null, T("finding"))]);
      getJSON(base() + "/slots?service_id=" + state.service.id + "&start=" + start + "&days=7" + q("&")).then(function (res) {
        if (!res.ok) { show([el("p", null, res.j.detail || T("noBooking")), back(services)]); return; }
        state.week = res.j;
        var row = el("div", "opts"), any = false;
        res.j.forEach(function (d) {
          if (!d.slots.length) return;
          any = true;
          row.appendChild(opt(d.label, T("free", { n: d.slots.length }), function () { times(d); }));
        });
        var last = res.j[res.j.length - 1].date, next = new Date(last + "T12:00:00");
        next.setDate(next.getDate() + 1);
        var later = opt(T("later"), null, function () { days(next.toISOString().slice(0, 10)); });
        show([back(services), el("p", null, T("pickDay", { service: state.service.name }) + (any ? "" : T("noTimes"))), row, later]);
      }).catch(function () { show([el("p", null, T("offline")), back(services)]); });
    }

    function times(day) {
      var row = el("div", "opts");
      day.slots.forEach(function (t) { row.appendChild(opt(t.label, null, function () { state.slot = t; state.day = day; details(); })); });
      show([back(function () { days(state.week[0].date); }), el("p", null, T("pickTime", { day: day.label })), row]);
    }

    function details() {
      var f = el("form"); f.setAttribute("novalidate", "");
      f.style.cssText = "display:flex;flex-direction:column;gap:6px;border:0";
      var name = el("input"); name.placeholder = T("yourName"); name.maxLength = 100; name.autocomplete = "name"; name.setAttribute("aria-label", T("yourName"));
      var contact = el("input"); contact.placeholder = T("contact"); contact.maxLength = 200; contact.autocomplete = "email"; contact.setAttribute("aria-label", T("contact"));
      var err = el("div", "cerr"); err.setAttribute("aria-live", "polite");
      var go = el("button", "go", T("bookIt", { day: state.day.label, time: state.slot.label })); go.type = "submit"; go.style.background = color;
      [name, contact, err, go].forEach(function (n) { f.appendChild(n); });
      f.onsubmit = function (e) {
        e.preventDefault();
        if (!name.value.trim()) { err.textContent = T("needName"); return; }
        if (contact.value.trim().length < 3) { err.textContent = T("needContact"); return; }
        go.disabled = true; err.textContent = "";
        fetch(base() + "/appointments", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ service_id: state.service.id, start: state.slot.start, name: name.value.trim(), contact: contact.value.trim(), lang: lang }),
        }).then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
          .then(function (res) {
            if (!res.ok) { err.textContent = res.j.detail || T("failed"); go.disabled = false; return; }
            card.remove();
            add(T("booked", { service: res.j.service, when: res.j.when }) + (res.j.emailed ? T("emailed") : ""), "bot");
          })
          .catch(function () { err.textContent = T("offline"); go.disabled = false; });
      };
      show([back(function () { times(state.day); }), el("p", null, T("summary", { service: state.service.name, day: state.day.label, time: state.slot.label })), f]);
      name.focus();
    }

    services();
  }

  $(".clip").onclick = function () { $(".pick").click(); };
  $(".pick").onchange = function () {
    var file = this.files && this.files[0];
    this.value = "";
    if (!file || !chat) return;
    if (file.size > 5 * 1024 * 1024) { add(T("tooBig"), "note"); return; }
    var wait = add(T("sending"), "note");
    var data = new FormData(); data.append("file", file, file.name);
    fetch(base() + "/chats/" + chat.id + "/files", { method: "POST", headers: { "X-Chat-Key": chat.key }, body: data })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (res) {
        wait.remove();
        if (!res.ok) { add(res.j.detail || T("failed"), "note"); return; }
        addFile(res.j.file, "", "me");
        markShown(res.j.message_id);
        if (res.j.answer) { add(res.j.answer, "bot"); markShown(res.j.reply_id); }
        schedule();
      })
      .catch(function () { wait.remove(); add(T("offline"), "note"); });
  };

  $("form.ask").onsubmit = function (e) {
    e.preventDefault();
    var text = input.value.trim();
    if (!text) return;
    input.value = "";
    add(text, "me");
    var typing = chatStatus === "human" ? null : add("…", "bot");
    var headers = { "Content-Type": "application/json" };
    if (chat) headers["X-Chat-Key"] = chat.key;
    fetch(api + "/api/public/" + encodeURIComponent(slug) + "/ask", {
      method: "POST",
      headers: headers,
      body: JSON.stringify({ question: text, chat_id: chat ? chat.id : null, page: location.href.slice(0, 300), lang: lang,
        visitor_id: visitorId, tz: visitorTz }),
    })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (res) {
        if (res.ok && res.j.chat_key) { chat = { id: res.j.chat_id, key: res.j.chat_key, last: 0 }; shown = {}; saveChat(); }
        if (res.ok) { markShown(res.j.message_id); schedule(); }
        if (res.ok && res.j.lang && res.j.lang !== lang) setLang(res.j.lang, false);  // they wrote in the other language
        if (res.ok && res.j.human) { if (typing) typing.remove(); return; }  // a person from the team will reply
        if (!typing) typing = add("…", "bot");
        typing.textContent = "";
        linkify(typing, res.ok ? res.j.answer : (res.j.detail || T("wrong")));
        if (res.ok && res.j.booking) { startBooking(); return; }
        if (res.ok && res.j.handoff) {
          var coming = !!res.j.routed_person;  // a named person was given the chat
          if (res.j.contact_key) askContact(res.j.ticket_id, res.j.contact_key, coming);
          else add(T("followUp", { id: res.j.ticket_id }), "note");
          if (res.j.after_hours) add(res.j.after_hours, "note");
          else if (!res.j.routing) add(T("canJoin"), "note");
        }
      })
      .catch(function () { if (typing) typing.textContent = T("offlineAsk"); });
  };
})();
