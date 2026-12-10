"use strict";
const test = require("node:test");
const assert = require("node:assert");
const C = require("../ui/avatar-core.js");
const P = require("../ui/activity.js");

const SSE = [
  'data: {"t":1764900000000,"type":"mood","mood":"sleepy"}',
  'data: {"t":1764900000000,"type":"scene","scene":"goth","transition":"cut","ms":0,"source":"auto"}',
  'data: {"t":1764900000000,"type":"idle"}',
];

function settle(s, from, to, step) { let f; for (let t = from; t <= to; t += step || 20) f = C.frame(s, t, () => 0.5); return f; }

test("the mood the bot replays on connect still reaches a face that loads late", () => {
  let now = 0;
  const memo = P.memo(() => now);
  for (const line of SSE) memo.keep(JSON.parse(line.slice(6)));
  now = 9000;
  const s = C.create(0, 0), got = [];
  memo.replay(ev => { got.push(ev.type); C.apply(s, ev, 0, () => 0.5); });
  assert.deepStrictEqual(got, ["mood", "scene", "idle"]);
  s.blink.next = 1e9;
  const f = settle(s, 0, 1000);
  assert.strictEqual(f.emotion, "sleepy");
  assert.strictEqual(f.eyes.cur, "half");
});

test("a short emotion is replayed only while it still holds", () => {
  let now = 0;
  const memo = P.memo(() => now);
  memo.keep({ t: 1, type: "emotion", emotion: "happy", ms: 3500 });
  now = 1000;
  assert.deepStrictEqual(memo.replay(() => {}).map(e => e.type), ["emotion"]);
  now = 5000;
  assert.deepStrictEqual(memo.replay(() => {}), []);
});

function moodFrame(mood) {
  const s = C.create(0, 0);
  C.apply(s, { t: 0, type: "mood", mood }, 0);
  s.blink.next = 1e9;
  const frames = [];
  for (let t = 0; t <= 3000; t += 20) frames.push(C.frame(s, t, () => 0.5));
  return frames;
}

test("every mood the bot sends looks different from no mood", () => {
  const base = moodFrame(null).at(-1);
  const want = { sleepy: "half", hyper: "happy", smug: "half", sassy: "half", curious: "open", chaotic: "happy", soft: "happy" };
  for (const mood of ["sleepy", "hyper", "smug", "sassy", "curious", "chaotic", "soft"]) {
    const fs = moodFrame(mood), f = fs.at(-1);
    assert.strictEqual(f.eyes.cur, want[mood], mood + " eyes");
    const moved = Math.abs(f.tilt - base.tilt) > 0.02 || Math.abs(f.ears[1] - base.ears[1]) > 0.02 || f.blush > base.blush + 0.1 || Math.min(...fs.map(x => x.bob)) < Math.min(...moodFrame(null).map(x => x.bob)) - 0.003;
    assert.ok(moved || f.eyes.cur !== base.eyes.cur, mood + " changes nothing visible");
  }
});

test("emotion events from the face layer change eyes and mouth", () => {
  const want = { happy: ["happy", "smile"], sad: ["sad", "sad"], laugh: ["happy", "laugh"], surprised: ["wide", "o"], annoyed: ["half", "sad"], sleepy: ["half", "closed"], smug: ["half", "smile"] };
  for (const [emotion, [eyes, mouth]] of Object.entries(want)) {
    const s = C.create(0, 0);
    s.blink.next = 1e9;
    settle(s, 0, 200);
    C.apply(s, { t: 200, type: "emotion", emotion, ms: 3500 }, 200, () => 0.5);
    const f = settle(s, 200, 900);
    assert.strictEqual(f.emotion, emotion);
    assert.strictEqual(f.eyes.cur, eyes, emotion + " eyes");
    assert.strictEqual(f.mouth.cur, mouth, emotion + " mouth");
  }
});

test("speech carries the face the bot picked", () => {
  const s = C.create(0, 0);
  C.apply(s, { t: 0, type: "speak", text_len: 10, emotion: "sad", env: Array(100).fill(0.5), start_ms: 0 }, 0, () => 0.5);
  const f = settle(s, 0, 400);
  assert.strictEqual(f.emotion, "sad");
  assert.ok(f.talking);
});

const fs = require("node:fs");
const path = require("node:path");

function atlasAt(dir) { return JSON.parse(fs.readFileSync(path.join(dir, "atlas.json"), "utf8")); }
const LIVE = fs.existsSync("/tmp/cinder-art/atlas.json") ? "/tmp/cinder-art" : null;

test("hit regions: ears, tail, nose, cheeks and head only, nothing on the body", () => {
  for (const dir of [path.join(__dirname, "fixtures", "avatar"), LIVE].filter(Boolean)) {
    const a = atlasAt(dir), regs = C.regions(a), W = a.size[0], H = a.size[1];
    const centroid = r => r.poly.reduce((m, p) => [m[0] + p[0] / r.poly.length, m[1] + p[1] / r.poly.length], [0, 0]);
    if (regs[0]) assert.strictEqual(C.hitPart(a, regs, ...centroid(regs[0])), "ear_left", dir);
    if (regs[1]) assert.strictEqual(C.hitPart(a, regs, ...centroid(regs[1])), "ear_right", dir);
    if (regs[2]) assert.strictEqual(C.hitPart(a, regs, ...regs[2].poly[Math.floor(regs[2].poly.length / 2)]), "tail", dir);
    const r = a.eyes.rects, e = a.eyes.rect || [r.left[0], r.left[1], r.right[0] + r.right[2] - r.left[0], r.left[3]], m = a.mouth.rect;
    assert.strictEqual(C.hitPart(a, regs, m[0] + m[2] / 2, (e[1] + e[3] + m[1]) / 2), "nose", dir);
    assert.strictEqual(C.hitPart(a, regs, e[0] + e[2] / 2, e[1] - H * 0.08), "head", dir);
    if (a.blush) {
      const b = a.blush.rect;
      assert.strictEqual(C.hitPart(a, regs, b[0] + 4, b[1] + b[3] / 2), "cheek_left", dir);
      assert.strictEqual(C.hitPart(a, regs, b[0] + b[2] - 4, b[1] + b[3] / 2), "cheek_right", dir);
    }
    assert.strictEqual(C.hitPart(a, regs, W / 2, H * 0.95), null, dir + " chest");
    assert.strictEqual(C.hitPart(a, regs, W / 2, H * 0.8), null, dir + " body");
  }
});

test("gestures: tap boops, drag on an ear grabs, stroking the head pets, fast taps tickle", () => {
  assert.strictEqual(C.classify({ part: "nose", moved: 2, taps: 1 }), "boop");
  assert.strictEqual(C.classify({ part: "ear_left", moved: 30, taps: 1 }), "grab");
  assert.strictEqual(C.classify({ part: "head", moved: 80, taps: 1 }), "pet");
  assert.strictEqual(C.classify({ part: "cheek_left", moved: 2, taps: 4 }), "tickle");
  assert.strictEqual(C.classify({ part: "cheek_left", moved: 90, taps: 1 }), null);
  assert.strictEqual(C.classify({ part: "chest", moved: 0, taps: 1 }), null);
});

test("a grabbed tail follows the hand, then springs back and settles", () => {
  const s = C.create(0, 0, { nomotion: false });
  C.hold(s, "tail", 0.5);
  let f;
  for (let t = 0; t <= 500; t += 16) f = C.frame(s, t, () => 0.5);
  assert.ok(s.pull[2].a > 0.45);
  C.hold(s, "tail", null);
  let crossed = false;
  for (let t = 516; t <= 1500; t += 16) { f = C.frame(s, t, () => 0.5); if (s.pull[2].a < 0) crossed = true; }
  assert.ok(crossed, "it swings past the middle");
  for (let t = 1516; t <= 6000; t += 16) f = C.frame(s, t, () => 0.5);
  assert.ok(Math.abs(s.pull[2].a) < 0.01);
});

test("touch events from other viewers move her and change her face", () => {
  const s = C.create(0, 0);
  s.blink.next = 1e9;
  C.frame(s, 0, () => 0.5);
  C.apply(s, { type: "touch", part: "ear_right", kind: "grab", who: "mia", a: 0.8 }, 10, () => 0.5);
  let f = C.frame(s, 100, () => 0.5);
  assert.strictEqual(f.emotion, "annoyed");
  assert.ok(Math.abs(s.pull[1].a) > 0.05);
  C.apply(s, { type: "touch", part: "head", kind: "pet", who: "mia" }, 2000, () => 0.5);
  for (let t = 2000; t <= 2600; t += 20) f = C.frame(s, t, () => 0.5);
  assert.strictEqual(f.emotion, "happy");
  assert.ok(s.perk < -0.2, "ears relax " + s.perk);
  C.apply(s, { type: "touch", part: "chest", kind: "boop" }, 3000, () => 0.5);
  assert.strictEqual(C.frame(s, 3100, () => 0.5).emotion, "happy");
});

test("the outfit she wears is replayed to a face that loads late, and the newest one wins", () => {
  const memo = P.memo(() => 0);
  memo.keep({ t: 1, type: "outfit", outfit: "wine", ms: 0 });
  memo.keep({ t: 2, type: "scene", scene: "goth", transition: "cut", ms: 0 });
  memo.keep({ t: 3, type: "outfit", outfit: "pajamas", ms: 0 });
  const got = memo.replay(() => {});
  assert.deepStrictEqual(got.map(e => e.type), ["scene", "outfit"]);
  assert.strictEqual(got[1].outfit, "pajamas");
});
