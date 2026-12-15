/* vinayreddy.me: the worktable film, scrubbed by scrolling.

   media/film.json lists, for every frame of the long take, where its H.264 sample sits inside
   media/film-<width>.mp4 (a keyframe every 12 frames, no B-frames). The mp4 streams in once; as its bytes
   arrive, frames become decodable. Scrolling picks a frame, WebCodecs decodes from the keyframe before it,
   and the canvas shows it. Where WebCodecs is missing the same mp4 is seeked in a <video>. With reduced
   motion or Save-Data the page shows only the held frames, as stills, and skips the camera moves.
   Two films share one camera: the night take (dark mode) and a morning take (light mode, film-day.json,
   stills/day-stop-N). The theme follows the device until the visitor picks one with the sun/moon button;
   switching reloads only the film, at the same place. While the scroll rests on the opening stop, a short
   loop of the rotors turning plays over the still (not with reduced motion). */
(function () {
  'use strict';

  document.querySelectorAll('.js-email').forEach(function (a) {
    a.href = 'mailto:' + a.getAttribute('data-u') + '@' + a.getAttribute('data-d');
  });

  var film = document.querySelector('.film');
  if (!film) return;
  var stage = film.querySelector('.stage');
  var canvas = stage.querySelector('.screen');
  var ctx = canvas.getContext('2d', { alpha: false });
  var railLinks = Array.prototype.slice.call(film.querySelectorAll('.rail a'));
  var loading = film.querySelector('.loading');
  var reduceMQ = window.matchMedia('(prefers-reduced-motion: reduce)');
  var root = document.documentElement;
  var themeMeta = document.querySelector('meta[name="film-themes"]');
  var hasDay = !!themeMeta && /\blight\b/.test(themeMeta.content);
  function isLight() { return hasDay && root.dataset.theme === 'light'; }
  function stillSrc(i, small) { return 'media/stills/' + (isLight() ? 'day-' : '') + 'stop-' + i + (small ? '-960' : '') + '.webp'; }
  var saveData = !!(navigator.connection && navigator.connection.saveData);

  var FPS = 24;
  var US = 1e6 / FPS;
  var MOVE = 0.95;              // scroll per frame of camera move, in % of the screen height
  var FADE_IN = 24, FADE_OUT = 18;
  var S = Array.prototype.map.call(film.querySelectorAll('.stop'), function (el) {
    return { el: el, frame: +el.dataset.frame, hold: +el.dataset.hold, focus: +el.dataset.focus || 0.5, o: -1 };
  });

  // ------------------------------------------------------------------ scroll plan (units: % of screen height)
  var plan = [], total = 0, unit = 1;
  function layout() {
    plan = [];
    var y = 0;
    S.forEach(function (s, i) {
      s.a = y; s.b = y + s.hold; y = s.b;
      plan.push({ hold: true, i: i, a: s.a, b: s.b });
      if (i < S.length - 1) {
        var len = (S[i + 1].frame - s.frame) * MOVE;
        plan.push({ hold: false, i: i, a: y, b: y + len, f0: s.frame, f1: S[i + 1].frame });
        y += len;
      }
    });
    total = y;
    unit = stage.clientHeight / 100;
    film.style.height = Math.round(total * unit + stage.clientHeight) + 'px';
  }
  function progress() {
    return Math.max(0, Math.min(total, -film.getBoundingClientRect().top / unit));
  }
  function frameAt(p) {
    for (var k = 0; k < plan.length; k++) {
      var g = plan[k];
      if (p <= g.b) return g.hold ? S[g.i].frame : g.f0 + (p - g.a) / (g.b - g.a) * (g.f1 - g.f0);
    }
    return S[S.length - 1].frame;
  }
  function stopAt(p) {
    var best = 0, bd = Infinity;
    S.forEach(function (s, i) {
      var d = p < s.a ? s.a - p : p > s.b ? p - s.b : 0;
      if (d < bd) { bd = d; best = i; }
    });
    return best;
  }
  function focusFor(f) {
    for (var i = 0; i < S.length - 1; i++) {
      if (f <= S[i + 1].frame) {
        var t = Math.max(0, (f - S[i].frame) / (S[i + 1].frame - S[i].frame));
        return S[i].focus + (S[i + 1].focus - S[i].focus) * t;
      }
    }
    return S[S.length - 1].focus;
  }

  // ------------------------------------------------------------------ the canvas
  var painted = false, lastSrc = null, lastFrame = 0, hold = -1;
  function size() {
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    var w = Math.round(stage.clientWidth * dpr), h = Math.round(stage.clientHeight * dpr);
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w; canvas.height = h;
      ctx.imageSmoothingQuality = 'high';
      if (lastSrc) paint(lastSrc, lastFrame, true);
    }
    placeHot();
    placeLoop();
  }
  function paint(src, f, crisp) {
    if (!crisp && f === hold) return;                           // the crisp still of this frame is up
    var sw = src.videoWidth || src.naturalWidth || src.displayWidth || src.width, sh = src.videoHeight || src.naturalHeight || src.displayHeight || src.height;
    if (!sw || !sh) return;
    var cw = canvas.width, ch = canvas.height;
    var s = Math.max(cw / sw, ch / sh), dw = sw * s, dh = sh * s;
    var foc = focusFor(f);
    // the phone rendition is an upright window of each frame (crop.x is its left edge in the full frame):
    // place the same point of the scene at the same place on the screen. Stills are always whole frames.
    if (cut && !src.naturalWidth) foc = (foc * cut.crop.of - cut.crop.x[Math.round(f)]) / sw;
    var dx = Math.min(0, Math.max(cw - dw, cw / 2 - foc * dw));
    try { ctx.drawImage(src, dx, (ch - dh) / 2, dw, dh); } catch (e) { return; }
    lastSrc = src; lastFrame = f;
    stage.dataset.frame = f;
    stage.dataset.crisp = crisp ? '1' : '0';
    if (!painted) { painted = true; stage.classList.add('live'); }
  }

  // ------------------------------------------------------------------ the frames on the wall
  // film.json carries, for the wall stop, the rectangle each framed certificate covers in the rendered
  // picture. The buttons are laid over the canvas with the same cover crop that paint() uses, and are
  // shown only while the camera rests on that stop.
  var hotStop = -1;
  S.forEach(function (s, i) { if (s.el.dataset.hot) hotStop = i; });
  var hotBtns = hotStop < 0 ? [] : Array.prototype.slice.call(S[hotStop].el.querySelectorAll('.hs'));
  function placeHot() {
    if (hotStop < 0 || !manifest || !manifest.hotspots) return;
    var r = manifest.renditions && manifest.renditions[0];
    var sw = r ? r.w : 16, sh = r ? r.h : 9;
    var cw = stage.clientWidth, ch = stage.clientHeight;
    var s = Math.max(cw / sw, ch / sh), dw = sw * s, dh = sh * s;
    var dx = Math.min(0, Math.max(cw - dw, cw / 2 - S[hotStop].focus * dw)), dy = (ch - dh) / 2;
    var by = {};
    manifest.hotspots.forEach(function (h) { by[h.id] = h; });
    hotBtns.forEach(function (b) {
      var h = by[b.dataset.id];
      var x = h ? dx + h.x * dw : 0, y = h ? dy + h.y * dh : 0, w = h ? h.w * dw : 0, hh = h ? h.h * dh : 0;
      // a frame the crop cuts (a phone held upright) is left out rather than half-clickable
      b.hidden = !h || x < -2 || y < -2 || x + w > cw + 2 || y + hh > ch + 2;
      b.style.left = x.toFixed(1) + 'px'; b.style.top = y.toFixed(1) + 'px';
      b.style.width = w.toFixed(1) + 'px'; b.style.height = hh.toFixed(1) + 'px';
    });
  }

  // ------------------------------------------------------------------ the opening loop
  var loopV = null, loopWant = false;
  function placeLoop() {
    if (!loopV) return;
    var sw = 1920, sh = 1080, cw = stage.clientWidth, ch = stage.clientHeight;
    var s = Math.max(cw / sw, ch / sh), dw = sw * s, dh = sh * s;
    var dx = Math.min(0, Math.max(cw - dw, cw / 2 - S[0].focus * dw));
    loopV.style.left = dx.toFixed(1) + 'px'; loopV.style.top = ((ch - dh) / 2).toFixed(1) + 'px';
    loopV.style.width = dw.toFixed(1) + 'px'; loopV.style.height = dh.toFixed(1) + 'px';
  }
  function showLoop(on) {
    on = on && mode === 'film' && !!manifest && !!manifest.loop && !reduceMQ.matches && !saveData;
    if (on === loopWant) return;
    loopWant = on;
    if (on && !loopV) {
      loopV = document.createElement('video');
      loopV.className = 'loop';
      loopV.muted = true; loopV.loop = true; loopV.playsInline = true;
      loopV.setAttribute('muted', ''); loopV.setAttribute('playsinline', ''); loopV.setAttribute('aria-hidden', 'true');
      loopV.addEventListener('playing', function () { if (loopWant) loopV.classList.add('on'); });
      canvas.insertAdjacentElement('afterend', loopV);
      placeLoop();
    }
    if (!loopV) return;
    if (on) {
      var src = 'media/' + manifest.loop.src;
      if (loopV.getAttribute('src') !== src) loopV.src = src;
      var pr = loopV.play();
      if (pr && pr.catch) pr.catch(function () {});
    } else {
      loopV.classList.remove('on');
      loopV.pause();
    }
  }

  // ------------------------------------------------------------------ crisp holds
  // Video frames are compressed, which softens the small text on the screens in the film. When the
  // scroll comes to rest on a stop, the lossless still of that very frame (same camera, same light)
  // replaces it, so the screens read sharply; the next move goes back to the video.
  var crisp = {};
  var crispSmall = saveData;          // a phone's canvas is 1,700 px tall or more: the 960 still would be soft
  function crispImg(i) {
    var img = crisp[i];
    if (!img) {
      img = crisp[i] = new Image();
      img.decoding = 'async';
      img.onload = function () { if (shown === S[i].frame && atRest) showCrisp(i); };
      img.src = stillSrc(i, crispSmall);
    }
    return img;
  }
  function showCrisp(i) {
    var img = crisp[i];
    if (!img || !img.complete || !img.naturalWidth) return;
    hold = S[i].frame;
    paint(img, hold, true);
  }
  function nearStops(f) {
    // fetch a stop's still while the camera is still travelling towards it
    S.forEach(function (s, i) { if (Math.abs(s.frame - f) <= 48) crispImg(i); });
  }

  // ------------------------------------------------------------------ engines
  function Stills() {
    this.imgs = {};
    this.small = saveData;
  }
  Stills.prototype.show = function (f) {
    var i = 0, bd = Infinity;
    S.forEach(function (s, k) { var d = Math.abs(s.frame - f); if (d < bd) { bd = d; i = k; } });
    var self = this, img = this.imgs[i];
    this.want = i;
    if (!img) {
      img = this.imgs[i] = new Image();
      img.decoding = 'async';
      img.onload = function () { if (self.want === i) paint(img, S[i].frame); };
      img.src = stillSrc(i, this.small);
    } else if (img.complete && img.naturalWidth) {
      paint(img, S[i].frame);
    }
  };
  Stills.prototype.stop = function () {};

  function b64(s) {
    var bin = atob(s), u = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i);
    return u;
  }

  function Codec(r, gop, onFail) {
    var self = this;
    this.r = r; this.P = r.packets; this.gop = gop; this.onFail = onFail;
    this.buf = new Uint8Array(r.bytes); this.got = 0;
    this.cache = new Map(); this.max = r.w > 1400 ? 26 : 40;
    this.target = 0; this.dir = 1; this.busy = false; this.dead = false;
    this.dec = new VideoDecoder({
      output: function (vf) { self.out(vf); },
      error: function (e) { self.fail(e); }
    });
    this.dec.configure({ codec: r.codec, description: b64(r.description), optimizeForLatency: true });
  }
  Codec.prototype.fetch = function (url, onProgress) {
    var self = this;
    return fetch(url).then(function (res) {
      if (!res.ok || !res.body) throw new Error('film: HTTP ' + res.status);
      var rd = res.body.getReader();
      function step() {
        return rd.read().then(function (x) {
          if (x.done || self.dead) return;
          var v = x.value;
          if (self.got + v.length > self.buf.length) {           // the file is bigger than film.json says
            var grown = new Uint8Array(Math.max(self.buf.length * 2, self.got + v.length));
            grown.set(self.buf.subarray(0, self.got)); self.buf = grown;
          }
          self.buf.set(v, self.got); self.got += v.length;
          onProgress(Math.min(1, self.got / self.r.bytes));
          self.pump();
          return step();
        });
      }
      return step();
    });
  };
  Codec.prototype.ready = function (i) { var p = this.P[i]; return p[0] + p[1] <= this.got; };
  Codec.prototype.keyBefore = function (i) { while (i > 0 && !this.P[i][2]) i--; return i; };
  // While the decoder is behind the scroll, the picture still moves: any decoded frame between the one on
  // the canvas and the one the scroll asks for is shown (never one past it, which would step back after).
  function toward(i, t) { return i === t || (i !== lastFrame && (i - lastFrame) * (t - i) >= 0); }
  Codec.prototype.show = function (i) {
    this.dir = i >= this.target ? 1 : -1;
    this.target = i;
    var bm = this.cache.get(i), best = -1, bd = Infinity;
    if (!bm) {
      this.cache.forEach(function (b, j) {
        var d = Math.abs(i - j);
        if (d < bd && toward(j, i)) { bd = d; best = j; }
      });
      if (best >= 0) paint(this.cache.get(best), best);
    } else paint(bm, i);
    this.pump();
  };
  Codec.prototype.pump = function () {
    if (this.busy || this.dead) return;
    var n = this.P.length, t = this.target, k;
    if (!this.cache.has(t)) {
      k = this.keyBefore(t);
      if (!this.ready(t)) return;                               // its bytes have not arrived yet
    } else {                                                    // idle: decode the next GOP the way we are going
      k = this.keyBefore(t) + this.dir * this.gop;
      if (k < 0 || k >= n || this.cache.has(k)) return;
    }
    var end = Math.min(n, k + this.gop);
    while (end > k + 1 && !this.ready(end - 1)) end--;
    if (!this.ready(k)) return;
    var all = true;
    for (var j = k; j < end; j++) if (!this.cache.has(j)) { all = false; break; }
    if (all) return;
    this.busy = true;
    try {
      for (var i = k; i < end; i++) {
        var p = this.P[i];
        this.dec.decode(new EncodedVideoChunk({
          type: i === k ? 'key' : 'delta', timestamp: Math.round(i * US), duration: Math.round(US),
          data: this.buf.subarray(p[0], p[0] + p[1])
        }));
      }
    } catch (e) { this.fail(e); return; }
    var self = this;
    this.dec.flush().then(function () { self.busy = false; self.pump(); }, function (e) { self.busy = false; self.fail(e); });
  };
  Codec.prototype.out = function (vf) {
    var self = this, i = Math.round(vf.timestamp / US);
    if (typeof createImageBitmap !== 'function') {
      if (toward(i, this.target)) paint(vf, i);
      vf.close();
      return;
    }
    createImageBitmap(vf).then(function (bm) {
      vf.close();
      if (self.dead) { bm.close(); return; }
      var old = self.cache.get(i);
      if (old && old !== bm) old.close();
      self.cache.set(i, bm);
      if (toward(i, self.target)) paint(bm, i);
      self.trim();
    }, function () {
      if (toward(i, self.target)) paint(vf, i);
      vf.close();
    });
  };
  Codec.prototype.trim = function () {
    if (this.cache.size <= this.max) return;
    var t = this.target, keys = Array.from(this.cache.keys());
    keys.sort(function (a, b) { return Math.abs(b - t) - Math.abs(a - t); });
    for (var i = 0; i < keys.length && this.cache.size > this.max; i++) {
      var bm = this.cache.get(keys[i]);
      if (bm === lastSrc) continue;
      bm.close(); this.cache.delete(keys[i]);
    }
  };
  Codec.prototype.fail = function (e) {
    if (this.dead) return;
    this.dead = true;
    try { this.dec.close(); } catch (x) { /* already closed */ }
    if (window.console) console.warn('film: WebCodecs failed, using <video>', e);
    this.onFail();
  };
  Codec.prototype.stop = function () {
    this.dead = true;
    try { this.dec.close(); } catch (x) { /* already closed */ }
  };

  function Video(src, onFail) {
    var self = this, v = this.v = document.createElement('video');
    v.muted = true; v.playsInline = true; v.preload = 'auto';
    v.setAttribute('muted', ''); v.setAttribute('playsinline', '');
    this.target = 0; this.cur = -1; this.seeking = false;
    v.addEventListener('seeked', function () {
      self.seeking = false; self.cur = self.pending;
      paint(v, self.cur);
      if (self.target !== self.cur) self.seek();
    });
    v.addEventListener('loadeddata', function () { self.seek(); });
    v.addEventListener('error', function () { if (!self.stopped) onFail(); });
    v.addEventListener('progress', function () {
      if (v.duration && v.buffered.length) setLoading(v.buffered.end(v.buffered.length - 1) / v.duration);
    });
    v.src = src;
    v.load();
  }
  Video.prototype.show = function (i) {
    this.target = i;
    if (!this.seeking && this.v.readyState >= 2) this.seek();
  };
  Video.prototype.seek = function () {
    if (this.target === this.cur) return;
    this.seeking = true; this.pending = this.target;
    this.v.currentTime = (this.target + 0.5) / FPS;
  };
  Video.prototype.stop = function () { this.stopped = true; this.v.removeAttribute('src'); this.v.load(); };

  function setLoading(x) {
    if (!loading) return;
    loading.textContent = x >= 0.999 ? '' : 'Loading the film, ' + Math.round(x * 100) + '%';
  }

  // ------------------------------------------------------------------ choosing an engine
  var engine = null, manifest = null, mode = 'film', cut = null, rend = null;
  // A phone asking for the desktop site lays the page out 980 px wide, but it is still a phone: its
  // screen, not its layout, says so. It gets the lighter film (13 MB, not 33), which it decodes twice as
  // fast; the stops still swap in the sharp still when the scroll comes to rest.
  var touchPhone = !!(window.matchMedia && window.matchMedia('(pointer: coarse)').matches &&
    window.screen && Math.min(screen.width, screen.height) < 600);
  function pickRendition(M) {
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    var need = Math.max(window.innerWidth, window.innerHeight * 16 / 9) * dpr;
    var phone = touchPhone || Math.max(window.innerWidth, window.innerHeight) < 1000;
    var upright = cutFor(M);
    if (upright && stage.clientWidth * upright.h <= stage.clientHeight * upright.w) return upright;
    var rs = M.renditions.filter(function (r) { return !r.crop; }).sort(function (a, b) { return b.w - a.w; });
    if (phone || need < 1500) return rs[rs.length - 1];
    return rs[0];
  }
  // The upright rendition (tools/film/portrait.py) for a screen narrower than it, as a phone held upright:
  // the whole height of the frame at full resolution, only the part of it a phone shows. It was cut for the
  // stops' focus at the time; if the page's stops have moved since, it is not used.
  function cutFor(M) {
    var r = null;
    M.renditions.forEach(function (x) { if (x.crop) r = x; });
    if (!r || !r.focus || r.focus.length !== S.length || r.crop.x.length !== M.frames) return null;
    for (var i = 0; i < S.length; i++) if (Math.abs(S[i].focus - r.focus[i]) > 1e-6) return null;
    return r;
  }
  function useRendition(r) {
    rend = r; cut = r.crop ? r : null;
    stage.dataset.film = r.src;
  }
  function useVideo() {
    if (engine) engine.stop();
    var r = pickRendition(manifest);
    useRendition(r);
    var probe = document.createElement('video');
    if (!probe.canPlayType('video/mp4; codecs="' + r.codec + '"')) { useStills(); return; }
    engine = new Video('media/' + r.src, useStills);
    shown = -1; kick();
  }
  function useStills() {
    if (engine) engine.stop();
    engine = new Stills(); setLoading(1);
    shown = -1; kick();
  }
  function start() {
    if (engine) engine.stop();
    engine = null;
    hold = -1;
    mode = (reduceMQ.matches || saveData) ? 'still' : 'film';
    if (mode === 'still' || !manifest) { useStills(); return; }
    var r = pickRendition(manifest);
    useRendition(r);
    if (!('VideoDecoder' in window) || !('EncodedVideoChunk' in window)) { useVideo(); return; }
    VideoDecoder.isConfigSupported({ codec: r.codec, description: b64(r.description) }).then(function (sup) {
      if (!sup.supported) { useVideo(); return; }
      var c = engine = new Codec(r, manifest.gop || 12, useVideo);
      setLoading(0);
      c.fetch('media/' + r.src, setLoading).catch(function (e) { if (engine === c) c.fail(e); });
      shown = -1; kick();
    }, useVideo);
  }

  // ------------------------------------------------------------------ the loop
  var smooth = null, shown = -1, raf = 0, last = 0, curStop = -1, atRest = false;
  function overlays(p) {
    var still = mode === 'still';
    S.forEach(function (s, i) {
      var o = Math.min((p - (s.a - FADE_IN)) / FADE_IN, (s.b + FADE_OUT - p) / FADE_OUT);
      if (i === 0) o = (s.b + FADE_OUT - p) / FADE_OUT;
      if (i === S.length - 1) o = (p - (s.a - FADE_IN)) / FADE_IN;
      o = Math.max(0, Math.min(1, o));
      if (Math.abs(o - s.o) < 0.001) return;
      s.o = o;
      s.el.style.setProperty('--o', o.toFixed(3));
      s.el.classList.toggle('on', o > 0.01);
      var dy = still ? 0 : p < s.a ? (1 - o) * 22 : p > s.b ? -(1 - o) * 22 : 0;
      s.el.style.setProperty('--dy', dy.toFixed(1) + 'px');
    });
    if (hotStop >= 0) stage.style.setProperty('--side', (1 - S[hotStop].o).toFixed(3));
    var cur = stopAt(p);
    if (cur !== curStop) {
      curStop = cur;
      railLinks.forEach(function (a, i) {
        if (i === cur) a.setAttribute('aria-current', 'step'); else a.removeAttribute('aria-current');
      });
    }
  }
  function tick(t) {
    raf = 0;
    var p = progress();
    var still = mode === 'still';
    var f = still ? S[stopAt(p)].frame : frameAt(p);
    if (smooth === null || still) smooth = f;
    else {
      var dt = Math.min(64, last ? t - last : 16);
      smooth += (f - smooth) * (1 - Math.exp(-dt / 90));
      if (Math.abs(f - smooth) < 0.05) smooth = f;
    }
    last = t;
    var fi = Math.round(smooth);
    atRest = smooth === f;
    if (fi !== shown && engine) {
      shown = fi;
      if (hold !== -1 && hold !== fi) hold = -1;
      engine.show(fi);
    }
    stage.classList.toggle('at-hot', hotStop >= 0 && atRest && fi === S[hotStop].frame);
    showLoop(atRest && fi === S[0].frame);
    if (mode === 'film') {
      nearStops(fi);
      if (atRest && hold !== fi) S.forEach(function (s, i) { if (s.frame === fi) showCrisp(i); });
    }
    overlays(p);
    if (smooth !== f) raf = requestAnimationFrame(tick); else last = 0;
  }
  function kick() { if (!raf) raf = requestAnimationFrame(tick); }

  // ------------------------------------------------------------------ links to stops
  function goTo(i, instant) {
    var s = S[i];
    var p = i === 0 ? 0 : (s.a + s.b) / 2;
    var y = window.scrollY + film.getBoundingClientRect().top + p * unit;
    window.scrollTo({ top: Math.round(y), behavior: instant || reduceMQ.matches ? 'auto' : 'smooth' });
  }
  document.addEventListener('click', function (e) {
    var a = e.target.closest && e.target.closest('a[href^="#stop-"]');
    if (!a) return;
    var i = +a.getAttribute('href').slice(6);
    if (!S[i]) return;
    e.preventDefault();
    goTo(i);
    history.replaceState(null, '', '#stop-' + i);
  });
  S.forEach(function (s, i) {
    // a keyboard user tabbing into a stop's links is taken to that stop, so the links are visible
    s.el.addEventListener('focusin', function () { if (s.o < 0.99) goTo(i, true); });
  });

  // ------------------------------------------------------------------ the zoom view
  // A frame on the wall (or in the gallery below the film) opens its certificate in a dialog; the picture
  // grows out of the frame it was in.
  var viewer = document.querySelector('.viewer');
  if (viewer && typeof viewer.showModal === 'function') {
    var vImg = viewer.querySelector('img'), vTitle = viewer.querySelector('h2');
    var vOrg = viewer.querySelector('.org'), vLink = viewer.querySelector('.orig');
    var opener = null;
    var grow = function (from) {
      if (reduceMQ.matches || !vImg.animate) return;
      var to = vImg.getBoundingClientRect();
      if (!to.width || !from.width) return;
      var k = from.width / to.width;
      var tx = from.left + from.width / 2 - (to.left + to.width * k / 2);
      var ty = from.top + from.height / 2 - (to.top + to.height * k / 2);
      vImg.animate([
        { transform: 'translate(' + tx + 'px,' + ty + 'px) scale(' + k + ')', opacity: 0.5 },
        { transform: 'none', opacity: 1 }
      ], { duration: 480, easing: 'cubic-bezier(0.2, 0.7, 0.2, 1)' });
    };
    var open = function (b) {
      opener = b;
      var name = b.dataset.name || b.textContent.trim();
      var from = b.getBoundingClientRect();
      vImg.style.visibility = 'hidden';
      vImg.onload = function () { vImg.style.visibility = ''; grow(from); };
      vImg.alt = name;
      vImg.src = 'media/certs/' + b.dataset.id + '.webp';
      vTitle.textContent = name;
      vOrg.textContent = b.dataset.org || '';
      var href = b.dataset.href || b.getAttribute('href');
      vLink.href = href;
      vLink.textContent = b.dataset.cta || (/^https?:/.test(href) ? 'Read it on SSRN' : 'Open the original');
      viewer.showModal();
      if (vImg.complete && vImg.naturalWidth) vImg.onload();
    };
    hotBtns.forEach(function (b) { b.addEventListener('click', function () { open(b); }); });
    // the framed certificates below the film: links to the originals, opened in the zoom view instead
    Array.prototype.forEach.call(document.querySelectorAll('.framed'), function (a) {
      a.addEventListener('click', function (e) {
        if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;   // new tab, as asked
        e.preventDefault();
        open(a);
      });
    });
    viewer.querySelector('.close').addEventListener('click', function () { viewer.close(); });
    viewer.addEventListener('click', function (e) { if (e.target === viewer) viewer.close(); });
    viewer.addEventListener('close', function () {
      if (opener && opener.focus) opener.focus({ preventScroll: true });
    });
  }

  // ------------------------------------------------------------------ start
  // A reload comes back to the same place in the film. The browser's own restoring ran before the film's
  // scroll track was laid out and landed near the end of the page, so the page keeps the place itself.
  if ('scrollRestoration' in history) history.scrollRestoration = 'manual';
  layout(); size();
  try {
    var back = sessionStorage.getItem('film-y');
    if (back !== null && !location.hash) window.scrollTo(0, +back);
  } catch (e) { /* storage blocked: start at the top */ }
  window.addEventListener('pagehide', function () {
    try { sessionStorage.setItem('film-y', String(Math.round(window.scrollY))); } catch (e) { /* storage blocked */ }
  });
  window.addEventListener('scroll', kick, { passive: true });
  // the header takes the page's colours once it sits over the page after the film (light mode only)
  var topBar = document.querySelector('.top'), pageEl = document.querySelector('.page');
  function headerOver() {
    if (topBar && pageEl) topBar.classList.toggle('over-page', pageEl.getBoundingClientRect().top <= topBar.offsetHeight * 0.6);
  }
  window.addEventListener('scroll', headerOver, { passive: true });
  headerOver();
  var lastH = stage.clientHeight;
  var turned = 0;
  window.addEventListener('resize', function () {
    if (stage.clientHeight !== lastH) {
      // the film's length is counted in screen heights, so a new screen height (a phone turned sideways, a
      // window resized) moves every stop: keep the reader at the same place in the film, or on the page after it
      var r0 = film.getBoundingClientRect(), p0 = -r0.top / unit, past = -r0.bottom;
      lastH = stage.clientHeight; layout();
      var top = window.scrollY + film.getBoundingClientRect().top;
      if (p0 > 0 && p0 < total) window.scrollTo(0, Math.round(top + p0 * unit));
      else if (past > 0) window.scrollTo(0, Math.round(top + film.offsetHeight + past));
    }
    size(); kick();
    clearTimeout(turned);
    turned = setTimeout(function () {
      if (manifest && rend && mode === 'film' && !!pickRendition(manifest).crop !== !!rend.crop) start();
    }, 300);
  });
  var onReduce = function () { start(); };
  if (reduceMQ.addEventListener) reduceMQ.addEventListener('change', onReduce); else if (reduceMQ.addListener) reduceMQ.addListener(onReduce);
  var m = /^#stop-(\d+)$/.exec(location.hash);
  if (m && S[+m[1]]) goTo(+m[1], true);
  kick();

  var filmFor = null;
  function loadFilm() {
    var want = isLight() ? 'day' : 'night';
    if (filmFor === want) return;
    filmFor = want;
    crisp = {};
    if (loopV) { showLoop(false); loopV.removeAttribute('src'); loopV.load(); }
    fetch(want === 'day' ? 'media/film-day.json' : 'media/film.json').then(function (r) { return r.json(); }).then(function (M) {
      if (filmFor !== want) return;
      manifest = M;
      placeHot();
      var bad = S.some(function (s, i) { return M.stops[i] !== s.frame; });
      if (bad && window.console) console.warn('film: the stops in the page and in the film differ');
      start();
    }).catch(function () { if (filmFor === want) { manifest = null; start(); } });
  }

  var themeBtn = document.querySelector('.theme');
  var lightMQ = window.matchMedia('(prefers-color-scheme: light)');
  function setTheme(t, save) {
    root.dataset.theme = t;
    if (save) { try { localStorage.setItem('theme', t); } catch (e) {} }
    if (themeBtn) {
      themeBtn.setAttribute('aria-pressed', t === 'light' ? 'true' : 'false');
      themeBtn.setAttribute('aria-label', t === 'light' ? 'Switch to dark mode' : 'Switch to light mode');
    }
    var tc = document.querySelector('meta[name="theme-color"]');
    if (tc) tc.setAttribute('content', t === 'light' ? '#ebe7e0' : '#0e1522');
    loadFilm();
  }
  if (themeBtn && hasDay) {
    themeBtn.hidden = false;
    themeBtn.addEventListener('click', function () { setTheme(root.dataset.theme === 'light' ? 'dark' : 'light', true); });
    var onScheme = function () {
      var saved = null;
      try { saved = localStorage.getItem('theme'); } catch (e) {}
      if (saved !== 'light' && saved !== 'dark') setTheme(lightMQ.matches ? 'light' : 'dark', false);
    };
    if (lightMQ.addEventListener) lightMQ.addEventListener('change', onScheme); else if (lightMQ.addListener) lightMQ.addListener(onScheme);
  }
  setTheme(hasDay && root.dataset.theme === 'light' ? 'light' : 'dark', false);
})();
