"use strict";
const test = require("node:test");
const assert = require("node:assert");
const P = require("../ui/activity.js");

test("layout mode by window size", () => {
  assert.strictEqual(P.layoutMode(390, 844), "stack");
  assert.strictEqual(P.layoutMode(320, 568), "stack");
  assert.strictEqual(P.layoutMode(844, 390), "rail");
  assert.strictEqual(P.layoutMode(568, 320), "rail");
  assert.strictEqual(P.layoutMode(1280, 720), "stack");
  assert.strictEqual(P.layoutMode(480, 200), "pip");
  assert.strictEqual(P.layoutMode(220, 400), "pip");
  assert.strictEqual(P.layoutMode(0, 0), "stack");
});

test("face fits inside its box and keeps the aspect", () => {
  assert.deepStrictEqual(P.fitBox(896, 1152, 896, 1152), { w: 896, h: 1152 });
  const tall = P.fitBox(300, 2000, 896, 1152);
  assert.strictEqual(tall.w, 300);
  assert.ok(Math.abs(tall.w / tall.h - 896 / 1152) < 0.01);
  const wide = P.fitBox(2000, 300, 896, 1152);
  assert.strictEqual(wide.h, 300);
  assert.deepStrictEqual(P.fitBox(0, 100, 896, 1152), { w: 0, h: 0 });
});

test("device pixel ratio is capped at 2", () => {
  assert.strictEqual(P.capDpr(3.5), 2);
  assert.strictEqual(P.capDpr(1.5), 1.5);
  assert.strictEqual(P.capDpr(0.5), 1);
  assert.strictEqual(P.capDpr(NaN), 1);
  assert.strictEqual(P.capDpr(undefined), 1);
});

test("buffer scale never makes a huge canvas", () => {
  for (const h of [100, 400, 700, 1152, 2000, 4000]) {
    for (const d of [1, 2, 3, 4]) {
      const s = P.bufferScale(h, d);
      assert.ok(s >= 0.25 && s <= 1);
      assert.ok(896 * s * 1152 * s <= P.MAX_PIXELS * 1.0001);
    }
  }
  assert.ok(P.bufferScale(500, 3) <= P.bufferScale(500, 2) + 1e-9);
  assert.strictEqual(P.bufferScale(300, 1), 0.25);
  assert.ok(P.bufferScale(600, 2) > P.bufferScale(600, 1));
});

test("fps drops on phones, pip and reduced motion", () => {
  assert.strictEqual(P.fpsFor({}), 60);
  assert.strictEqual(P.fpsFor({ coarse: true }), 30);
  assert.strictEqual(P.fpsFor({ mode: "pip" }), 30);
  assert.strictEqual(P.fpsFor({ reduce: true, coarse: true }), 15);
});

test("rendering only when visible on the face tab", () => {
  assert.strictEqual(P.shouldRender(false, "face"), true);
  assert.strictEqual(P.shouldRender(true, "face"), false);
  assert.strictEqual(P.shouldRender(false, "chat"), false);
  assert.strictEqual(P.shouldRender(false, "screen"), false);
});

test("frame polling stops when hidden or off the screen tab", () => {
  assert.strictEqual(P.frameDelay(false, "screen", "live", false), 700);
  assert.strictEqual(P.frameDelay(false, "screen", "hidden", false), 700);
  assert.strictEqual(P.frameDelay(false, "screen", "live", true), 500);
  assert.strictEqual(P.frameDelay(true, "screen", "live", false), null);
  assert.strictEqual(P.frameDelay(false, "face", "live", false), null);
  assert.strictEqual(P.frameDelay(false, "screen", "off", false), null);
  assert.strictEqual(P.frameDelay(false, "screen", "locked", false), null);
});

test("tap target check", () => {
  assert.strictEqual(P.minTap("stack"), 44);
  assert.strictEqual(P.minTap("pip"), 32);
  assert.deepStrictEqual(P.tapProblems([{ name: "a", w: 100, h: 44 }], "stack"), []);
  assert.strictEqual(P.tapProblems([{ name: "a", w: 100, h: 43 }], "stack").length, 1);
  assert.strictEqual(P.tapProblems([{ name: "a", w: 30, h: 44 }], "rail").length, 1);
  assert.deepStrictEqual(P.tapProblems([{ name: "a", w: 60, h: 32 }], "pip"), []);
});

test("inside and overlap", () => {
  const r = (l, t, rr, b) => ({ left: l, top: t, right: rr, bottom: b });
  assert.ok(P.inside(r(0, 0, 320, 568), 320, 568));
  assert.ok(!P.inside(r(0, 0, 330, 568), 320, 568));
  assert.ok(!P.inside(r(0, -5, 100, 50), 320, 568));
  assert.ok(P.overlap(r(0, 0, 100, 100), r(50, 50, 150, 150)));
  assert.ok(!P.overlap(r(0, 0, 100, 100), r(100, 0, 200, 100)));
});

test("camera tile rules", () => {
  assert.strictEqual(P.camEligible("screen", "stack"), true);
  assert.strictEqual(P.camEligible("chat", "rail"), true);
  assert.strictEqual(P.camEligible("face", "stack"), false);
  assert.strictEqual(P.camEligible("test", "stack"), false);
  assert.strictEqual(P.camEligible("screen", "pip"), false);
  assert.strictEqual(P.shouldRender(false, "screen", true), true);
  assert.strictEqual(P.shouldRender(true, "screen", true), false);
  assert.strictEqual(P.fpsFor({ tile: true }), 30);
  assert.deepStrictEqual(P.camPlace(null, 400, 600, 100, 130, 8), { x: 8, y: 8 });
  assert.deepStrictEqual(P.camPlace({ fx: 1, fy: 1 }, 400, 600, 100, 130, 8), { x: 300, y: 470 });
  assert.deepStrictEqual(P.camPlace({ fx: 9, fy: -3 }, 400, 600, 100, 130, 8), { x: 300, y: 0 });
  assert.deepStrictEqual(P.camClamp(-20, 999, 400, 600, 100, 130), { x: 0, y: 470 });
  assert.deepStrictEqual(P.camClamp(5, 5, 50, 50, 100, 130), { x: 0, y: 0 });
  const f = P.camFrac(150, 235, 400, 600, 100, 130);
  assert.deepStrictEqual(P.camPlace(f, 400, 600, 100, 130, 8), { x: 150, y: 235 });
});

const sps = [0x67, 0x42, 0xe0, 0x1f, 0xda, 0x01, 0x40];
const keyAu = Uint8Array.from([0, 0, 0, 1, 9, 0xf0, 0, 0, 0, 1, ...sps, 0, 0, 0, 1, 0x68, 0xce, 0x3c, 0x80, 0, 0, 1, 0x65, 0x88, 0x84, 7]);
const deltaAu = Uint8Array.from([0, 0, 0, 1, 9, 0xf0, 0, 0, 1, 0x41, 0x9a, 5, 5]);

test("splits h264 access units into nals", () => {
  const nals = P.splitNals(keyAu);
  assert.deepStrictEqual(nals.map((n) => n.type), [9, 7, 8, 5]);
  assert.deepStrictEqual(Array.from(keyAu.subarray(nals[1].start, nals[1].end)), sps);
  assert.strictEqual(keyAu[nals[3].start], 0x65);
  assert.deepStrictEqual(P.splitNals(Uint8Array.from([1, 2, 3])), []);
  assert.deepStrictEqual(P.splitNals(new Uint8Array(0)), []);
});

test("reads the codec string out of the sps", () => {
  assert.strictEqual(P.codecOf(Uint8Array.from(sps)), "avc1.42e01f");
  assert.strictEqual(P.codecOf(Uint8Array.from([0x67, 0x64, 0x00, 0x28])), "avc1.640028");
  assert.strictEqual(P.codecOf(Uint8Array.from([0x67, 1])), "");
  assert.strictEqual(P.codecOf(null), "");
  const key = P.auInfo(keyAu);
  assert.strictEqual(key.key, true);
  assert.strictEqual(key.codec, "avc1.42e01f");
  const delta = P.auInfo(deltaAu);
  assert.strictEqual(delta.key, false);
  assert.strictEqual(delta.sps, null);
  assert.strictEqual(delta.codec, "");
});

test("unpacks socket messages", () => {
  const msg = new Uint8Array(1 + keyAu.length);
  msg[0] = 1;
  msg.set(keyAu, 1);
  const got = P.unpackFrame(msg.buffer);
  assert.strictEqual(got.key, true);
  assert.deepStrictEqual(Array.from(got.au), Array.from(keyAu));
  assert.strictEqual(P.unpackFrame(Uint8Array.from([0, 1])), null);
  assert.strictEqual(P.unpackFrame(Uint8Array.from([0, ...deltaAu])).key, false);
});

test("stream only runs while the screen tab is watched", () => {
  assert.strictEqual(P.wantStream(false, "screen", "live"), true);
  assert.strictEqual(P.wantStream(false, "screen", "hidden"), true);
  assert.strictEqual(P.wantStream(true, "screen", "live"), false);
  assert.strictEqual(P.wantStream(false, "face", "live"), false);
  assert.strictEqual(P.wantStream(false, "chat", "live"), false);
  assert.strictEqual(P.wantStream(false, "screen", "off"), false);
  assert.strictEqual(P.wantStream(false, "screen", "locked"), false);
});

test("reconnect backoff and what to do when the socket closes", () => {
  assert.deepStrictEqual([0, 1, 2, 3, 4, 9].map(P.backoff), [500, 1000, 2000, 4000, 8000, 8000]);
  assert.strictEqual(P.closeAction(4401, 1, false), "refresh");
  assert.strictEqual(P.closeAction(4403, 1, true), "give up");
  assert.strictEqual(P.closeAction(1006, 1, false), "retry");
  assert.strictEqual(P.closeAction(1006, 4, false), "give up");
  assert.strictEqual(P.closeAction(1006, 9, true), "retry");
});
