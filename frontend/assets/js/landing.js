/* Homepage: forward old dashboard links, the example call, the monthly/yearly prices,
   and the live chat if a demo business is set. */
(function () {
  // Before v0.12 the dashboard lived at "/". Links in older invite and reset emails still point here.
  var h = location.hash;
  var views = /^#(overview|insights|research|knowledge|playground|tickets|appointments|evals|install|invoices|team|settings|account|signup|billing)$/;
  if (/^#(invite|reset)=[A-Za-z0-9_-]+$/.test(h) || views.test(h)) {
    location.replace("/app/" + h);
    return;
  }

  // Where this visitor came from (an AskOwl link on a customer's chat, an ad, a post), kept for 30 days so the
  // sign-up can say so. First touch wins. Only a short tag is kept, nothing personal.
  try {
    var q = new URLSearchParams(location.search);
    var src = q.get("ref") || q.get("utm_source") || "";
    var kept = JSON.parse(localStorage.getItem("askowl_src") || "null");
    if (src && (!kept || Date.now() - kept.at > 30 * 864e5)) {
      localStorage.setItem("askowl_src", JSON.stringify({src: src.slice(0, 80), at: Date.now()}));
    }
  } catch (e) { /* storage blocked */ }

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

  // Example conversations play in once, when they scroll into view (skipped with reduced motion).
  var plays = document.querySelectorAll(".play");
  if (plays.length && !still && "IntersectionObserver" in window) {
    document.documentElement.classList.add("js-play");
    plays.forEach(function (box) {
      var seen = new IntersectionObserver(function (entries) {
        if (!entries[0].isIntersecting) return;
        seen.disconnect();
        var items = box.children;
        for (var i = 0; i < items.length; i++) {
          (function (el, n) { setTimeout(function () { el.classList.add("in"); }, 400 + n * 900); })(items[i], i);
        }
      }, { threshold: 0.3 });
      seen.observe(box);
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

/* v0.64 Proof strip: light the visitor's current hour on the 24-hour bar. */
(function () {
  var bar = document.querySelector(".pf-day .day");
  if (!bar) return;
  var d = new Date(), h = d.getHours(), cell = bar.querySelector('[data-h="' + h + '"]');
  if (cell) cell.className = "now";
  var cap = document.getElementById("dayNow");
  if (cap) {
    var t = d.toLocaleTimeString([], {hour: "numeric", minute: "2-digit"});
    var late = h < 8 || h >= 18 || d.getDay() === 0 || d.getDay() === 6;
    cap.textContent = "It's " + t + " for you" + (late ? ", when most offices are closed. AskOwl is still answering." : ". AskOwl answers at this hour and every other one.");
  }
})();
