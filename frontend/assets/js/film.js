/* AskOwl films: load only when scrolled to, play once, hold the final "answered" frame.
   Reduced motion, data saver or blocked autoplay -> show the final frame as a still. */
(function () {
  "use strict";
  var vids = document.querySelectorAll("video[data-src]");
  if (!vids.length) return;
  var still = function (v) { v.poster = v.dataset.end; v.removeAttribute("src"); };
  var reduce = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
  var conn = navigator.connection || {};
  var light = conn.saveData || /(^|-)2g$/.test(conn.effectiveType || "");
  if (reduce || light || !("IntersectionObserver" in window)) { vids.forEach(still); return; }
  var io = new IntersectionObserver(function (entries) {
    entries.forEach(function (e) {
      if (!e.isIntersecting) return;
      var v = e.target; io.unobserve(v);
      v.src = v.dataset.src;
      var p = v.play();
      if (p && p.catch) p.catch(function () { still(v); });
    });
  }, { threshold: 0.45 });
  vids.forEach(function (v) {
    v.addEventListener("error", function () { still(v); });
    io.observe(v);
  });
})();
