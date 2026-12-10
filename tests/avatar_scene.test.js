"use strict";
const test = require("node:test");
const assert = require("node:assert");
const S = require("../ui/avatar-scene.js");

const W = 896, H = 1152, ANCHOR = [448, 660];

function fakeArt() {
  const a = new Uint8Array(W * H);
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    const body = y > 700 && x > 20 + (H - y) * 0.1 && x < 850;
    const arm = y >= 872 && x < 40;
    const head = Math.hypot(x - 448, y - 520) < 300;
    if (body || arm || head) a[y * W + x] = 255;
  }
  return a;
}

function rotY(p, t) { return ANCHOR[1] + (p[0] - ANCHOR[0]) * Math.sin(t) + (p[1] - ANCHOR[1]) * Math.cos(t); }

test("scene names and aliases resolve, junk doesn't", () => {
  assert.deepStrictEqual(S.NAMES, ["goth", "cozy", "gamer", "morning", "sakura", "neon", "fort", "stage", "plain"]);
  assert.strictEqual(S.resolve("Goth"), "goth");
  assert.strictEqual(S.resolve("rainy"), "goth");
  assert.strictEqual(S.resolve("bedroom"), "cozy");
  assert.strictEqual(S.resolve("gamer room"), "gamer");
  assert.strictEqual(S.resolve("chroma"), "plain");
  assert.strictEqual(S.resolve("banana"), null);
  assert.strictEqual(S.resolve(null), null);
});

test("scene events are whitelisted and clamped", () => {
  assert.deepStrictEqual(S.clean({ type: "scene", scene: "neon", transition: "dip", ms: 900 }), { scene: "neon", transition: "dip", ms: 900 });
  assert.deepStrictEqual(S.clean({ type: "scene", scene: "neon" }), { scene: "neon", transition: "fade", ms: 1600 });
  assert.deepStrictEqual(S.clean({ type: "scene", scene: "cozy", transition: "cut", ms: 5000 }), { scene: "cozy", transition: "cut", ms: 0 });
  assert.strictEqual(S.clean({ type: "scene", scene: "../x" }), null);
  assert.strictEqual(S.clean({ type: "mood", scene: "goth" }), null);
  assert.strictEqual(S.clean({ type: "scene", scene: "goth", transition: "explode", ms: 99999 }).ms, 6000);
  assert.strictEqual(S.clean({ type: "scene", scene: "goth", transition: "explode" }).transition, "fade");
});

test("edge points only come from opaque pixels on the left, right and bottom border", () => {
  const a = fakeArt();
  const pts = S.edgePoints(a, W, H, 4, 2);
  assert.ok(pts.length > 50);
  for (const [x, y] of pts) {
    assert.ok(x < 2 || x > W - 3 || y > H - 3);
    assert.strictEqual(a[y * W + x], 255);
  }
  assert.strictEqual(Math.min(...pts.filter(p => p[0] < 2).map(p => p[1])), 872);
});

test("the cut line keeps every cut-off edge under the cover at full head tilt", () => {
  const pts = S.edgePoints(fakeArt(), W, H, 4, 2);
  const line = S.lineFor(pts, ANCHOR, H);
  assert.ok(line < 872 && line > H * 0.5, "line " + line);
  for (const p of pts) for (const t of [-S.MAX_TILT, -S.MAX_TILT / 2, 0, S.MAX_TILT / 2, S.MAX_TILT]) {
    assert.ok(rotY(p, t) - H * 0.01 >= line, "edge " + p + " at tilt " + t + " rises to " + rotY(p, t));
  }
  assert.strictEqual(S.lineFor([], ANCHOR, H), Math.round(H * S.DEFAULT_LINE));
});

test("head tilt is scaled and capped in bust mode", () => {
  assert.strictEqual(S.tilt(0), 0);
  assert.ok(Math.abs(S.tilt(0.1) - 0.05) < 1e-9);
  assert.strictEqual(S.tilt(0.4), S.MAX_TILT);
  assert.strictEqual(S.tilt(-0.4), -S.MAX_TILT);
});

const SIZES = [[320, 568], [360, 640], [390, 844], [568, 320], [844, 390], [768, 1024], [1280, 720], [1920, 1080], [480, 200], [220, 160], [896, 1152], [3000, 400]];

test("bust framing at phone, tablet, desktop and pip sizes", () => {
  const line = 817;
  for (const [bw, bh] of SIZES) {
    const f = S.frame(bw, bh, W, H, line, { legacy: true });
    const tag = bw + "x" + bh;
    assert.ok(f.k > 0, tag);
    assert.strictEqual(f.cut, Math.round(line * S.COVER_AT));
    assert.ok(Math.abs(f.y + f.cut * f.k - f.cover) < 1e-6, tag + " cover line lands on the cover top");
    assert.ok(f.cover < bh && f.cover > bh * 0.7, tag + " cover top " + f.cover);
    assert.ok(f.y + H * 0.025 * f.k >= bh * 0.04 - 1e-6, tag + " head has room above, top at " + f.y);
    assert.ok(Math.abs(f.x + W * f.k / 2 - bw / 2) < 1e-6, tag + " centered");
    if (bh > bw * 1.05) assert.ok(W * f.k <= bw * 1.3 + 1e-6, tag + " no wider than 130% on portrait");
    else assert.ok(W * f.k <= bw * 1.05 + 1e-6, tag + " fits on landscape");
  }
  assert.deepStrictEqual(S.frame(0, 100, W, H, line), { k: 0, x: 0, y: 0, cover: 0, coverH: 0, cut: 0 });
});

test("her art bottom never shows: the full art height reaches below the cover", () => {
  for (const [bw, bh] of SIZES) {
    const f = S.frame(bw, bh, W, H, 817, { legacy: true });
    assert.ok(f.y + H * f.k > f.cover, bw + "x" + bh);
  }
});

test("mask is hard under a cover and soft with no cover", () => {
  const hard = S.maskFor(false, 600, 720), soft = S.maskFor(true, 600, 720);
  assert.ok(hard[0] > 600 / 720 && hard[1] > hard[0] && hard[1] < 1);
  assert.ok(soft[0] < 600 / 720 && soft[1] > 600 / 720);
  assert.strictEqual(S.maskFor(true, 10, 0), null);
});

test("particle budgets drop on phones and stop under reduced motion", () => {
  const desk = S.budget({ w: 1280, h: 720 }), phone = S.budget({ w: 390, h: 844, coarse: true }), calm = S.budget({ w: 1280, h: 720, reduce: true });
  assert.ok(desk.motion && desk.fps === 30);
  assert.ok(phone.rain < desk.rain / 2 && phone.drops < desk.drops && phone.fps <= 30);
  assert.strictEqual(calm.motion, false);
  assert.strictEqual(calm.rain, 0);
  assert.strictEqual(calm.petals, 0);
  assert.ok(calm.fps <= 5);
  const huge = S.budget({ w: 7680, h: 4320 });
  assert.ok(huge.rain <= Math.round(150 * 1.4));
});

test("buffer size caps total pixels and dpr", () => {
  const b = S.bufferFor(1920, 1080, 2, 1400000);
  assert.ok(b.w * b.h <= 1400000 * 1.01);
  assert.ok(Math.abs(b.w / b.h - 1920 / 1080) < 0.01);
  assert.deepStrictEqual(S.bufferFor(400, 300, 3, 1e9), { w: 800, h: 600, q: 2 });
  assert.deepStrictEqual(S.bufferFor(0, 300, 1), { w: 1, h: 1, q: 1 });
});

test("crossfade and dip transitions", () => {
  const tr = { from: "goth", to: "neon", kind: "fade", start: 1000, ms: 1000 };
  assert.strictEqual(S.mixAt(tr, 1000).b, 0);
  assert.strictEqual(S.mixAt(tr, 1500).b, 0.5);
  assert.strictEqual(S.mixAt(tr, 1500).from, "goth");
  assert.deepStrictEqual(S.mixAt(tr, 2000), { to: "neon", from: null, b: 1, black: 0, done: true });
  const dip = { from: "goth", to: "neon", kind: "dip", start: 0, ms: 1000 };
  assert.strictEqual(S.mixAt(dip, 250).from, "goth");
  assert.strictEqual(S.mixAt(dip, 250).to, null);
  assert.strictEqual(S.mixAt(dip, 500).black, 1);
  assert.strictEqual(S.mixAt(dip, 750).to, "neon");
  assert.ok(S.mixAt(dip, 900).black < 0.2);
  assert.strictEqual(S.mixAt(null, 5).done, true);
});

test("lightning stays under 3 flashes a second and is off under reduced motion", () => {
  const s = {}, rng = S.seeded(42);
  let peaks = [], prev = 0, rising = false;
  for (let t = 0; t < 600000; t += 10) {
    const v = S.storm(s, t, rng, false).flash;
    if (v > prev + 1e-9 && !rising && v > 0.3) peaks.push(t);
    rising = v > prev + 1e-9;
    prev = v;
  }
  assert.ok(s.count > 10 && s.count < 80, "strikes " + s.count);
  for (let i = 0; i + 2 < peaks.length; i++) assert.ok(peaks[i + 2] - peaks[i] > 1000, "three flashes within a second at " + peaks[i]);
  const calm = {};
  for (let t = 0; t < 100000; t += 50) assert.deepStrictEqual(S.storm(calm, t, rng, true), { flash: 0, dip: 1 });
  assert.strictEqual(S.flashAt(-1, 1), 0);
  assert.strictEqual(S.flashAt(5000, 2), 0);
  assert.ok(S.flashAt(40, 1) > 0.6);
});

test("thunder dims the room a little after the flash, never to black", () => {
  const s = { next: 0 }, rng = S.seeded(1);
  S.storm(s, 0, rng, false);
  let min = 1;
  for (let t = 0; t < 4000; t += 5) min = Math.min(min, S.storm(s, t, rng, false).dip);
  assert.ok(min < 0.9 && min > 0.6, "dip " + min);
});

test("candle flicker stays in a narrow warm band", () => {
  for (let t = 0; t < 20000; t += 7) {
    const f = S.flicker(t, 3);
    assert.ok(f > 0.7 && f < 1.01);
  }
});

const fs = require("node:fs");
const path = require("node:path");
const zlib = require("node:zlib");

function pngAlpha(file) {
  const buf = fs.readFileSync(file);
  let pos = 8, w = 0, h = 0, type = 0, depth = 0, parts = [];
  while (pos < buf.length) {
    const len = buf.readUInt32BE(pos), kind = buf.toString("ascii", pos + 4, pos + 8), body = buf.subarray(pos + 8, pos + 8 + len);
    if (kind === "IHDR") { w = body.readUInt32BE(0); h = body.readUInt32BE(4); depth = body[8]; type = body[9]; }
    else if (kind === "IDAT") parts.push(body);
    else if (kind === "IEND") break;
    pos += 12 + len;
  }
  assert.strictEqual(depth, 8);
  const bpp = { 6: 4, 4: 2, 2: 3, 0: 1 }[type], raw = zlib.inflateSync(Buffer.concat(parts)), stride = w * bpp;
  const out = Buffer.alloc(stride * h), alpha = new Uint8Array(w * h);
  for (let y = 0; y < h; y++) {
    const f = raw[y * (stride + 1)], line = raw.subarray(y * (stride + 1) + 1, (y + 1) * (stride + 1));
    for (let x = 0; x < stride; x++) {
      const a = x >= bpp ? out[y * stride + x - bpp] : 0, b = y ? out[(y - 1) * stride + x] : 0, c = x >= bpp && y ? out[(y - 1) * stride + x - bpp] : 0;
      let v = line[x];
      if (f === 1) v += a; else if (f === 2) v += b; else if (f === 3) v += (a + b) >> 1;
      else if (f === 4) { const p = a + b - c, pa = Math.abs(p - a), pb = Math.abs(p - b), pc = Math.abs(p - c); v += pa <= pb && pa <= pc ? a : pb <= pc ? b : c; }
      out[y * stride + x] = v & 255;
    }
  }
  for (let i = 0; i < w * h; i++) alpha[i] = type === 6 ? out[i * 4 + 3] : type === 4 ? out[i * 2 + 1] : 255;
  return { w, h, alpha };
}

const ARTS = [path.join(__dirname, "fixtures", "avatar")];
if (process.env.CINDER_ART) ARTS.push(process.env.CINDER_ART);
else if (fs.existsSync("/tmp/cinder-art/base.png")) ARTS.push("/tmp/cinder-art");

for (const dir of ARTS) {
  test("pixel check on " + dir + ": the art's cut-off edges never show above the cover at any size or tilt", () => {
    const { w, h, alpha } = pngAlpha(path.join(dir, "base.png"));
    const atlas = JSON.parse(fs.readFileSync(path.join(dir, "atlas.json"), "utf8"));
    const anchor = atlas.anchor || [w / 2, h / 3];
    let lowest = -1;
    for (let y = h - 1; y >= 0 && lowest < 0; y--) for (let x = 0; x < w; x++) if (alpha[y * w + x] > 40) { lowest = y; break; }
    const edges = S.edgePoints(alpha, w, h, 1, 2);
    const line = S.lineFor(S.edgePoints(alpha, w, h, 4, 2), anchor, h);
    const bounds = S.boundsFor(alpha, w, h, line, 2);
    assert.ok(line < lowest, "cut " + line + " is above the lowest opaque row " + lowest);
    const bob = h * 0.011;
    for (const [bw, bh] of SIZES) {
      const f = S.frame(bw, bh, w, h, line, { bounds, anchor, legacy: true });
      const tag = bw + "x" + bh;
      const mask = S.maskFor(false, f.cover, bh), soft = S.maskFor(true, f.cover, bh);
      for (const t of [-S.MAX_TILT, -S.MAX_TILT / 3, 0, S.MAX_TILT / 3, S.MAX_TILT]) {
        let high = Infinity;
        for (const p of edges) high = Math.min(high, f.y + (rotY2(p, t, anchor) - bob) * f.k);
        assert.ok(high >= f.cover, tag + " tilt " + t + ": an edge pixel shows at " + high + " above the cover at " + f.cover);
        assert.ok(f.y + (rotY2([anchor[0], lowest], t, anchor) - bob) * f.k > f.cover, tag + " lowest row hidden");
        const xs = [bounds[0], bounds[2]].map(x => f.x + (anchor[0] + (x - anchor[0]) * Math.cos(t) - (bounds[1] - anchor[1]) * Math.sin(t)) * f.k);
        assert.ok(xs[0] >= -1 && xs[1] <= bw + 1, tag + " sides clip at tilt " + t + ": " + xs);
        assert.ok(f.y + (bounds[1] - Math.abs(w / 2) * Math.sin(S.MAX_TILT)) * f.k >= 0, tag + " ears clip at the top");
      }
      assert.ok(mask[0] * bh >= f.cover && mask[1] * bh <= bh, tag + " hard mask starts under the cover");
      assert.ok(soft[1] * bh <= f.cover + 0.02 * bh, tag + " soft mask is gone right under the cut line");
    }
  });
}

function rotY2(p, t, a) { return a[1] + (p[0] - a[0]) * Math.sin(t) + (p[1] - a[1]) * Math.cos(t); }

const Core = require("../ui/avatar-core.js");

for (const dir of ARTS) {
  test("pixel check on " + dir + ": grabbed tail and pulled ears never lift a cut edge above the cover", () => {
    const { w, h, alpha } = pngAlpha(path.join(dir, "base.png"));
    const atlas = JSON.parse(fs.readFileSync(path.join(dir, "atlas.json"), "utf8"));
    const anchor = atlas.anchor || [w / 2, h / 3];
    const regs = Core.regions(atlas), fall = Math.max(4, Math.min(w, h) * 0.04);
    const edges = S.edgePoints(alpha, w, h, 2, 2).map(p => ({ p, info: Core.weigh(p[0], p[1], regs, fall) }));
    const line = S.lineFor(S.edgePoints(alpha, w, h, 4, 2), anchor, h);
    const ear = 0.07 + 0.3 + 0.6, tail = 0.15 + 0.8, hair = 0.03, wave = 0.07 * 1.8;
    let worst = Infinity, at = null;
    for (const e0 of [-ear, ear]) for (const e1 of [-ear, ear]) for (const tl of [-tail, -tail / 2, 0, tail / 2, tail]) for (const hr of [-hair, hair]) for (const ph of [0, Math.PI / 2, Math.PI, 3 * Math.PI / 2]) {
      for (const { p, info } of edges) {
        const q = Core.warp(p[0], p[1], info, regs, [e0, e1, tl, hr], wave, ph / 1.7);
        if (q[1] < worst) { worst = q[1]; at = [p, q, tl]; }
      }
    }
    if (!at) return;
    for (const t of [-S.MAX_TILT, S.MAX_TILT]) {
      const y = anchor[1] + (at[1][0] - anchor[0]) * Math.sin(t) + (at[1][1] - anchor[1]) * Math.cos(t) - h * 0.011;
      assert.ok(y >= line, dir + ": edge " + at[0] + " warps to " + at[1].map(Math.round) + " (tail " + at[2] + ") then tilts to " + Math.round(y) + ", above the cut line " + line);
    }
  });
}

const ROOMSIZES = [[320, 568], [390, 844], [844, 390], [1280, 720], [1920, 1080], [220, 160]];

for (const dir of ARTS) {
  test("layout math on " + dir + ": she fills the box, ears and tail fit, cover sits between shoulders and the cut", () => {
    const { w, h, alpha } = pngAlpha(path.join(dir, "base.png"));
    const atlas = JSON.parse(fs.readFileSync(path.join(dir, "atlas.json"), "utf8"));
    const anchor = atlas.anchor || [w / 2, h / 3];
    const line = S.lineFor(S.edgePoints(alpha, w, h, 4, 2), anchor, h);
    const bounds = S.boundsFor(alpha, w, h, line, 2);
    for (const [bw, bh] of ROOMSIZES) {
      const tag = bw + "x" + bh, portrait = bh > bw * 1.05;
      const f = S.frame(bw, bh, w, h, line, { bounds, anchor, legacy: true });
      const fill = (f.cover - (f.y + bounds[1] * f.k)) / bh;
      const widthCap = bw * 0.49 / (Math.max(anchor[0] - bounds[0], bounds[2] - anchor[0]) + Math.max(anchor[1] - bounds[1], bounds[3] - anchor[1]) * Math.sin(S.MAX_TILT) + w * 0.02);
      if (portrait) {
        assert.ok(f.k >= widthCap * 0.99, tag + " width is the limit on portrait, k " + f.k + " cap " + widthCap);
        assert.ok(fill >= 0.33 && fill <= 0.8, tag + " fills " + fill);
      } else {
        assert.ok(fill >= 0.55 && fill <= 0.8, tag + " fills " + fill);
      }
      assert.ok(f.k <= widthCap + 1e-9, tag + " never wider than the box");
      for (const t of [-S.MAX_TILT, 0, S.MAX_TILT]) {
        const corners = [[bounds[0], bounds[1]], [bounds[2], bounds[1]], [bounds[0], bounds[3]], [bounds[2], bounds[3]]];
        for (const c of corners) {
          const x = f.x + (anchor[0] + (c[0] - anchor[0]) * Math.cos(t) - (c[1] - anchor[1]) * Math.sin(t)) * f.k;
          assert.ok(x >= 0 && x <= bw, tag + " tilt " + t + " corner " + c + " lands at x " + x);
        }
      }
      assert.ok(f.y + (bounds[1] - w / 2 * Math.sin(S.MAX_TILT)) * f.k >= 0, tag + " top of the ears is inside");
      assert.ok(f.cut >= h * 0.64, tag + " cover starts below her shoulders, art y " + f.cut);
      assert.ok(f.cut <= line, tag + " cover starts above the cut-off edge");
      assert.ok(Math.abs(f.y + f.cut * f.k - f.cover) < 1e-6);
    }
  });
}

function fakeDom() {
  const painted = new Map(), names = new Map();
  function ctx(c) {
    const grad = { addColorStop() {} };
    return new Proxy({ canvas: c }, {
      get(t, k) {
        if (k in t) return t[k];
        if (k === "createLinearGradient" || k === "createRadialGradient") return () => grad;
        if (k === "measureText") return () => ({ width: 0 });
        if (k === "getImageData") return (x, y, w, h) => ({ data: new Uint8ClampedArray(Math.max(1, w * h * 4)).fill(255) });
        return (...a) => { painted.set(c, (painted.get(c) || 0) + 1); names.set(k, (names.get(k) || 0) + 1); };
      },
      set(t, k, v) { t[k] = v; return true; }
    });
  }
  const document = { createElement() { const c = { width: 0, height: 0, style: {}, setAttribute() {}, getContext() { return c.g || (c.g = ctx(c)); } }; return c; } };
  const kids = [];
  const stage = { insertBefore(n) { kids.push(n); }, querySelector() { return null; }, firstChild: null };
  return { document, stage, kids, painted, names };
}

test("the default room paints on the first frame, before any scene event, and keeps painting", () => {
  const dom = fakeDom();
  global.document = dom.document;
  const path0 = require.resolve("../ui/avatar-scene.js"), keep = require.cache[path0];
  delete require.cache[path0];
  try {
    const M = require("../ui/avatar-scene.js");
    const m = M.mount(dom.stage, {});
    const F = S.frame(390, 700, W, H, 817);
    m.resize(390, 700, F, W, H, 817, 1);
    assert.strictEqual(m.name, "goth");
    const [back, front] = dom.kids;
    assert.ok(m.draw(1000, null));
    const first = dom.painted.get(back);
    assert.ok(first > 3, "back layer got " + first + " draw calls on frame one");
    assert.ok(dom.painted.get(front) > 0, "front layer painted");
    assert.ok(m.draw(1100, null));
    assert.ok(dom.painted.get(back) > first, "still painting after the first frame");
    m.set({ type: "scene", scene: "neon", transition: "cut", ms: 0 }, 1200);
    assert.ok(m.draw(1300, null));
    assert.strictEqual(m.name, "neon");
    const before = dom.painted.get(back);
    assert.ok(m.draw(1400, null));
    assert.ok(dom.painted.get(back) > before, "paints after a transition ends too");
    assert.deepStrictEqual(m.errors, []);
  } finally { delete global.document; require.cache[path0] = keep; }
});

function freshScene() {
  const path0 = require.resolve("../ui/avatar-scene.js"), keep = require.cache[path0];
  delete require.cache[path0];
  const M = require("../ui/avatar-scene.js");
  return { M, restore() { require.cache[path0] = keep; } };
}

const SIDE = { file: "scene-goth-wide.webp", focus: [0.5, 0.45], tone: [20, 16, 24], rim: [255, 170, 110], cover: 0.2,
  rain: [[0.1, 0.05, 0.4, 0.6]], flash: [[0.1, 0.05, 0.4, 0.6]], bokeh: [[0.1, 0.05, 0.4, 0.6]], dust: true,
  glints: [[0.6, 0.5, 0.03, [255, 180, 90], "flame"], [0.2, 0.1, 0.02, [255, 120, 170], "fairy"]], steam: [[0.7, 0.6, 0.04]], beams: [[0.5, 0.1, [255, 80, 200]]] };

test("plates pick wide or tall by aspect", () => {
  assert.strictEqual(S.pick(1280, 720), "wide");
  assert.strictEqual(S.pick(390, 844), "tall");
  assert.strictEqual(S.pick(500, 520), "wide");
  assert.strictEqual(S.pick(844, 390), "wide");
});

test("plate placement covers the box with its margin and keeps the focal point near the middle", () => {
  for (const [pw, ph, w, h] of [[1344, 768, 390, 844], [768, 1344, 390, 844], [1344, 768, 1280, 720], [768, 1344, 220, 160], [1344, 768, 844, 390]]) {
    const m = Math.round(Math.max(w, h) * 0.03);
    for (const f of [[0.5, 0.5], [0, 0], [1, 1], [0.2, 0.8]]) {
      const p = S.place(pw, ph, w, h, m, f);
      assert.ok(p.x <= -m + 1e-6 && p.y <= -m + 1e-6, "left/top edge uncovered " + [p.x, p.y]);
      assert.ok(p.x + p.dw >= w + m - 1e-6 && p.y + p.dh >= h + m - 1e-6, "right/bottom edge uncovered");
      assert.ok(Math.abs(p.dw / p.dh - pw / ph) < 1e-9, "plate stretched");
    }
  }
  const mid = S.place(1344, 768, 390, 844, 25, [0.5, 0.5]);
  assert.ok(Math.abs(mid.x + 0.5 * mid.dw - 195) < 1, "focus centred");
  const left = S.place(1344, 768, 390, 844, 25, [0.2, 0.5]);
  assert.ok(left.x > mid.x, "focus left shows the left side");
  assert.deepStrictEqual(S.place(0, 0, 100, 100, 3), { s: 1, x: 0, y: 0, dw: 100, dh: 100 });
});

test("scenes.json is cleaned: bad files, rects and colours never reach the painter", () => {
  const got = S.cleanPlates({ rooms: { goth: { wide: Object.assign({}, SIDE, { rain: [[-1, 0.5, 9, 9], [0.1, 0.1, 0, 0], "x"], rim: [999, -4, "q"] }), tall: { file: "../evil.webp" } }, plain: { wide: SIDE }, banana: { wide: SIDE } } });
  assert.deepStrictEqual(Object.keys(got), ["goth"]);
  assert.strictEqual(got.goth.tall, null);
  assert.deepStrictEqual(got.goth.wide.rim, [255, 0, 140]);
  assert.strictEqual(got.goth.wide.rain.length, 1);
  const r = got.goth.wide.rain[0];
  assert.ok(r[0] >= 0 && r[0] + r[2] <= 1 && r[1] + r[3] <= 1);
  assert.deepStrictEqual(S.cleanPlates(null), {});
  assert.deepStrictEqual(S.cleanPlates({ rooms: { goth: { wide: { file: "scene-goth-wide.png" } } } }), {});
  assert.deepStrictEqual(S.cleanPlates({ rooms: [] }), {});
});

function fakeFeed(rooms, size, log) {
  return {
    json(name) { log.push(name); return Promise.resolve({ version: 1, rooms }); },
    image(name) { log.push(name); return Promise.resolve({ width: size[0], height: size[1], name }); }
  };
}

test("a plate room: flat colour first, plate drawn once it loads, crossfaded, no errors", async () => {
  const dom = fakeDom(), log = [];
  global.document = dom.document;
  const fx = freshScene();
  try {
    const rooms = { goth: { wide: SIDE, tall: Object.assign({}, SIDE, { file: "scene-goth-tall.webp" }) }, neon: { wide: Object.assign({}, SIDE, { file: "scene-neon-wide.webp", rain: [], fullRain: true }) } };
    const m = fx.M.mount(dom.stage, { plates: fakeFeed(rooms, [1344, 768], log), patience: 60000 });
    const F = S.frame(390, 700, W, H, 817);
    m.resize(390, 700, F, W, H, 817, 1);
    assert.strictEqual(m.ready(), false, "not ready before the plate arrives");
    assert.ok(m.draw(1000, null));
    const flat = dom.names.get("drawImage") || 0;
    await new Promise(r => setImmediate(r));
    await new Promise(r => setImmediate(r));
    assert.ok(log.includes("scenes.json"));
    assert.ok(log.includes("scene-goth-tall.webp"), "portrait asks for the tall plate: " + log);
    assert.ok(!log.includes("scene-goth-wide.webp"));
    assert.strictEqual(m.ready(), true);
    for (const t of [1100, 1500, 2000, 2600, 3200]) assert.ok(m.draw(t, null));
    assert.ok(dom.names.get("drawImage") > flat + 5, "plate drawn");
    assert.deepStrictEqual(m.errors, []);
    m.set({ type: "scene", scene: "neon", transition: "fade", ms: 800 }, 3300);
    await new Promise(r => setImmediate(r));
    for (const t of [3400, 3700, 4200, 5200]) assert.ok(m.draw(t, null));
    assert.deepStrictEqual(m.errors, []);
    assert.ok(m.info().plates.length >= 2);
    m.resize(844, 390, S.frame(844, 390, W, H, 817), W, H, 817, 1);
    await new Promise(r => setImmediate(r));
    assert.ok(m.draw(6000, null));
    assert.ok(log.includes("scene-goth-wide.webp") || log.includes("scene-neon-wide.webp"));
    assert.deepStrictEqual(m.errors, []);
    m.check().forEach(l => assert.ok(!l.startsWith("FAIL"), l));
  } finally { delete global.document; fx.restore(); }
});

test("a plate that fails to load leaves the flat room and a logged error, nothing throws", async () => {
  const dom = fakeDom();
  global.document = dom.document;
  const fx = freshScene();
  try {
    const feed = { json: () => Promise.resolve({ rooms: { goth: { wide: SIDE } } }), image: () => Promise.reject(new Error("nope")) };
    const m = fx.M.mount(dom.stage, { plates: feed, patience: 60000 });
    m.resize(1280, 720, S.frame(1280, 720, W, H, 817), W, H, 817, 1);
    await new Promise(r => setImmediate(r));
    await new Promise(r => setImmediate(r));
    assert.ok(m.draw(1000, null));
    assert.strictEqual(m.ready(), true, "a dead plate never holds the loader");
    assert.ok(m.errors.some(e => e.includes("plate")));
    const bad = fx.M.mount(dom.stage, { plates: { json: () => Promise.reject(new Error("404")), image: () => Promise.reject(new Error("x")) }, patience: 60000 });
    bad.resize(1280, 720, S.frame(1280, 720, W, H, 817), W, H, 817, 1);
    await new Promise(r => setImmediate(r));
    assert.ok(bad.draw(1000, null));
    assert.strictEqual(bad.ready(), true);
  } finally { delete global.document; fx.restore(); }
});

test("the cover is opaque at the cut line in every room, plated or flat", async () => {
  const dom = fakeDom();
  global.document = dom.document;
  const fx = freshScene();
  try {
    const m = fx.M.mount(dom.stage, {});
    m.resize(390, 844, S.frame(390, 844, W, H, 817), W, H, 817, 1);
    const lines = m.check();
    assert.strictEqual(lines.length, S.NAMES.length);
    lines.forEach(l => assert.ok(l.startsWith("ok"), l));
  } finally { delete global.document; fx.restore(); }
});

const SCENES = path.join(__dirname, "..", "ui", "scenes");
if (fs.existsSync(path.join(SCENES, "scenes.json"))) {
  test("shipped plates: every room has a wide and a tall image under the size cap, real aspect, valid config", () => {
    const json = JSON.parse(fs.readFileSync(path.join(SCENES, "scenes.json"), "utf8"));
    const got = S.cleanPlates(json);
    for (const n of S.NAMES.filter(n => n !== "plain")) {
      assert.ok(got[n], n + " missing");
      for (const k of ["wide", "tall"]) {
        const side = got[n][k];
        assert.ok(side, n + " " + k + " missing or rejected by the cleaner");
        const file = path.join(SCENES, side.file), buf = fs.readFileSync(file);
        assert.ok(buf.length < S.CAP, side.file + " is " + buf.length + " bytes");
        assert.strictEqual(buf.toString("ascii", 0, 4), "RIFF");
        assert.strictEqual(buf.toString("ascii", 8, 12), "WEBP");
        assert.ok(side.file.includes("-" + k + "."), side.file);
        assert.ok(side.cover >= 0.15 && side.cover <= 0.25);
      }
    }
  });
}

for (const dir of ARTS) {
  test("short wide boxes on " + dir + ": whole head visible with headroom, thin cover that still hides the cut", () => {
    const { w, h, alpha } = pngAlpha(path.join(dir, "base.png"));
    const atlas = JSON.parse(fs.readFileSync(path.join(dir, "atlas.json"), "utf8"));
    const anchor = atlas.anchor || [w / 2, h / 3];
    const line = S.lineFor(S.edgePoints(alpha, w, h, 4, 2), anchor, h);
    const bounds = S.boundsFor(alpha, w, h, line, 2);
    const edges = S.edgePoints(alpha, w, h, 1, 2);
    for (const [bw, bh] of [[927, 280], [1000, 300], [640, 200], [1280, 400]]) {
      const tag = bw + "x" + bh, f = S.frame(bw, bh, w, h, line, { bounds, anchor, legacy: true });
      const head = f.y + bounds[1] * f.k;
      assert.ok(head >= bh * 0.03, tag + " head top " + head + " has no headroom");
      assert.ok(f.coverH <= bh * 0.18, tag + " cover " + f.coverH);
      assert.ok(f.cover <= bh - f.coverH + 1e-6 && f.cover >= bh * 0.8, tag + " cover top " + f.cover);
      assert.ok(Math.abs(f.y + f.cut * f.k - f.cover) < 1e-6);
      for (const t of [-S.MAX_TILT, 0, S.MAX_TILT]) {
        let high = Infinity;
        for (const p of edges) high = Math.min(high, f.y + (rotY2(p, t, anchor) - h * 0.011) * f.k);
        assert.ok(high >= f.cover, tag + " cut edge shows at tilt " + t);
        for (const c of [[bounds[0], bounds[1]], [bounds[2], bounds[1]]]) {
          const x = f.x + (anchor[0] + (c[0] - anchor[0]) * Math.cos(t) - (c[1] - anchor[1]) * Math.sin(t)) * f.k;
          assert.ok(x >= 0 && x <= bw, tag + " ears outside at tilt " + t + ": " + x);
        }
      }
    }
  });
}


test("the layout ned tuned: exact numbers at 858x430 and 390x844, blends between", () => {
  const a = S.frame(858, 430, W, H, 817);
  assert.ok(Math.abs(a.k - 0.765 * 430 / H) < 1e-9);
  assert.ok(Math.abs(a.y - 430 * 0.1992) < 1e-6);
  assert.ok(Math.abs(a.fadeB - (a.y + 817 * a.k)) < 1e-6 && Math.abs(a.fadeB - a.fadeA - 10) < 1e-9);
  assert.strictEqual(a.coverH, 0);
  const p = S.frame(390, 844, W, H, 817);
  assert.ok(Math.abs(p.k - 0.8 * 844 / H) < 1e-9);
  assert.ok(Math.abs(p.x - (195 - W * p.k / 2 - 0.049 * 390)) < 1e-6);
  const m = S.frame(640, 640, W, H, 817);
  assert.ok(m.k > 0 && m.fadeB > m.fadeA);
  const wide = S.frame(1920, 540, W, H, 817, { fadePx: 14 });
  assert.ok(Math.abs(wide.k - 0.765 * 540 / H) < 1e-9 && wide.fadeB - wide.fadeA === 14);
});
