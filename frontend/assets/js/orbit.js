/* AskOwl "answer orbit": a slowly turning sphere of front-desk messages (questions, times, prices, phones)
   with a glittering voice thread winding through it. Every "?" the thread touches turns into an amber tick
   for a few seconds: questions being answered.

   AskOwlOrbit.mount(canvas, {counter}) runs it on a page (pauses off screen, one still frame with reduced
   motion). AskOwlOrbit.create(canvas) returns {render(t)} for drawing exact moments (used to film the video). */
(function () {
  "use strict";

  var TOKENS = ["?", "?", "?", "?", "?", "?", "?", "?", "@", "#", "☎", "+", "*", "%", "&", "!", "·", "·", "·",
    "$", "+", "*", "·", "&", "#"];
  var WORDS = ["9:30", "$120", "Tue", "2:15", "8:00"];  // a few real front-desk words, sparingly
  var AMBER = "240,185,107";

  function rng(seed) { return function () { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 4294967296; }; }

  // Where the thread is at curve position u (a closed loop that wanders inside the sphere).
  function curve(u) {
    return [
      0.62 * Math.sin(u * 2.0 + 0.4) + 0.16 * Math.sin(u * 5.0),
      0.58 * Math.cos(u * 3.0) + 0.12 * Math.sin(u * 7.0 + 1.0),
      0.55 * Math.sin(u * 1.0 + 1.2) * Math.cos(u * 2.0)
    ];
  }

  function create(canvas, opts) {
    opts = opts || {};
    var SCALE = opts.scale || 0.4, CY = opts.centerY || 0.5;
    var ctx = canvas.getContext("2d");
    var R = rng(7);
    var N = 420, glyphs = [];
    for (var i = 0; i < N; i++) {  // spread evenly over a sphere, a little shell depth for texture
      var y = 1 - (i + 0.5) / N * 2, rr = Math.sqrt(1 - y * y), th = i * 2.39996323;
      var shell = 0.86 + R() * 0.2;
      glyphs.push({ x: Math.cos(th) * rr * shell, y: y * shell, z: Math.sin(th) * rr * shell,
        tok: R() < 0.03 ? WORDS[Math.floor(R() * WORDS.length)] : TOKENS[Math.floor(R() * TOKENS.length)],
        size: 0.7 + R() * 0.7, hit: -99 });
    }
    var sparks = [];  // fixed sparkle spots along the thread, so they travel with it
    for (var k = 0; k < 280; k++) sparks.push({ at: R(), off: R() * 2 - 1, kind: R() < 0.55 ? "+" : "dot", glint: R() < 0.06 });
    var last = -1, answered = 0;

    function project(p, yaw, pitch, W, H, S) {
      var cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch);
      var x = p[0] * cy - p[2] * sy, z = p[0] * sy + p[2] * cy;
      var y = p[1] * cp - z * sp; z = p[1] * sp + z * cp;
      var f = 2.6 / (2.6 + z);
      return { x: W / 2 + x * S * f, y: H * CY + y * S * f, z: z, f: f };
    }

    function render(t) {
      var W = canvas.width, H = canvas.height, S = Math.min(W, H) * SCALE;
      var yaw = t * 0.16, pitch = -0.28 + Math.sin(t * 0.21) * 0.08;
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, W, H);

      // The thread: the last stretch of the curve behind its moving head.
      var head = t * 0.42, LEN = 2.3, STEPS = 150, pts = [];
      for (var s = 0; s <= STEPS; s++) {
        var u = head - LEN * (1 - s / STEPS);
        var p = curve(u);
        var q = project(p, yaw, pitch, W, H, S);
        q.k = s / STEPS; q.p = p;
        pts.push(q);
      }
      var hp = pts[STEPS].p;

      // Questions the head passes get answered (state carries from frame to frame).
      if (t < last) { for (var a = 0; a < N; a++) glyphs[a].hit = -99; answered = 0; }
      last = t;
      var g, gp = [];
      for (var j = 0; j < N; j++) {
        g = glyphs[j];
        var dx = g.x - hp[0], dy = g.y - hp[1], dz = g.z - hp[2];
        if (g.tok === "?" && t - g.hit > 4 && dx * dx + dy * dy + dz * dz < 0.12) { g.hit = t; answered++; }
        var pr = project([g.x, g.y, g.z], yaw, pitch, W, H, S);
        pr.g = g; gp.push(pr);
      }
      gp.sort(function (A, B) { return B.z - A.z; });  // far first

      ctx.textAlign = "center"; ctx.textBaseline = "middle";
      function drawGlyph(pr) {
        var gg = pr.g, age = t - gg.hit, fresh = age >= 0 && age < 3.2;
        var depth = (1.2 - pr.z) / 2.4;  // 0 far .. 1 near
        var px = Math.max(8, S * 0.05 * gg.size * pr.f);
        if (fresh) {
          var glow = 1 - age / 3.2;
          ctx.font = "700 " + Math.round(px * 1.5) + "px ui-sans-serif, system-ui, sans-serif";
          ctx.fillStyle = "rgba(" + AMBER + "," + (0.35 + 0.65 * glow) + ")";
          ctx.shadowColor = "rgba(" + AMBER + "," + (0.8 * glow) + ")"; ctx.shadowBlur = 18 * glow;
          ctx.fillText("✓", pr.x, pr.y);
          ctx.shadowBlur = 0;
          return;
        }
        ctx.font = "600 " + Math.round(px) + "px ui-monospace, SFMono-Regular, Menlo, monospace";
        ctx.fillStyle = "rgba(226,228,238," + (0.08 + 0.62 * depth * depth) + ")";
        ctx.fillText(gg.tok, pr.x, pr.y);
      }
      var split = 0;
      while (split < gp.length && gp[split].z > 0) split++;
      for (var b = 0; b < split; b++) drawGlyph(gp[b]);

      // Tube body: overlapping soft discs, darker and smaller at the tail.
      for (var m = 0; m < pts.length; m++) {
        var pt = pts[m], r = S * 0.13 * pt.f * (0.45 + 0.55 * pt.k);
        var grd = ctx.createRadialGradient(pt.x - r * 0.3, pt.y - r * 0.35, r * 0.1, pt.x, pt.y, r);
        grd.addColorStop(0, "rgba(92,96,128," + (0.55 * pt.k + 0.2) + ")");
        grd.addColorStop(0.6, "rgba(30,32,48," + (0.6 * pt.k + 0.25) + ")");
        grd.addColorStop(1, "rgba(10,10,16,0)");
        ctx.fillStyle = grd;
        ctx.beginPath(); ctx.arc(pt.x, pt.y, r, 0, Math.PI * 2); ctx.fill();
      }
      // Sparkles and rainbow glints riding on the thread.
      ctx.globalCompositeOperation = "lighter";
      for (var n = 0; n < sparks.length; n++) {
        var sp2 = sparks[n], idx = Math.floor(sp2.at * STEPS), q2 = pts[idx];
        var rad = S * 0.13 * q2.f * (0.45 + 0.55 * q2.k);
        var nx = (pts[Math.min(idx + 1, STEPS)].y - pts[Math.max(idx - 1, 0)].y);
        var ny = -(pts[Math.min(idx + 1, STEPS)].x - pts[Math.max(idx - 1, 0)].x);
        var nl = Math.hypot(nx, ny) || 1;
        var x2 = q2.x + nx / nl * sp2.off * rad * 0.75, y2 = q2.y + ny / nl * sp2.off * rad * 0.75;
        var tw = 0.5 + 0.5 * Math.sin(t * 6 + n * 1.7), al = (0.25 + 0.75 * q2.k) * (0.4 + 0.6 * tw);
        if (sp2.glint) {
          var gr = rad * 0.32;
          [["255,60,80", -1], ["60,255,140", 0], ["70,120,255", 1]].forEach(function (c) {
            ctx.fillStyle = "rgba(" + c[0] + "," + (0.4 * al) + ")";
            ctx.beginPath(); ctx.ellipse(x2 + c[1] * gr * 0.35, y2, gr, gr * 0.6, 0.6, 0, Math.PI * 2); ctx.fill();
          });
        } else if (sp2.kind === "+") {
          var a2 = Math.max(1.5, rad * 0.16);
          ctx.strokeStyle = "rgba(255,255,255," + al + ")"; ctx.lineWidth = Math.max(1, rad * 0.05);
          ctx.beginPath(); ctx.moveTo(x2 - a2, y2); ctx.lineTo(x2 + a2, y2); ctx.moveTo(x2, y2 - a2); ctx.lineTo(x2, y2 + a2); ctx.stroke();
        } else {
          ctx.fillStyle = "rgba(255,255,255," + (al * 0.8) + ")";
          ctx.beginPath(); ctx.arc(x2, y2, Math.max(0.8, rad * 0.04), 0, Math.PI * 2); ctx.fill();
        }
      }
      // The head: a warm point of light, the voice right now.
      var hd = pts[STEPS], hr = S * 0.09 * hd.f;
      var hg = ctx.createRadialGradient(hd.x, hd.y, 0, hd.x, hd.y, hr * 1.6);
      hg.addColorStop(0, "rgba(" + AMBER + ",.9)"); hg.addColorStop(0.35, "rgba(" + AMBER + ",.25)"); hg.addColorStop(1, "rgba(" + AMBER + ",0)");
      ctx.fillStyle = hg; ctx.beginPath(); ctx.arc(hd.x, hd.y, hr * 1.6, 0, Math.PI * 2); ctx.fill();
      ctx.globalCompositeOperation = "source-over";

      for (var c2 = split; c2 < gp.length; c2++) drawGlyph(gp[c2]);
      return answered;
    }
    return { render: render };
  }

  function mount(canvas, opts) {
    opts = opts || {};
    var dpr = Math.min(window.devicePixelRatio || 1, 2), orbit = create(canvas), running = false, t0 = 0, shown = 0;
    function size() {
      var r = canvas.getBoundingClientRect();
      canvas.width = Math.round(r.width * dpr); canvas.height = Math.round(r.height * dpr);
    }
    size();
    window.addEventListener("resize", function () { size(); if (!running) orbit.render(shown); });
    var still = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (still) { orbit.render(9); return; }
    var base = performance.now();
    function loop(now) {
      if (!running) return;
      shown = (now - base) / 1000;
      var n = orbit.render(shown);
      if (opts.counter) opts.counter.textContent = String(n);
      requestAnimationFrame(loop);
    }
    function start() { if (running) return; running = true; base = performance.now() - shown * 1000; requestAnimationFrame(loop); }
    function stop() { running = false; }
    if ("IntersectionObserver" in window) {
      new IntersectionObserver(function (e) { e[0].isIntersecting ? start() : stop(); }).observe(canvas);
    } else start();
    document.addEventListener("visibilitychange", function () { document.hidden ? stop() : start(); });
  }

  window.AskOwlOrbit = { create: create, mount: mount };
})();
