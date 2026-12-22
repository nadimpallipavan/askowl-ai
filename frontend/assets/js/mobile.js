/* Phone-only helpers: one card at a time with dots, and plan tabs. Harmless on wider screens. */
(function () {
  "use strict";
  // Details: dots + arrows for the swipe row.
  document.querySelectorAll(".pager").forEach(function (pager) {
    var row = pager.parentNode.querySelector("." + pager.dataset.for);
    if (!row) return;
    var cards = row.children, dots = pager.querySelector(".dots");
    var step = function () { return cards[0].offsetWidth + (parseFloat(getComputedStyle(row).columnGap) || 0); };
    for (var i = 0; i < cards.length; i++) dots.appendChild(document.createElement("i"));
    var at = function () { return Math.round(row.scrollLeft / step()); };
    var show = function () {
      var n = Math.min(at(), cards.length - 1);
      [].forEach.call(dots.children, function (d, k) { d.classList.toggle("on", k === n); });
      pager.querySelector(".prev").disabled = n === 0;
      pager.querySelector(".next").disabled = n === cards.length - 1;
    };
    var go = function (d) { var n = Math.max(0, Math.min(cards.length - 1, at() + d)); row.scrollTo({ left: n * step(), behavior: "smooth" }); };
    pager.querySelector(".prev").onclick = function () { go(-1); };
    pager.querySelector(".next").onclick = function () { go(1); };
    row.addEventListener("scroll", function () { window.requestAnimationFrame(show); }, { passive: true });
    show();
  });
  // Pricing: tabs pick the plan shown on phones (all three show side by side on wider screens).
  var tabs = document.querySelectorAll(".plan-tabs button"), plans = document.querySelectorAll(".plans .plan");
  var pick = function (n) {
    tabs.forEach(function (t, k) { t.classList.toggle("on", k === n); t.setAttribute("aria-selected", k === n ? "true" : "false"); });
    plans.forEach(function (p, k) { p.classList.toggle("shown", k === n); });
  };
  tabs.forEach(function (t, k) { t.onclick = function () { pick(k); }; });
  if (plans.length && tabs.length) { document.documentElement.classList.add("js-tabs"); pick(1); }
})();
