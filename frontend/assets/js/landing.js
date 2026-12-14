/* Homepage: forward old dashboard links, and show the live chat if a demo business is set. */
(function () {
  // Before v0.12 the dashboard lived at "/". Links in older invite and reset emails still point here.
  var h = location.hash;
  var views = /^#(overview|insights|research|knowledge|playground|tickets|appointments|evals|install|invoices|team|settings|account|signup)$/;
  if (/^#(invite|reset)=[A-Za-z0-9_-]+$/.test(h) || views.test(h)) {
    location.replace("/app/" + h);
    return;
  }

  // Already logged in on this browser: offer the dashboard instead of "Log in".
  try {
    if (localStorage.getItem("askowl_session")) {
      var login = document.getElementById("loginLink");
      login.textContent = "Open dashboard";
    }
  } catch (e) { /* storage blocked: keep "Log in" */ }

  // The one animated moment: the example conversation plays in once (skipped with reduced motion).
  var log = document.getElementById("log");
  var still = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (log && !still) {
    document.documentElement.classList.add("js-play");
    var items = log.children;
    for (var i = 0; i < items.length; i++) {
      (function (el, n) { setTimeout(function () { el.classList.add("in"); }, 300 + n * 650); })(items[i], i);
    }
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
