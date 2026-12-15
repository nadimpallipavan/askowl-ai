/* Developer guide: code tabs, this site's address in examples, and the contents list following the page. */
(function () {
  document.querySelectorAll(".host").forEach(function (el) { el.textContent = location.host; });
  document.querySelectorAll("[data-tabs]").forEach(function (box) {
    box.addEventListener("click", function (e) {
      var b = e.target.closest("button[data-lang]");
      if (!b) return;
      box.querySelectorAll("button").forEach(function (x) { x.classList.toggle("on", x === b); x.setAttribute("aria-selected", x === b); });
      box.querySelectorAll("pre[data-lang]").forEach(function (p) { p.hidden = p.dataset.lang !== b.dataset.lang; });
    });
  });
  try { if (localStorage.getItem("askowl_session")) document.getElementById("loginLink").textContent = "Open dashboard"; } catch (e) {}
  var links = Array.prototype.slice.call(document.querySelectorAll(".toc a"));
  if (!("IntersectionObserver" in window) || !links.length) return;
  var io = new IntersectionObserver(function (entries) {
    entries.forEach(function (en) {
      if (!en.isIntersecting) return;
      links.forEach(function (a) { a.classList.toggle("on", a.getAttribute("href") === "#" + en.target.id); });
    });
  }, { rootMargin: "-20% 0px -70% 0px" });
  document.querySelectorAll(".doc section[id]").forEach(function (s) { io.observe(s); });
})();
