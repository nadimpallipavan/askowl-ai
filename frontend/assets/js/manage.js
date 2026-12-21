/* The customer's own booking page: see it, move it to another free time, or cancel it.
   The link in their email carries the booking number and a secret code (?a=12&k=...). English and Spanish. */
(function () {
  var params = new URLSearchParams(location.search), id = params.get("a"), key = params.get("k") || "";
  var card = document.getElementById("card"), data = null;
  var W = {
    en: { title: "Your booking", at: "at", booked: "Booked", cancelled: "Cancelled", move: "Change the time", cancel: "Cancel booking",
      sure: "Cancel this booking?", pick: "Pick a new time", none: "No free times this day.", back: "Keep my time",
      moved: "Done! Your booking is moved. A new confirmation is on its way.", gone: "Your booking is cancelled.",
      late: "This booking can't be changed online any more. Please call {business}.", broken: "This link doesn't work. Please check the email or call the business.",
      offline: "Sorry, something went wrong. Please try again." },
    es: { title: "Su cita", at: "en", booked: "Confirmada", cancelled: "Cancelada", move: "Cambiar la hora", cancel: "Cancelar la cita",
      sure: "¿Cancelar esta cita?", pick: "Elija una nueva hora", none: "No hay horas libres este día.", back: "Mantener mi hora",
      moved: "¡Listo! Su cita se ha cambiado. Le enviamos una nueva confirmación.", gone: "Su cita está cancelada.",
      late: "Esta cita ya no se puede cambiar en línea. Por favor llame a {business}.", broken: "Este enlace no funciona. Revise el correo o llame al negocio.",
      offline: "Lo sentimos, algo salió mal. Inténtelo de nuevo." },
  };
  var w = W.en;
  function el(tag, cls, text) { var d = document.createElement(tag); if (cls) d.className = cls; if (text != null) d.textContent = text; return d; }
  function api(path, opts) {
    return fetch("/api/public/manage/" + encodeURIComponent(id) + path + "?k=" + encodeURIComponent(key), opts || {})
      .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.detail || w.offline); return j; }); });
  }

  function draw(note) {
    w = W[data.lang] || W.en;
    document.documentElement.lang = data.lang;
    document.title = w.title + " · " + data.business;
    card.innerHTML = "";
    card.appendChild(el("h1", null, data.business));
    card.appendChild(el("p", "muted", data.name ? data.name : ""));
    var box = el("div", "when");
    box.appendChild(el("b", null, data.service));
    box.appendChild(el("span", null, data.when));
    box.appendChild(document.createElement("br"));
    box.appendChild(el("span", "status" + (data.status === "cancelled" ? " cancelled" : ""), data.status === "cancelled" ? w.cancelled : w.booked));
    card.appendChild(box);
    if (note) card.appendChild(el("p", null, note));
    if (data.status !== "booked") return;
    if (!data.can_change) { card.appendChild(el("p", "muted", w.late.replace("{business}", data.business))); return; }
    var row = el("div", "row"), move = el("button", "primary", w.move), cancel = el("button", "danger", w.cancel);
    move.onclick = pickDay; cancel.onclick = doCancel;
    row.appendChild(move); row.appendChild(cancel);
    card.appendChild(row);
    card.appendChild(el("p", "err"));
  }

  function doCancel() {
    if (!confirm(w.sure)) return;
    api("/cancel", { method: "POST" }).then(function (d) { data = d; draw(w.gone); })
      .catch(function (e) { card.querySelector(".err").textContent = e.message; });
  }

  function pickDay() {
    var area = el("div"), days = el("div", "days"), slots = el("div", "slots"), err = el("p", "err"), back = el("button", null, w.back);
    area.appendChild(el("p", null, w.pick)); area.appendChild(days); area.appendChild(slots); area.appendChild(err);
    var row = el("div", "row"); row.appendChild(back); area.appendChild(row);
    back.onclick = function () { draw(); };
    card.querySelector(".row").replaceWith(area);
    fetch("/api/public/" + encodeURIComponent(data.slug) + "/slots?service_id=" + data.service_id + "&days=14&lang=" + data.lang)
      .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.detail || w.offline); return j; }); })
      .then(function (list) {
        list.forEach(function (day, i) {
          var b = el("button", i === 0 ? "on" : null, day.label);
          b.onclick = function () { days.querySelectorAll("button").forEach(function (x) { x.classList.remove("on"); }); b.classList.add("on"); showSlots(day); };
          days.appendChild(b);
        });
        var first = list.find(function (d) { return d.slots.length; }) || list[0];
        if (first) { days.children[list.indexOf(first)].click(); }
      })
      .catch(function (e) { err.textContent = e.message; });
    function showSlots(day) {
      slots.innerHTML = "";
      if (!day.slots.length) { slots.appendChild(el("p", "muted", w.none)); return; }
      day.slots.forEach(function (s) {
        var b = el("button", null, s.label);
        b.onclick = function () {
          slots.querySelectorAll("button").forEach(function (x) { x.disabled = true; });
          api("/reschedule", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ start: s.start }) })
            .then(function (d) { data = d; draw(w.moved); })
            .catch(function (e) { err.textContent = e.message; slots.querySelectorAll("button").forEach(function (x) { x.disabled = false; }); });
        };
        slots.appendChild(b);
      });
    }
  }

  if (!id || !key) { card.innerHTML = ""; card.appendChild(el("p", null, w.broken)); return; }
  api("").then(function (d) { data = d; draw(); })
    .catch(function (e) { card.innerHTML = ""; card.appendChild(el("p", null, e.message || w.broken)); });
})();
