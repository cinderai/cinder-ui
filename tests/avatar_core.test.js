"use strict";
const test = require("node:test");
const assert = require("node:assert");
const C = require("../ui/avatar-core.js");

function seq(...xs) { let i = 0; return () => xs[i++ % xs.length]; }

test("levels line up with the envelope and go null outside it", () => {
  const env = [0, 0.5, 1];
  assert.strictEqual(C.levelAt(env, 1000, 999), null);
  assert.strictEqual(C.levelAt(env, 1000, 1000), 0);
  assert.strictEqual(C.levelAt(env, 1000, 1010), 0.25);
  assert.strictEqual(C.levelAt(env, 1000, 1040), 1);
  assert.strictEqual(C.levelAt(env, 1000, 1060), null);
  assert.strictEqual(C.levelAt([], 0, 0), null);
});

test("visemes by loudness band", () => {
  assert.strictEqual(C.viseme(null), "closed");
  assert.strictEqual(C.viseme(0.05, 0.5), "closed");
  assert.strictEqual(C.viseme(0.15, 0.5), "i");
  assert.strictEqual(C.viseme(0.3, 0.5), "e");
  assert.strictEqual(C.viseme(0.55, 0.5), "o");
  assert.strictEqual(C.viseme(0.9, 0.5), "a");
  assert.strictEqual(C.viseme(0.6, 1), "a");
});

test("a blink is a hard frame sequence with jittered timings", () => {
  const b = { next: 100, seq: null, start: -1, again: false, queued: null, last: -1e9 };
  const rng = seq(0.5);
  assert.strictEqual(C.blinkStep(b, 50, rng, false, 1), null);
  assert.strictEqual(C.blinkStep(b, 100, rng, false, 1), null);
  assert.deepStrictEqual(b.seq.map(f => f[0]), ["open", "half", "closed", "half", "open"]);
  assert.deepStrictEqual(b.seq.map(f => Math.round(f[1])), [40, 50, 70, 50, 40]);
  const at = t => C.blinkStep(b, t, rng, false, 1);
  assert.strictEqual(at(139), null);
  assert.strictEqual(at(141), "half");
  assert.strictEqual(at(191), "closed");
  assert.strictEqual(at(261), "half");
  assert.strictEqual(at(311), null);
  assert.strictEqual(at(351), null);
  assert.strictEqual(b.seq, null);
  assert.ok(b.next - 351 >= C.GAP);
});

test("blink timings jitter within 15 percent", () => {
  const b = { next: 0, seq: null, start: -1, again: false, queued: null };
  C.startBlink(b, 0, () => 0, "normal");
  assert.deepStrictEqual(b.seq.map(f => +f[1].toFixed(1)), [34, 42.5, 59.5, 42.5, 34]);
  C.startBlink(b, 0, () => 0.9999, "normal");
  assert.ok(Math.abs(b.seq[2][1] - 80.5) < 0.1);
});

test("double blink comes back fast, slow blink is long", () => {
  const b = { next: 0, seq: null, start: -1, again: false, queued: null };
  C.startBlink(b, 0, () => 0.5, "double");
  let t = 0;
  while (b.seq || t < 5) { C.blinkStep(b, t, () => 0.5, false, 1); t += 5; }
  assert.strictEqual(b.queued, "normal");
  assert.ok(b.next - t < 200);
  while (!b.seq) { C.blinkStep(b, t, () => 0.5, false, 1); t += 5; }
  assert.strictEqual(b.kind, "normal");
  assert.strictEqual(b.again, false);
  const slow = { next: 0, seq: null, start: -1, again: false, queued: null };
  C.blinkStep(slow, 0, () => 0.5, true, 1);
  assert.strictEqual(slow.kind, "slow");
  assert.ok(slow.seq.reduce((a, f) => a + f[1], 0) > 500);
  const off = { next: 0, seq: null, start: -1, again: false, queued: null };
  C.startBlink(off, 0, () => 0.5, "normal");
  C.blinkStep(off, 1000, () => 0.5, false, 0);
  assert.ok(off.next > 1e11);
});

test("eyes swap states with no crossfade and happy eyes never blink", () => {
  const s = C.create(0, 0);
  s.blink.next = 0;
  const seen = [];
  for (let t = 0; t <= 400; t += 10) { const f = C.frame(s, t, () => 0.5); seen.push(f.eyes.cur); assert.strictEqual(f.eyes.mix, 1); }
  assert.ok(seen.includes("half") && seen.includes("closed"));
  assert.strictEqual(seen[seen.length - 1], "open");
  C.apply(s, { type: "emotion", emotion: "laugh", ms: 3000 }, 400, () => 0.5);
  s.blink.next = 500;
  for (let t = 410; t <= 900; t += 10) assert.strictEqual(C.frame(s, t, () => 0.5).eyes.cur, "happy");
});

test("holds and forced blinks", () => {
  const s = C.create(0, 0);
  s.hold.mouth = "o"; s.hold.eyes = "wide";
  let f = C.frame(s, 10, () => 0.5);
  assert.deepStrictEqual([f.eyes.cur, f.mouth.cur, f.mouth.mix], ["wide", "o", 1]);
  s.hold.eyes = null;
  C.blinkNow(s, "slow", 20, () => 0.5);
  f = C.frame(s, 200, () => 0.5);
  assert.strictEqual(f.eyes.cur, "closed");
  const q = C.create(0, 0, { noblink: true });
  for (let t = 0; t < 20000; t += 50) assert.strictEqual(C.frame(q, t, () => 0.5).blink, null);
});

test("settings scale motion and nomotion freezes it", () => {
  const a = C.create(0, 0, { nomotion: true }), b = C.create(0, 0, { tailSpeed: 2 }), c = C.create(0, 0);
  let fa, fb, fc;
  for (let t = 0; t <= 2000; t += 20) { fa = C.frame(a, t, () => 0.5, [1, 1]); fb = C.frame(b, t, () => 0.5); fc = C.frame(c, t, () => 0.5); }
  assert.deepStrictEqual([fa.tail, fa.hair, fa.breath, fa.bob, fa.phase], [0, 0, 0, 0, 0]);
  assert.ok(Math.abs(fa.look[0]) < 1e-9);
  assert.ok(Math.abs(fb.phase - 2 * fc.phase) < 1e-6);
  const g = C.create(0, 0, { lipGain: 2 });
  C.apply(g, { type: "speak", t: 0, start_ms: 0, env: [0.3, 0.3, 0.3, 0.3] }, 0);
  assert.ok(Math.abs(C.frame(g, 30, () => 0.5).level - 0.6) < 1e-9);
});

test("synthetic speech, sanity, seeded rng and masks", () => {
  const env = C.sayEnv(2, 0.5, 1, () => 0.5);
  assert.strictEqual(env.length, 100);
  assert.ok(Math.max(...env) <= 0.5 && Math.max(...env) > 0.3);
  assert.deepStrictEqual(C.sanity(new Uint8Array(8)), { pixels: 2, alpha: 0, filled: 0, sum: 0, nan: false, ok: false });
  assert.strictEqual(C.sanity(new Uint8Array([10, 0, 0, 255, 0, 0, 0, 0])).ok, true);
  assert.strictEqual(C.sanity([NaN, 0, 0, 255]).nan, true);
  const r1 = C.seeded(7), r2 = C.seeded(7);
  assert.deepStrictEqual([r1(), r1()], [r2(), r2()]);
  assert.strictEqual(C.maskFor({ mask: "m.png" }, "left"), "m.png");
  assert.strictEqual(C.maskFor({ mask: { left: "l.png", right: "r.png" } }, "right"), "r.png");
  assert.strictEqual(C.maskFor({ mask: { left: "l.png" } }, "both"), null);
  assert.strictEqual(C.maskFor({}, "left"), null);
  assert.strictEqual(C.smooth(0, 0, 0), 1);
  const s = C.create(0, 0);
  C.apply(s, { type: "emote", kind: "anger" }, 0, () => 0.5);
  C.apply(s, { type: "emote", kind: "nope" }, 0, () => 0.5);
  assert.ok(s.particles.length === 4 && s.particles[0].kind === "anger");
});

test("fade swaps targets and keeps the older frame while early", () => {
  const s = { cur: "closed", prev: "closed", mix: 1 };
  C.fade(s, "a", 10, 100);
  assert.deepStrictEqual([s.prev, s.cur], ["closed", "a"]);
  assert.ok(Math.abs(s.mix - 0.1) < 1e-9);
  C.fade(s, "o", 10, 100);
  assert.deepStrictEqual([s.prev, s.cur], ["closed", "o"]);
  C.fade(s, "o", 1000, 100);
  assert.strictEqual(s.mix, 1);
});

test("speak events lip sync on the receiver clock", () => {
  const s = C.create(0, 100);
  C.apply(s, { type: "speak", t: 5000, start_ms: 5200, env: [0, 1, 1, 1, 1, 1, 0], emotion: "laugh", tag: "laugh" }, 1000, () => 0.5);
  assert.strictEqual(s.speak.start, 1300);
  assert.strictEqual(s.emotion, "laugh");
  assert.ok(s.particles.length === 6 && s.particles[0].kind === "spark");
  let f = C.frame(s, 1200, () => 0.5);
  assert.strictEqual(f.talking, true);
  assert.strictEqual(f.level, 0);
  f = C.frame(s, 1330, () => 0.5);
  assert.ok(f.level > 0.9);
  assert.strictEqual(f.mouth.cur, "laugh");
  f = C.frame(s, 2000, () => 0.5);
  assert.strictEqual(f.talking, false);
});

test("emotions pick eyes, mouth and blush and run out", () => {
  const s = C.create(0, 0);
  s.blink.next = 1e9;
  C.apply(s, { type: "emotion", emotion: "surprised", ms: 1000 }, 0, () => 0.5);
  let f;
  for (let t = 0; t <= 600; t += 20) f = C.frame(s, t, () => 0.5);
  assert.strictEqual(f.emotion, "surprised");
  assert.strictEqual(f.eyes.cur, "wide");
  assert.strictEqual(f.mouth.cur, "o");
  assert.ok(f.blush > 0.15);
  assert.ok(s.flick[0] === 0);
  for (let t = 620; t <= 2000; t += 20) f = C.frame(s, t, () => 0.5);
  assert.strictEqual(f.emotion, "neutral");
  assert.strictEqual(f.mouth.cur, "closed");
});

test("mood sets the resting face and energy", () => {
  const a = C.create(0, 0), b = C.create(0, 0);
  C.apply(a, { type: "mood", mood: "sleepy" }, 0);
  C.apply(b, { type: "mood", mood: "hyper" }, 0);
  C.apply(b, { type: "mood", mood: "evil" }, 0);
  a.blink.next = b.blink.next = 1e9;
  let fa, fb;
  for (let t = 0; t <= 1000; t += 20) { fa = C.frame(a, t, () => 0.5); fb = C.frame(b, t, () => 0.5); }
  assert.strictEqual(fa.emotion, "sleepy");
  assert.strictEqual(fa.eyes.cur, "half");
  assert.strictEqual(fb.emotion, "happy");
  assert.ok(fb.phase > fa.phase * 2);
});

test("thinking, listening and idle", () => {
  const s = C.create(0, 0);
  C.apply(s, { type: "thinking" }, 0);
  let f;
  for (let t = 0; t <= 1500; t += 20) f = C.frame(s, t, () => 0.5);
  assert.strictEqual(f.thinking, true);
  assert.ok(f.look[1] < -0.5);
  C.apply(s, { type: "idle" }, 1500);
  f = C.frame(s, 1520, () => 0.5);
  assert.strictEqual(f.thinking, false);
  C.apply(s, { type: "listening", who: "mia" }, 1520);
  for (let t = 1520; t <= 3000; t += 20) f = C.frame(s, t, () => 0.5);
  assert.strictEqual(f.listening, true);
  assert.ok(Math.abs(f.look[0] - (C.hash("mia") * 2 - 1) * 0.8) < 0.05);
  f = C.frame(s, 6000, () => 0.5);
  assert.strictEqual(f.listening, false);
});

test("reactions spawn emoji particles that fade out", () => {
  const s = C.create(0, 0);
  C.apply(s, { type: "react", emoji: "🔥" }, 0, () => 0.5);
  let f = C.frame(s, 400, () => 0.5);
  assert.ok(f.particles.length >= 1 && f.particles[0].text === "🔥");
  f = C.frame(s, 5000, () => 0.5);
  assert.strictEqual(f.particles.length, 0);
  for (let i = 0; i < 30; i++) C.apply(s, { type: "react", emoji: "x" }, 5000, () => 0.5);
  assert.ok(s.particles.length <= 40);
});

test("junk events are ignored", () => {
  const s = C.create(0, 0);
  C.apply(s, null, 0);
  C.apply(s, { type: "speak", env: "nope" }, 0);
  C.apply(s, { type: "emotion", emotion: "evil" }, 0);
  const f = C.frame(s, 10, () => 0.5);
  assert.strictEqual(f.emotion, "neutral");
});

test("warp stays put outside regions and rotates inside", () => {
  const atlas = { ears: { left: { poly: [[0, 0], [10, 0], [10, 10], [0, 10]], pivot: [5, 10] } }, tail: { poly: [[50, 0], [60, 0], [60, 40], [50, 40]], pivot: [55, 40], segments: 3 } };
  const regs = C.regions(atlas);
  assert.strictEqual(regs[1], null);
  assert.strictEqual(regs[2].bend, 1);
  const far = C.weigh(200, 200, regs, 4);
  assert.deepStrictEqual(far.w, [0, 0, 0, 0]);
  assert.deepStrictEqual(C.warp(200, 200, far, regs, [0.3, 0, 0.3, 0], 0, 0), [200, 200]);
  const tip = C.weigh(5, 0, regs, 4);
  assert.strictEqual(tip.w[0], 1);
  const moved = C.warp(5, 0, tip, regs, [Math.PI / 2, 0, 0, 0], 0, 0);
  assert.ok(Math.abs(moved[0] - 15) < 1e-9 && Math.abs(moved[1] - 10) < 1e-9);
  const edge = C.weigh(12, 5, regs, 4);
  assert.ok(edge.w[0] > 0 && edge.w[0] < 1);
  const root = C.weigh(55, 40, regs, 4);
  assert.deepStrictEqual(C.warp(55, 40, root, regs, [0, 0, 0.5, 0], 0.1, 1), [55, 40]);
});

test("eye layouts and fitting", () => {
  const rects = { left: [10, 10, 4, 4], right: [30, 12, 4, 4] };
  assert.deepStrictEqual(C.eyeDraws({ eyes: { rects, states: { open: "e.png" } } }, "open"), [["e.png", [10, 10, 24, 6], "both"]]);
  assert.deepStrictEqual(C.eyeDraws({ eyes: { rects, split: true, states: { open: "e.png" } } }, "open"), [["e.png", rects.left, "left"], ["e.png", rects.right, "right"]]);
  assert.deepStrictEqual(C.eyeDraws({ eyes: { rects, states: { open: { left: "l.png", right: "r.png" } } } }, "open"), [["l.png", rects.left, "left"], ["r.png", rects.right, "right"]]);
  assert.deepStrictEqual(C.eyeDraws({ eyes: { rects, states: {} } }, "open"), []);
  assert.deepStrictEqual(C.fit(200, 100, 100, 100, 1, true), { k: 1, x: 50, y: 0 });
  assert.deepStrictEqual(C.fit(50, 50, 100, 100, 0.5, false), { k: 0.5, x: 0, y: 0 });
});

test("url params", () => {
  const p = C.params("?transparent=1&scale=9&w=1280&h=720&fps=2&mirror=1&bg=%23ff0000&debug=1&token=a%2Bb&lag=-50");
  assert.deepStrictEqual([p.transparent, p.scale, p.w, p.h, p.fps, p.mirror, p.bg, p.debug, p.token, p.lag, p.gl], [true, 4, 1280, 720, 5, true, "#ff0000", true, "a+b", -50, true]);
  const d = C.params("?bg=red;x&gl=0");
  assert.deepStrictEqual([d.transparent, d.scale, d.w, d.fps, d.bg, d.lag, d.gl], [false, 1, 0, 60, "#1b1d23", 150, false]);
});

test("debug url flags", () => {
  const p = C.params("?debug=2&mask=1&poly=1&fpsgraph=1&log=1&seed=42&noblink=1&nomotion=1&selftest=1&menu=1&preset=calm");
  assert.deepStrictEqual([p.debug, p.verbose, p.mask, p.poly, p.fpsgraph, p.log, p.seed, p.noblink, p.nomotion, p.selftest, p.menu, p.preset],
    [true, true, true, true, true, true, 42, true, true, true, true, "calm"]);
  const d = C.params("?debug=1");
  assert.deepStrictEqual([d.debug, d.verbose, d.seed, d.menu], [true, false, null, false]);
});

test("menu helpers", () => {
  global.localStorage = { data: {}, getItem(k) { return this.data[k] || null; }, setItem(k, v) { this.data[k] = v; }, removeItem(k) { delete this.data[k]; } };
  const mod = require("../ui/avatar-menu.js");
  const M = mod.AvatarMenuParts;
  assert.deepStrictEqual(M.tagged("ok [giggle] hi"), { emotion: "happy", tag: "giggle" });
  assert.strictEqual(M.tagged("plain"), null);
  assert.deepStrictEqual(M.preset('{"cfg":{"tailAmp":2}}'), { cfg: { tailAmp: 2 } });
  localStorage.setItem("cinder.avatar.presets", JSON.stringify({ calm: { cfg: { breath: 0.5 } } }));
  assert.deepStrictEqual(M.preset("calm"), { cfg: { breath: 0.5 } });
  assert.strictEqual(M.preset("nope"), null);
  assert.strictEqual(M.preset("{bad"), null);
  assert.strictEqual(mod.AvatarMenu({ C, P: { transparent: true, menu: false } }), null);
});

test("an exclude polygon keeps neighbouring pixels from moving with the region", () => {
  const atlas = { tail: { poly: [[0, 0], [40, 0], [40, 100], [0, 100]], pivot: [20, 100], exclude: [[[41, 0], [100, 0], [100, 100], [41, 100]]], fall: 6 } };
  const regs = C.regions(atlas);
  const inTail = C.weigh(20, 50, regs, 36);
  const nextDoor = C.weigh(44, 50, regs, 36);
  const farther = C.weigh(70, 50, regs, 36);
  assert.ok(inTail.w[2] > 0.9);
  assert.equal(nextDoor.w[2], 0);
  assert.equal(farther.w[2], 0);
});

test("thinking tilts the head clearly and the slider scales it", () => {
  const run = (cfg) => {
    const s = C.create(0, 0);
    if (cfg) Object.assign(s.cfg || (s.cfg = {}), cfg);
    C.apply(s, { type: "thinking" }, 0);
    let f;
    for (let t = 0; t <= 2000; t += 20) f = C.frame(s, t, () => 0.5);
    return f.tilt;
  };
  const base = run(null);
  assert.ok(Math.abs(base) > 0.1, "tilt " + base);
});

test("moods show on the resting face: sleepy yawns, droops and snores, curious tilts, hyper bounces", () => {
  const sl = C.create(0, 0), cu = C.create(0, 0), hy = C.create(0, 0), ne = C.create(0, 0);
  C.apply(sl, { type: "mood", mood: "sleepy" }, 0);
  C.apply(cu, { type: "mood", mood: "curious" }, 0);
  C.apply(hy, { type: "mood", mood: "hyper" }, 0);
  let yawned = false, zs = 0, f, fc, fh, fn, bobs = [];
  for (let t = 0; t <= 60000; t += 20) {
    f = C.frame(sl, t, () => 0.5);
    if (f.yawning) { yawned = true; assert.strictEqual(f.eyes.cur, "closed"); }
    zs = Math.max(zs, f.particles.filter(p => p.text === "z").length);
    fc = C.frame(cu, t, () => 0.5); fh = C.frame(hy, t, () => 0.5); fn = C.frame(ne, t, () => 0.5);
    bobs.push(fh.bob);
  }
  assert.ok(yawned, "sleepy yawns now and then");
  assert.ok(zs > 0, "sleepy floats a z");
  assert.ok(f.ears[1] < fn.ears[1], "sleepy ears droop");
  assert.ok(fc.tilt > fn.tilt + 0.04, "curious tilts her head");
  assert.ok(Math.min(...bobs) < Math.min(...bobs.slice(0, 1)) - 0.003, "hyper bounces");
  C.apply(sl, { type: "speak", t: 60000, start_ms: 60000, env: [0.5, 0.5, 0.5], emotion: "neutral" }, 60000);
  f = C.frame(sl, 60010, () => 0.5);
  assert.strictEqual(f.yawning, false);
});

test("an emotion event changes eyes, mouth and ears over the mood", () => {
  const s = C.create(0, 0);
  C.apply(s, { type: "mood", mood: "sleepy" }, 0);
  s.blink.next = 1e9;
  let f;
  for (let t = 0; t <= 400; t += 20) f = C.frame(s, t, () => 0.5);
  const ears = f.ears[1];
  C.apply(s, { type: "emotion", emotion: "surprised", ms: 3000 }, 400);
  for (let t = 400; t <= 1400; t += 20) f = C.frame(s, t, () => 0.5);
  assert.strictEqual(f.emotion, "surprised");
  assert.strictEqual(f.eyes.cur, "wide");
  assert.strictEqual(f.mouth.cur, "o");
  assert.ok(f.ears[1] > ears + 0.05);
});

test("outfit files come only from the atlas map with a strict name", () => {
  const atlas = { outfits: { hoodie: "base.png", wine: "base-wine.png", sneaky: "../etc.png", odd: "x.svg" } };
  assert.strictEqual(C.outfitFile(atlas, "wine"), "base-wine.png");
  assert.strictEqual(C.outfitFile(atlas, "hoodie"), "base.png");
  assert.strictEqual(C.outfitFile(atlas, "sneaky"), null);
  assert.strictEqual(C.outfitFile(atlas, "odd"), null);
  assert.strictEqual(C.outfitFile(atlas, "forest"), null);
  assert.strictEqual(C.outfitFile(atlas, "__proto__"), null);
  assert.strictEqual(C.outfitFile(atlas, "constructor"), null);
  assert.strictEqual(C.outfitFile(atlas, "Wine"), null);
  assert.strictEqual(C.outfitFile({}, "wine"), null);
  assert.strictEqual(C.outfitFile(null, "wine"), null);
  assert.strictEqual(C.outfitFile(atlas, 5), null);
});

test("every outfit in outfits.json has a strict file name and a thumbnail", () => {
  const fs = require("fs");
  const path = require("path");
  const dir = path.join(__dirname, "..", "ui", "outfits");
  const list = JSON.parse(fs.readFileSync(path.join(dir, "outfits.json"), "utf8")).outfits;
  assert.ok(list.length >= 27);
  const atlas = { outfits: Object.fromEntries(list.map(o => [o.name, o.file])) };
  for (const o of list) {
    assert.match(o.name, /^[a-z]{3,16}$/);
    assert.strictEqual(C.outfitFile(atlas, o.name), o.file);
    assert.ok(fs.existsSync(path.join(dir, o.name + ".webp")), o.name);
  }
});
