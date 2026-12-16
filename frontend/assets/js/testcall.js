/* Test calls in the browser: the browser plays the phone company. It speaks what the phone line says
   (speech synthesis), listens to you (speech recognition), and sends what you said to the same
   phone-line code a real call uses. Falls back to typing where the browser can't listen. */
(() => {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  const canSpeak = "speechSynthesis" in window;
  const call = {id: null, next: null, started: 0, timer: null, rec: null, ended: true, typing: !SR, gen: 0};

  const els = id => document.getElementById(id);
  const show = (id, on) => els(id).classList.toggle("hidden", !on);

  const isMac = /Mac/.test(navigator.platform || navigator.userAgent);
  const browser = /Edg\//.test(navigator.userAgent) ? "Edge" : /Chrome\//.test(navigator.userAgent) ? "Chrome" : /Safari\//.test(navigator.userAgent) ? "Safari" : "your browser";
  const HELP = {
    blocked: () => `<b>${browser} isn't allowed to use your microphone.</b><ol>
      <li>Click the icon at the left of the web address, set <b>Microphone</b> to <b>Allow</b>, then reload this page.</li>
      ${isMac ? `<li>On your Mac, open <b>System Settings → Privacy &amp; Security → Microphone</b> and switch on <b>${browser === "Safari" ? "Safari" : "Google " + browser}</b>. Quit and reopen ${browser} after.</li>` : ""}
      ${browser === "Safari" && isMac ? `<li>Safari also needs <b>System Settings → Keyboard → Dictation</b> switched on.</li>` : ""}
    </ol>`,
    nomic: () => `<b>No microphone was found.</b> Plug in headphones with a microphone, or check ${isMac ? "<b>System Settings → Sound → Input</b>" : "your sound settings"}.`,
    network: () => `<b>${browser} couldn't reach its speech service.</b> It needs an internet connection, and some networks or browsers (like Brave) block it. You can type instead, or try ${browser === "Safari" ? "Chrome" : "Safari"}.`,
  };
  function help(kind) {
    const box = els("callHelp");
    if (!kind) { box.classList.add("hidden"); box.innerHTML = ""; return; }
    box.innerHTML = HELP[kind]() + `<div class="row"><button class="ghost" type="button" id="micRetry">Try the microphone again</button></div>`;
    box.classList.remove("hidden");
    els("micRetry").onclick = async () => {
      if (await micOk()) {
        help(null); call.typing = false;
        els("callTypeBtn").textContent = "Type instead";
        if (!call.ended && call.next && ["listen", "relay"].includes(call.next.type)) { show("callType", false); listen(); }
      }
    };
  }
  async function micOk() {
    if (!SR) return false;
    if (!navigator.mediaDevices?.getUserMedia) return true;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({audio: true});
      stream.getTracks().forEach(t => t.stop());
      return true;
    } catch (e) {
      help(e.name === "NotFoundError" || e.name === "OverconstrainedError" ? "nomic" : "blocked");
      return false;
    }
  }

  function support() {
    const notes = [];
    if (!SR) notes.push("This browser can't listen, so you'll type what you'd say instead. Chrome, Edge and Safari can listen.");
    if (!canSpeak) notes.push("This browser can't speak, so answers are shown as text.");
    els("callSupport").textContent = notes.join(" ") || "Your browser will ask to use the microphone the first time.";
  }

  function log(who, text) {
    const li = document.createElement("li");
    li.className = who;
    li.innerHTML = who === "event" ? esc(text) : `<span class="who">${who === "you" ? "You" : "AskOwl"}</span>${esc(text)}`;
    els("callLog").appendChild(li);
    els("callLog").scrollTop = els("callLog").scrollHeight;
  }

  function status(text, listening = false) {
    els("callStatus").textContent = text;
    els("callMic").classList.toggle("on", listening);
    els("callHeard").textContent = listening ? (call.typing ? "Type your answer below" : "Listening… speak now") : text;
  }

  // ---- speaking ----
  let voices = [];
  const loadVoices = () => { voices = canSpeak ? speechSynthesis.getVoices() : []; };
  if (canSpeak) { loadVoices(); speechSynthesis.onvoiceschanged = loadVoices; }
  // Browsers don't say which voices are female or male, so go by well-known voice names.
  const FEMALE = /samantha|victoria|karen|moira|tessa|veena|isha|lekha|serena|kate|stephanie|martha|catherine|fiona|allison|ava|susan|zoe|nicky|paulina|monica|marisol|lupe|female|aria|jenny|libby|sonia|natasha|neerja|zira|hazel|heera|google us english|google español/i;
  const MALE = /daniel|alex\b|fred|aaron|arthur|oliver|gordon|lee\b|rishi|tom\b|evan|nathan|ralph|jorge|diego|juan|carlos|male|guy|ryan|william|prabhat|davis|george|ravi|mark/i;
  const NICE = /premium|enhanced|natural|neural|online|google/i;
  function pickVoice(accent = "en-US", gender = "f") {
    const norm = l => (l || "").replace("_", "-").toLowerCase();
    const want = norm(accent), base = want.split("-")[0];
    const same = voices.filter(v => norm(v.lang) === want);
    const pool = same.length ? same : voices.filter(v => norm(v.lang).startsWith(base));
    const byGender = pool.filter(v => (gender === "m" ? MALE : FEMALE).test(v.name) && !(gender === "m" ? FEMALE : MALE).test(v.name));
    const list = byGender.length ? byGender : pool;
    return list.find(v => NICE.test(v.name)) || list[0] || null;
  }
  function speak(text, lang, accent, gender, preview = false) {
    if (!canSpeak || !text) return Promise.resolve();
    const gen = call.gen;
    // One sentence at a time: long utterances get cut off in some browsers.
    const parts = text.match(/[^.!?¿¡]+[.!?]*|[¿¡][^.!?]+[.!?]*/g) || [text];
    return parts.reduce((p, part) => p.then(() => new Promise(done => {
      if (!preview && (gen !== call.gen || call.ended)) return done();
      const u = new SpeechSynthesisUtterance(part.trim());
      const v = pickVoice(accent || (lang === "es" ? "es-US" : "en-US"), gender);
      u.lang = (v && v.lang) || (lang === "es" ? "es-US" : "en-US");
      try { if (v) u.voice = v; } catch { /* keep the browser's default voice */ }
      u.rate = 1.02;
      // Some browsers never report the end (no voices installed): move on after the time it would take.
      const guard = setTimeout(done, 1500 + part.length * 90);
      u.onend = u.onerror = () => { clearTimeout(guard); done(); };
      try { speechSynthesis.speak(u); } catch { clearTimeout(guard); done(); }
    })), Promise.resolve());
  }

  // ---- the call ----
  async function handle(r) {
    const gen = call.gen;
    status("AskOwl is speaking…");
    for (const s of r.say) {
      log("assistant", s.text);
      await speak(s.text, s.lang, s.accent, s.gender);
      if (gen !== call.gen || call.ended) return;
    }
    const n = r.next;
    call.next = n;
    show("callKey2", n.type === "listen" && n.keys);
    if (n.type === "relay") return relayStart(n);
    if (n.type === "listen") return listen();
    if (n.type === "transfer") {
      log("event", `Transferring to ${n.number}. On a real call, that phone rings now and your team picks up.`);
    } else if (n.type === "rejected") {
      log("event", "The phone line declined this call.");
    }
    finish();
  }

  function listen() {
    status("Your turn", true);
    if (call.typing) { show("callType", true); els("callText").focus(); return; }
    const rec = new SR();
    call.rec = rec;
    rec.lang = call.next.lang === "es" ? "es-US" : "en-US";
    rec.interimResults = true;
    rec.maxAlternatives = 1;
    let final = "";
    rec.onresult = e => {
      let interim = "";
      for (const res of e.results) (res.isFinal ? (final = res[0].transcript) : (interim += res[0].transcript));
      els("callHeard").textContent = (final || interim) || "Listening… speak now";
    };
    rec.onerror = e => {
      const kind = {"not-allowed": "blocked", "service-not-allowed": "blocked", "audio-capture": "nomic", network: "network"}[e.error];
      if (kind) {
        call.typing = true;
        els("callTypeBtn").textContent = "Use microphone";
        help(kind);
        log("event", "The microphone isn't working, so type what you'd say for now.");
        listen();
      }
    };
    rec.onend = () => {
      if (call.rec !== rec || call.ended) return;
      call.rec = null;
      if (call.typing) return;
      if (final.trim()) send(final.trim());
      else silence();
    };
    try { rec.start(); } catch { call.typing = true; listen(); }
  }

  // ---- real-time mode: the same live connection a phone company opens (Conversation Relay) ----
  // Each sentence arrives as soon as it's written and is spoken right away; you can talk over it.
  function relayStart(n) {
    const gen = call.gen;
    const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}${n.path}`);
    Object.assign(call, {ws, next: {type: "relay", lang: "en", keys: n.keys}, chain: Promise.resolve(), queued: 0,
      bubble: null, asked: 0, turn: 0, relay: n});
    show("callKey2", n.keys);
    log("event", "Real-time mode: answers are spoken sentence by sentence as they're written.");
    ws.onopen = () => ws.send(JSON.stringify({type: "setup", callSid: call.id, customParameters: {call: n.call, key: n.key}}));
    ws.onmessage = e => {
      if (gen !== call.gen || call.ended) return;
      let m; try { m = JSON.parse(e.data); } catch { return; }
      if (m.type === "language") { call.next.lang = (m.ttsLanguage || "").startsWith("es") ? "es" : "en"; show("callKey2", false); }
      else if (m.type === "text") relayText(m);
      else if (m.type === "end") {
        call.relayEnd = m.handoffData || "";
        try { ws.close(); } catch {}
        call.chain.then(() => { if (gen === call.gen && !call.ended) step({action: n.done, handoff: call.relayEnd}); });
      }
    };
    ws.onclose = () => {
      if (gen !== call.gen || call.ended || call.relayEnd !== undefined) return;
      log("event", "The live connection closed, so the call carries on in the standard way.");
      step({action: n.done, handoff: ""});
    };
  }

  function relayText(m) {
    const text = (m.token || "").trim();
    const lang = (m.lang || "").startsWith("es") ? "es" : call.next.lang;
    if (text) {
      if (call.asked) {  // how long the caller waited for the first words
        log("event", `Reply started in ${((Date.now() - call.asked) / 1000).toFixed(1)} s`);
        call.asked = 0;
      }
      if (!call.bubble) { log("assistant", ""); call.bubble = els("callLog").lastElementChild; }
      call.bubble.append((call.bubble.textContent.endsWith("AskOwl") ? "" : " ") + text);
      els("callLog").scrollTop = els("callLog").scrollHeight;
      const v = call.relay.voices[lang] || {};
      const turn = call.turn;
      call.queued++;
      status("AskOwl is speaking…");
      if (call.typing) show("callType", true);  // you can type over it, like talking over someone
      call.chain = call.chain.then(() => (turn === call.turn ? speak(text, lang, v.accent, v.gender) : null))
        .then(() => { if (turn === call.turn) call.queued--; });
    }
    if (m.last) {
      call.bubble = null;
      const turn = call.turn;
      call.chain.then(() => {
        if (turn === call.turn && !call.ended && !call.queued && call.relayEnd === undefined && !call.rec) listen();
      });
    }
  }

  function relaySend(text, digits) {
    if (call.queued) {  // talking over the assistant: it stops, like on a real call
      if (canSpeak) speechSynthesis.cancel();
      call.turn++; call.chain = Promise.resolve(); call.queued = 0; call.bubble = null;
      call.ws.send(JSON.stringify({type: "interrupt", utteranceUntilInterrupt: "", durationUntilInterruptMs: 0}));
    }
    call.asked = Date.now();
    status("Thinking…");
    show("callType", false);
    call.ws.send(JSON.stringify(digits ? {type: "dtmf", digit: digits} : {type: "prompt", voicePrompt: text, lang: "en-US", last: true}));
  }

  async function silence() {
    // What a real phone line does when it hears nothing: ask again, or say goodbye and hang up.
    const n = call.next;
    if (n.type === "relay") { log("event", "Nothing was heard. Still listening…"); return listen(); }
    if (n.silence) return step({action: n.silence, speech: ""});
    log("event", "Nothing was heard.");
    for (const s of n.fallback || []) { log("assistant", s.text); await speak(s.text, s.lang, s.accent, s.gender); }
    finish();
  }

  async function step({action, speech = "", digits = "", handoff = ""}) {
    show("callType", false); show("callKey2", false);
    status("Thinking…");
    try {
      const r = await api("/api/voice/test/step", {method: "POST", json: {call_id: call.id, action, speech, digits, handoff}});
      if (!call.ended) handle(r);
    } catch (ex) { log("event", ex.message); finish(); }
  }

  function send(text, digits = "") {
    if (call.ended || !call.next) return;
    log("you", digits ? `Pressed ${digits}` : text);
    if (call.next.type === "relay") return relaySend(text, digits);
    step({action: call.next.action, speech: text, digits});
  }

  function tick() {
    const s = Math.floor((Date.now() - call.started) / 1000);
    els("callTime").textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  }

  async function start() {
    help(null);
    if (SR && !call.typing) call.typing = !(await micOk());  // ask for the mic up front, with clear help if it's blocked
    call.gen++;
    Object.assign(call, {ended: false, next: null, started: Date.now(), ws: null, relayEnd: undefined});
    els("callLog").innerHTML = "";
    show("callIdle", false); show("callDone", false); show("callLive", true); show("callType", false);
    els("callTypeBtn").textContent = call.typing ? "Use microphone" : "Type instead";
    els("callTypeBtn").disabled = !SR;
    status("Calling…");
    tick(); call.timer = setInterval(tick, 1000);
    try {
      const r = await api("/api/voice/test/start", {method: "POST"});
      call.id = r.call_id;
      log("event", "Connected. This is a test call: no minutes are used.");
      handle(r);
    } catch (ex) { log("event", ex.message); finish(); }
  }

  async function finish() {
    if (call.ended) return;
    call.ended = true;
    call.gen++;
    clearInterval(call.timer);
    if (call.rec) { const r = call.rec; call.rec = null; try { r.abort(); } catch {} }
    if (call.ws) { try { call.ws.close(); } catch {} call.ws = null; }
    if (canSpeak) speechSynthesis.cancel();
    status("Call ended");
    let summary = "";
    if (call.id) {
      try { summary = (await api("/api/voice/test/end", {method: "POST", json: {call_id: call.id}})).summary; } catch {}
    }
    els("callDoneTime").textContent = els("callTime").textContent;
    els("callSummary").textContent = summary || "The call is saved under Calls with its full transcript.";
    show("callLive", false); show("callDone", true);
    call.id = null;
  }

  els("callStart").onclick = start;
  els("callAgain").onclick = start;
  els("callHang").onclick = () => { log("event", "You hung up."); finish(); };
  els("callKey2").onclick = () => {
    if (call.rec) { const r = call.rec; call.rec = null; try { r.abort(); } catch {} }
    send("", "2");
  };
  els("callTypeBtn").onclick = () => {
    call.typing = !call.typing;
    els("callTypeBtn").textContent = call.typing ? "Use microphone" : "Type instead";
    if (call.rec) { const r = call.rec; call.rec = null; try { r.abort(); } catch {} }
    if (call.next && ["listen", "relay"].includes(call.next.type) && !call.ended && !call.queued) listen();
  };
  els("callType").onsubmit = e => {
    e.preventDefault();
    const t = els("callText").value.trim();
    if (!t) return;
    els("callText").value = "";
    send(t);
  };
  // Leaving the page or logging out ends the call, like putting the phone down.
  window.addEventListener("pagehide", () => { if (!call.ended && call.id) finish(); });
  window.addEventListener("askowl:logout", () => { if (!call.ended) finish(); });
  support();
  window.askowlVoice = {pick: pickVoice, say: (text, accent, gender) => {
    if (!canSpeak) return;
    speechSynthesis.cancel();
    speak(text, (accent || "").startsWith("es") ? "es" : "en", accent, gender, true);
  }};
})();
