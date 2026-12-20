/* Homepage: forward old dashboard links, the dot field, the product rail, the example call,
   the monthly/yearly prices, and the live chat if a demo business is set. */
(function () {
  // Before v0.12 the dashboard lived at "/". Links in older invite and reset emails still point here.
  var h = location.hash;
  var views = /^#(overview|insights|research|knowledge|playground|tickets|appointments|evals|install|invoices|team|settings|account|signup|billing)$/;
  if (/^#(invite|reset)=[A-Za-z0-9_-]+$/.test(h) || views.test(h)) {
    location.replace("/app/" + h);
    return;
  }

  // Already logged in on this browser: offer the dashboard instead of "Log in".
  try {
    if (localStorage.getItem("askowl_session")) {
      var login = document.getElementById("loginLink");
      if (login) login.textContent = "Open dashboard";
    }
  } catch (e) { /* storage blocked: keep "Log in" */ }

  // A hairline under the header once the page scrolls.
  var top = document.querySelector(".top");
  if (top) {
    var onScroll = function () { top.classList.toggle("scrolled", window.scrollY > 8); };
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
  }

  var still = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // The example call plays in once, when it scrolls into view (skipped with reduced motion).
  var log = document.getElementById("log");
  if (log && !still && "IntersectionObserver" in window) {
    document.documentElement.classList.add("js-play");
    var seen = new IntersectionObserver(function (entries) {
      if (!entries[0].isIntersecting) return;
      seen.disconnect();
      var items = log.children;
      for (var i = 0; i < items.length; i++) {
        (function (el, n) { setTimeout(function () { el.classList.add("in"); }, 300 + n * 850); })(items[i], i);
      }
    }, { threshold: 0.35 });
    seen.observe(log);
  }

  // The side rail beside phone, chat and booking follows the section being read.
  var rail = document.querySelector(".rail");
  if (rail && "IntersectionObserver" in window) {
    var links = rail.querySelectorAll("a");
    var spy = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (!en.isIntersecting) return;
        links.forEach(function (a) { a.classList.toggle("on", a.getAttribute("href") === "#" + en.target.id); });
      });
    }, { rootMargin: "-45% 0px -45% 0px" });
    document.querySelectorAll(".step").forEach(function (s) { spy.observe(s); });
  }

  // The dot field: a sphere of points that ripples like a voice on a call.
  function field(canvas, opts) {
    var ctx = canvas.getContext("2d");
    if (!ctx) return;
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    var pts = [], w = 0, h = 0, R = 0, cx = 0, cy = 0, running = false, t0 = performance.now();
    var dotRgb = "200,236,216", accentRgb = "212,160,63";
    function build() {
      var cs = getComputedStyle(document.documentElement);
      dotRgb = (cs.getPropertyValue("--dot-rgb") || dotRgb).trim() || dotRgb;
      accentRgb = (cs.getPropertyValue("--accent-rgb") || accentRgb).trim() || accentRgb;
      var rect = canvas.getBoundingClientRect();
      w = rect.width; h = rect.height;
      canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      var narrow = w < 760;
      R = opts.size(w, h, narrow);
      cx = opts.x(w, narrow); cy = opts.y(h, narrow);
      var n = narrow ? 1400 : 3000;
      narrowDot = narrow;
      pts = [];
      var g = Math.PI * (3 - Math.sqrt(5));
      for (var i = 0; i < n; i++) {
        var y = 1 - (i / (n - 1)) * 2, r = Math.sqrt(1 - y * y), th = g * i;
        var j = 1 + (Math.random() - 0.5) * 0.05;
        pts.push([Math.cos(th) * r * j, y * j, Math.sin(th) * r * j, Math.random()]);
      }
    }
    function voice(t) {
      // Bursts like speech: a few slow sines multiplied together, never fully silent.
      var a = Math.max(0, Math.sin(t * 0.9) * 0.6 + Math.sin(t * 2.3 + 1) * 0.4);
      return 0.45 + 0.55 * a * (0.6 + 0.4 * Math.sin(t * 5.1));
    }
    function draw(now) {
      var t = (now - t0) / 1000;
      ctx.clearRect(0, 0, w, h);
      var rot = t * 0.12, cr = Math.cos(rot), sr = Math.sin(rot), tilt = 0.32, ct = Math.cos(tilt), st = Math.sin(tilt);
      var amp = voice(t) * opts.amp;
      for (var i = 0; i < pts.length; i++) {
        var p = pts[i];
        var x = p[0] * cr - p[2] * sr, z = p[0] * sr + p[2] * cr, y = p[1];
        var y2 = y * ct - z * st, z2 = y * st + z * ct;
        // A ripple travels from the bottom pole to the top, like sound leaving a speaker.
        var wave = Math.sin(y * 7 - t * 2.6 + p[3] * 0.5);
        var d = 1 + amp * wave * (0.55 + 0.45 * Math.cos(y * 1.6));
        var depth = (z2 + 1.6) / 2.6;
        var sx = cx + x * R * d, sy = cy + y2 * R * d;
        var v = amp / opts.amp;                       // 0.25 to 1: how loud the voice is now
        var band = Math.max(0, wave);
        band = band * band * band;                    // narrow bright bands
        var glow = 0.55 + 1.1 * band * v;
        var a = (0.12 + 0.88 * depth * depth) * glow * (narrowDot ? opts.alpha * 0.6 : opts.alpha);
        var size = (0.8 + 1.6 * depth) * (0.85 + 0.5 * band * v) * (narrowDot ? 0.85 : 1);
        if (band * v > 0.38 && p[3] > 0.55) ctx.fillStyle = "rgba(" + accentRgb + "," + Math.min(1, a * 1.5) + ")";
        else ctx.fillStyle = "rgba(" + dotRgb + "," + Math.min(1, a * 1.25) + ")";
        ctx.fillRect(sx, sy, size, size);
      }
      if (running) requestAnimationFrame(draw);
    }
    var narrowDot = false;
    build();
    if (still) { draw(t0 + 4000); return; }
    var io = new IntersectionObserver(function (en) {
      var vis = en[0].isIntersecting;
      if (vis && !running) { running = true; requestAnimationFrame(draw); }
      else if (!vis) running = false;
    });
    io.observe(canvas);
    var timer;
    window.addEventListener("resize", function () {
      clearTimeout(timer);
      timer = setTimeout(function () { build(); if (!running) draw(performance.now()); }, 150);
    });
    document.addEventListener("visibilitychange", function () {
      if (document.hidden) running = false;
      else if (!running) { running = true; requestAnimationFrame(draw); }
    });
  }
  var hero = document.getElementById("field");
  if (hero && "IntersectionObserver" in window) {
    field(hero, {
      size: function (w, h, n) { return n ? Math.min(w * 0.7, 320) : Math.min(h * 0.42, w * 0.25, 380); },
      x: function (w, n) { return n ? w * 0.78 : w * 0.76; },
      y: function (h, n) { return n ? h * 0.16 : h * 0.5; },
      amp: 0.12, alpha: 1
    });
  }
  var cta = document.getElementById("fieldCta");
  if (cta && "IntersectionObserver" in window) {
    field(cta, {
      size: function (w, h) { return Math.min(h * 0.42, w * 0.4, 300); },
      x: function (w) { return w * 0.5; },
      y: function (h) { return h * 0.5; },
      amp: 0.1, alpha: 0.4
    });
  }

  // Monthly or yearly prices.
  var toggle = document.querySelector(".toggle");
  if (toggle) {
    toggle.addEventListener("click", function (e) {
      var b = e.target.closest("button[data-period]");
      if (!b) return;
      var period = b.dataset.period;
      toggle.querySelectorAll("button").forEach(function (x) {
        var on = x === b;
        x.classList.toggle("on", on);
        x.setAttribute("aria-pressed", on ? "true" : "false");
      });
      document.querySelectorAll(".plan [data-month]").forEach(function (el) {
        el.textContent = el.dataset[period];
      });
      document.querySelectorAll(".plan [data-year-only]").forEach(function (el) { el.hidden = period !== "year"; });
    });
  }

  fetch("/api/info")
    .then(function (r) { return r.ok ? r.json() : null; })
    .then(function (info) {
      if (!info) return;
      if (info.contact_email) {
        document.querySelectorAll(".contact-email").forEach(function (el) {
          var a = document.createElement("a");
          a.href = "mailto:" + info.contact_email;
          a.textContent = info.contact_email;
          el.replaceWith(a);
        });
        var c = document.getElementById("contactLink");
        if (c) {
          c.href = "mailto:" + encodeURIComponent(info.contact_email).replace("%40", "@");
          c.classList.remove("hidden");
        }
      }
      if (!info.demo_business || !document.getElementById("tryChat")) return;
      var s = document.createElement("script");
      s.src = "/widget/widget.js";
      s.defer = true;
      s.setAttribute("data-business", info.demo_business);
      document.body.appendChild(s);
      var tryBtn = document.getElementById("tryChat");
      tryBtn.classList.remove("hidden");
      document.getElementById("howLink").classList.add("hidden");
      tryBtn.onclick = function () { if (window.AskOwlChat) window.AskOwlChat.open(); };
    })
    .catch(function () { /* the homepage works without the API */ });
})();
