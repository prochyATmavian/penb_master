/* engine.js: deterministic time for the film.
 *
 * All motion is CSS @keyframes (film.css). This file only computes WHEN each one starts, from the
 * real voiceover word times (timing.js), pauses every animation and moves them all with seek(t).
 * Nothing reads the wall clock while rendering, so seek(t) gives the same frame for the same t.
 *
 * Time expressions (relative to the element's scene):
 *   1.2 | w:slovo | w:slovo#2 | s:3 (subtitle 3 starts) | e:3 (ends) | end | voice   with optional +0.3 / -0.3
 *   5/w:slovo   the same expression read in scene-05 (for elements that live across scenes)
 *   data-at="scene-03" on an ancestor: times are relative to that scene, but the element stays visible in all of them
 * Attributes:
 *   data-in="preset [dur] @expr [ease]"        entrance (fill both). Several separated by ';'
 *   data-out="preset [dur] @expr [ease]"       exit (fill forwards)
 *   data-anim="keyframes dur @expr [ease] [inf] [alt]"   any other keyframes
 *   data-track="--prop: v@expr ~dur, v@expr ~dur"       custom property, eased between keys
 *   data-count="from to decimals @expr ~dur"   number counter (Czech formatting)
 *   data-cam="x y zoom @expr ~dur; frame.mark zoom @expr ~dur; home @expr ~dur"   camera on a .world (data-free: may look past its edges)
 *   data-path="x y @expr ~dur [click]; frame.mark @expr ~dur click"              cursor
 *   data-box="frame.mark" | data-box="shot.mark"   place a ring over a captured UI element
 *   frame:shot.mark   a mark of one of several app states (.page[data-shot]) shown in the same browser frame
 *   presets show / hide: instant state change (a click switches the screen, no crossfade)
 *   ease steps(N): typing, one step per character
 *   data-crop="shot x y w h scale"             a cut-out of a captured screen
 */
(() => {
  const T = window.TIMING, B = window.BOXES;
  const ERR = (window.ERRORS = []);
  const EASE = {
    out: "cubic-bezier(.2,.8,.2,1)", move: "cubic-bezier(.6,0,.2,1)", in: "cubic-bezier(.5,0,.9,.4)",
    lin: "linear", soft: "cubic-bezier(.4,0,.2,1)",
  };
  const PRESET = { // name -> [keyframes, default duration, default ease]
    rise: ["k-rise", .7, "out"], mask: ["k-mask", .8, "out"], fade: ["k-fade", .5, "soft"], pop: ["k-pop", .55, "out"],
    left: ["k-left", .7, "out"], right: ["k-right", .7, "out"], up: ["k-up", .8, "out"], down: ["k-down", .7, "out"],
    from: ["k-from", .9, "move"], wipe: ["k-wipe", .8, "move"], draw: ["k-draw", .9, "move"], grow: ["k-grow", .8, "move"],
    growy: ["k-growy", .8, "out"], ring: ["k-ring", .5, "out"], undim: ["k-undim", .5, "soft"],
    "out-fade": ["k-out-fade", .45, "soft"], "out-up": ["k-out-up", .5, "in"], "out-down": ["k-out-down", .5, "in"],
    "out-left": ["k-out-left", .6, "in"], "out-to": ["k-out-to", .9, "move"], "out-scale": ["k-out-scale", .5, "in"],
    dim: ["k-dim", .5, "soft"], show: ["k-fade", .05, "lin"], hide: ["k-out-fade", .05, "lin"],
    type: ["k-type", 1, "lin"],
  };
  const norm = (w) => w.toLowerCase().normalize("NFC").replace(/[^\p{L}\p{N}]/gu, "");
  const smooth = (x) => (x <= 0 ? 0 : x >= 1 ? 1 : x < .5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2);
  const sceneOf = (el) => {
    const s = el.closest("[data-at],[data-scene]");
    const sc = s && T.scenes.find((x) => x.id === (s.dataset.at || s.dataset.scene));
    if (!sc) ERR.push("no scene for " + el.outerHTML.slice(0, 80));
    return sc || T.scenes[0];
  };

  function at(expr, sc) { // -> absolute seconds
    expr = String(expr).trim();
    const other = expr.match(/^(\d+)\/(.+)$/);
    if (other) return at(other[2], T.scenes[other[1] - 1]);
    const sum = (x) => (x.match(/[+-]?\d*\.?\d+/g) || []).reduce((a, b) => a + parseFloat(b), 0);
    if (/^[+-]?\d*\.?\d+(?:[+-]\d*\.?\d+)*$/.test(expr)) return sc.start + sum(expr);
    const m = expr.match(/^(w:[^#+\-\s]+(?:#\d+)?|s:\d+|e:\d+|end|voice)((?:[+-]\d*\.?\d+)*)$/);
    if (!m) { ERR.push(`bad time "${expr}" in ${sc.id}`); return sc.start; }
    const off = sum(m[2]);
    const base = m[1];
    let rel = 0;
    if (base === "end") rel = sc.dur;
    else if (base === "voice") rel = sc.lead + sc.voice;
    else if (base.startsWith("s:") || base.startsWith("e:")) {
      const sub = sc.subs[parseInt(base.slice(2), 10)];
      if (!sub) ERR.push(`no subtitle ${base} in ${sc.id}`);
      rel = sub ? (base[0] === "s" ? sub.start : sub.end) : 0;
    } else {
      const [word, nth] = base.slice(2).split("#");
      const want = norm(word);
      let hits = sc.words.filter((x) => norm(x.w) === want);
      if (!hits.length) hits = sc.words.filter((x) => norm(x.w).startsWith(want));
      const hit = hits[(nth ? parseInt(nth, 10) : 1) - 1];
      if (!hit) ERR.push(`no word "${word}"${nth ? "#" + nth : ""} in ${sc.id}`);
      rel = hit ? hit.t : 0;
    }
    return sc.start + rel + off;
  }

  function parseItem(item, sc, kind) { // "preset dur @expr ease inf alt"
    const parts = item.trim().split(/\s+/);
    const name = parts.shift();
    const p = PRESET[name] || [name, 1, "soft"];
    let dur = p[1], ease = EASE[p[2]], when = sc.start, iter = "1", dir = "normal";
    for (const x of parts) {
      if (x.startsWith("@")) when = at(x.slice(1), sc);
      else if (/^\d*\.?\d+$/.test(x)) dur = parseFloat(x);
      else if (EASE[x]) ease = EASE[x];
      else if (/^steps\(\d+\)$/.test(x)) ease = x.replace(")", ", end)");
      else if (x === "inf") iter = "infinite";
      else if (x === "alt") dir = "alternate";
      else ERR.push(`unknown token "${x}" in "${item}"`);
    }
    const fill = kind === "out" ? "forwards" : "both";
    return `${p[0]} ${dur}s ${ease} ${when.toFixed(3)}s ${iter} ${dir} ${fill}`;
  }

  // ---- geometry of captured screens -------------------------------------------------------
  const CHROME = 40;
  function mark(ref, ctxShot) { // "frameId.mark", "frameId:shot.mark" or "shot.mark" -> {frame, shot, box}
    let fid = null;
    if (ref.includes(":")) [fid, ref] = ref.split(":");
    const [a, m] = ref.split(".");
    const frame = document.getElementById(fid || a);
    const shot = fid ? a : frame ? frame.dataset.shot : (B[a] ? a : ctxShot);
    const box = B[shot] && B[shot].marks[m];
    if (!box) ERR.push(`no box ${ref}`);
    return { frame, shot, box: box || [0, 0, 10, 10] };
  }
  function worldPoint(ref) { // centre of a mark in the coordinates of the frame's parent (.world)
    const { frame, shot, box } = mark(ref);
    if (!frame) { ERR.push(`cam/path needs a frame id: ${ref}`); return [0, 0]; }
    const page = frame.querySelector(`.page[data-shot="${shot}"]`);
    const s = parseFloat(getComputedStyle(frame).getPropertyValue("--s")) || 1;
    const x = parseFloat(frame.style.left) || 0, y = parseFloat(frame.style.top) || 0;
    const scroll = parseFloat((page && page.dataset.scroll) || frame.dataset.scroll || 0);
    return [x + (box[0] + box[2] / 2) * s, y + (CHROME + box[1] + box[3] / 2 - scroll) * s];
  }

  // keyed tracks: "a b c @expr ~dur [flag]" -> [{t0, t1, v:[..], flag}]
  function keys(spec, sc, toValues) {
    return spec.split(";").map((s) => s.trim()).filter(Boolean).map((k) => {
      const parts = k.split(/\s+/);
      let t = sc.start, dur = 1, flag = "";
      const vals = [];
      for (const x of parts) {
        if (x.startsWith("@")) t = at(x.slice(1), sc);
        else if (x.startsWith("~")) dur = parseFloat(x.slice(1));
        else if (x === "click") flag = "click";
        else vals.push(x);
      }
      return { t0: t, t1: t + dur, v: toValues(vals), flag };
    });
  }
  function sample(ks, t) { // first key = initial state; each later key eases in over [t0, t1]
    let v = ks[0].v;
    for (let i = 1; i < ks.length; i++) {
      const k = ks[i];
      if (t <= k.t0) return v;
      if (t < k.t1) { const e = smooth((t - k.t0) / (k.t1 - k.t0)); return v.map((p, j) => (k.v[j] === undefined ? p : interp(p, k.v[j], e, j))); }
      v = k.v;
    }
    return v;
  }
  let interp = (a, b, e) => a + (b - a) * e;

  // ---- build --------------------------------------------------------------------------------
  const live = { tracks: [], counts: [], cams: [], paths: [], scenes: [] };
  const fmt = (v, dec) => v.toLocaleString("cs-CZ", { minimumFractionDigits: dec, maximumFractionDigits: dec }).replace(/\s/g, "\u00a0");

  function build() {
    document.querySelectorAll("[data-scene]").forEach((el) => {
      const sc = T.scenes.find((x) => x.id === el.dataset.scene);
      if (!sc) return ERR.push("unknown scene " + el.dataset.scene);
      live.scenes.push({ el, a: sc.start, b: sc.start + sc.dur });
    });
    document.querySelectorAll("[data-crop]").forEach((el) => {
      const [shot, x, y, w, h, s = "1"] = el.dataset.crop.split(/\s+/);
      const k = parseFloat(s);
      el.style.width = w * k + "px"; el.style.height = h * k + "px";
      const img = document.createElement("img");
      img.src = `../brand/screens/${shot}.png`;
      Object.assign(img.style, { position: "absolute", left: -x * k + "px", top: -y * k + "px", width: 1440 * k + "px" });
      el.prepend(img);
    });
    document.querySelectorAll("[data-box]").forEach((el) => {
      const ctx = el.closest("[data-shot]");
      const { box } = mark(el.dataset.box, ctx && ctx.dataset.shot);
      const pad = parseFloat(el.dataset.pad || 6);
      Object.assign(el.style, { left: box[0] - pad + "px", top: box[1] - pad + "px", width: box[2] + 2 * pad + "px", height: box[3] + 2 * pad + "px" });
    });
    document.querySelectorAll("[data-pdfbox]").forEach((el) => { // fraction boxes on a PDF page image
      const [shot, m] = el.dataset.pdfbox.split(".");
      const b = B[shot].marks[m], pad = parseFloat(el.dataset.pad || 0.006);
      Object.assign(el.style, { left: (b[0] - pad) * 100 + "%", top: (b[1] - pad) * 100 + "%", width: (b[2] + 2 * pad) * 100 + "%", height: (b[3] + 2 * pad) * 100 + "%" });
    });
    document.querySelectorAll("[data-in],[data-out],[data-anim]").forEach((el) => {
      const sc = sceneOf(el), list = [];
      for (const [attr, kind] of [["in", "in"], ["anim", "anim"], ["out", "out"]]) {
        const v = el.dataset[attr];
        if (v) v.split(";").filter((s) => s.trim()).forEach((it) => list.push(parseItem(it, sc, kind)));
      }
      el.style.animation = list.join(", ");
    });
    document.querySelectorAll("[data-track]").forEach((el) => {
      const sc = sceneOf(el);
      for (const tr of el.dataset.track.split("|")) {
        const cut = tr.indexOf(":");
        const prop = tr.slice(0, cut).trim(), rest = tr.slice(cut + 1).trim();
        const ks = keys(rest.replace(/,/g, ";"), sc, (v) => [parseFloat(v[0])]);
        live.tracks.push({ el, prop, ks });
      }
    });
    document.querySelectorAll("[data-count]").forEach((el) => {
      const sc = sceneOf(el);
      const parts = el.dataset.count.split(/\s+/);
      const [from, to, dec] = parts.slice(0, 3).map(Number);
      const ks = keys(`${from} @0; ${to} ${parts.slice(3).join(" ")}`, sc, (v) => [parseFloat(v[0])]);
      live.counts.push({ el, ks, dec });
    });
    document.querySelectorAll("[data-cam]").forEach((el) => {
      const sc = sceneOf(el);
      const vp = el.parentElement;
      const vw = vp.clientWidth || 1920, vh = vp.clientHeight || 1080;
      const ks = keys(el.dataset.cam, sc, (v) => {
        if (v[0] === "home") return [vw / 2, vh / 2, 1];
        if (v[0].includes(".")) { const [x, y] = worldPoint(v[0]); return [x, y, parseFloat(v[1] || 1)]; }
        return v.map(Number);
      });
      live.cams.push({ el, ks, vw, vh, free: "free" in el.dataset });
    });
    document.querySelectorAll("[data-path]").forEach((el) => {
      const sc = sceneOf(el);
      const ks = keys(el.dataset.path, sc, (v) => (v[0].includes(".") ? worldPoint(v[0]) : v.map(Number)));
      live.paths.push({ el, ks, clicks: ks.filter((k) => k.flag === "click").map((k) => k.t1) });
    });
  }

  // ---- seek ---------------------------------------------------------------------------------
  let ANIMS = [];
  const subsEl = () => document.getElementById("subs");
  const allSubs = [];

  function seek(t) {
    for (const a of ANIMS) a.currentTime = t * 1000;
    for (const s of live.scenes) s.el.style.visibility = t >= s.a - 1 && t <= s.b + 1 ? "visible" : "hidden";
    for (const tr of live.tracks) tr.el.style.setProperty(tr.prop, sample(tr.ks, t)[0]);
    for (const c of live.counts) c.el.textContent = fmt(sample(c.ks, t)[0], c.dec);
    for (const c of live.cams) {
      const k = c.ks;
      // zoom interpolated in log space so zooming feels even
      interp = (a, b, e, j) => (j === 2 ? Math.exp(Math.log(a) + (Math.log(b) - Math.log(a)) * e) : a + (b - a) * e);
      let [x, y, z] = sample(k, t);
      interp = (a, b, e) => a + (b - a) * e;
      if (z >= 1 && !c.free) { // never show past the edges of the captured screen
        const hw = c.vw / (2 * z), hh = c.vh / (2 * z);
        x = Math.min(Math.max(x, hw), c.vw - hw);
        y = Math.min(Math.max(y, hh), c.vh - hh);
      }
      c.el.style.transform = `translate(${c.vw / 2 - x * z}px, ${c.vh / 2 - y * z}px) scale(${z})`;
    }
    for (const p of live.paths) {
      const [x, y] = sample(p.ks, t);
      p.el.style.transform = `translate(${x}px, ${y}px)`;
      let press = 0, ripple = -1;
      for (const c of p.clicks) {
        const d = t - c;
        if (d > -0.08 && d < 0.18) press = Math.max(press, 1 - Math.abs(d - 0.05) / 0.13);
        if (d >= 0 && d < 0.6) ripple = d / 0.6;
      }
      p.el.style.setProperty("--press", Math.max(0, press).toFixed(3));
      p.el.style.setProperty("--rip-op", ripple < 0 ? "0" : (1 - ripple).toFixed(3));
      p.el.style.setProperty("--rip-s", ripple < 0 ? ".3" : (.3 + ripple * .9).toFixed(3));
    }
    // subtitles: hold through short gaps so the box doesn't blink
    const el = subsEl();
    let cur = null;
    for (let i = 0; i < allSubs.length; i++) {
      const s = allSubs[i], next = allSubs[i + 1];
      const until = next ? Math.min(s.b + 0.35, next.a) : s.b + 0.35;
      if (t >= s.a - 0.04 && t < until) { cur = s; break; }
    }
    if (el) {
      const span = el.firstElementChild;
      if (cur) {
        if (span.textContent !== cur.text) span.textContent = cur.text;
        span.className = cur.placeholder ? "placeholder" : "";
        const fade = Math.min(1, (t - (cur.a - 0.04)) / 0.12);
        el.style.opacity = fade.toFixed(3);
      } else el.style.opacity = 0;
    }
    window.__t = t;
  }

  async function init() {
    for (const sc of T.scenes) for (const s of (sc.lines || sc.subs)) allSubs.push({ a: sc.start + s.start, b: sc.start + s.end, text: s.text, placeholder: !!s.placeholder });
    build();
    await document.fonts.ready;
    // typing: the final width of each .type is its text width (measured once the fonts are in)
    document.querySelectorAll(".type").forEach((el) => { if (!el.style.getPropertyValue("--w")) el.style.setProperty("--w", el.scrollWidth + 2 + "px"); });
    // wait for every image; a failed load (busy local server under parallel renders) is retried before it counts as an error
    const settle = async (im) => {
      for (let k = 0; k < 6; k++) {
        try {
          if (!im.complete) await new Promise((ok, bad) => { im.onload = ok; im.onerror = bad; });
          if (!im.naturalWidth) throw new Error("empty");
          await im.decode();
          return;
        } catch (e) {
          await new Promise((r) => setTimeout(r, 250 * (k + 1)));
          const src = im.src.split("?")[0];
          im.src = src + "?retry=" + (k + 1);
        }
      }
      ERR.push("img " + im.src);
    };
    await Promise.all([...document.images].map(settle));
    ANIMS = document.getAnimations();
    ANIMS.forEach((a) => a.pause());
    window.seek = seek;
    window.DURATION = T.total;
    const q = new URLSearchParams(location.search);
    seek(parseFloat(q.get("t") || 0));
    if (ERR.length) console.error("film errors:\n" + ERR.join("\n"));
    if (q.has("play")) play(parseFloat(q.get("t") || 0));
    window.ready = true;
  }

  function play(from) { // browser preview only; the renderer never uses this clock
    document.body.classList.add("preview");
    const stage = document.getElementById("stage");
    const fit = () => { stage.style.scale = Math.min(innerWidth / 1920, (innerHeight - 40) / 1080); };
    fit();
    addEventListener("resize", fit);
    seek(from);
    const audio = new Audio(window.AUDIO || "../out/voiceover.wav");
    const hud = document.getElementById("hud");
    let t0 = performance.now() - from * 1000, paused = false, pausedAt = from;
    audio.currentTime = from;
    const start = () => { t0 = performance.now() - pausedAt * 1000; audio.currentTime = pausedAt; audio.play().catch(() => {}); paused = false; };
    addEventListener("keydown", (e) => {
      if (e.code === "Space") { if (paused) start(); else { pausedAt = (performance.now() - t0) / 1000; audio.pause(); paused = true; } }
      if (e.code === "ArrowRight" || e.code === "ArrowLeft") {
        const step = (e.shiftKey ? 1 / 30 : 2) * (e.code === "ArrowRight" ? 1 : -1);
        pausedAt = Math.max(0, (paused ? pausedAt : (performance.now() - t0) / 1000) + step);
        if (paused) seek(pausedAt); else start();
      }
    });
    addEventListener("click", () => { if (paused) start(); }, { once: true });
    const loop = () => {
      const t = paused ? pausedAt : (performance.now() - t0) / 1000;
      if (!paused) seek(Math.min(t, T.total));
      if (hud) hud.textContent = `${Math.floor(t / 60)}:${(t % 60).toFixed(2).padStart(5, "0")}  ·  mezerník = pauza, šipky = posun`;
      requestAnimationFrame(loop);
    };
    paused = true; pausedAt = from;
    if (hud) hud.textContent = "Klikněte pro spuštění";
    requestAnimationFrame(loop);
  }

  addEventListener("load", init);
})();
