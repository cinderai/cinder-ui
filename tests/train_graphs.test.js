"use strict";
const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const src = fs.readFileSync(path.join(__dirname, "..", "ui", "app.js"), "utf8");
const head = src.slice(0, src.indexOf('(function(){\n"use strict";\nvar base='));
const G = new Function(head + "\nreturn TrainGraphs;")();

const quietWindow = { start: 4, hours: 4, days: [false, true, true, true, false, false, false] };
const wrapWindow = { start: 22, hours: 4, days: [false, false, false, false, false, false, true] };

function flat(v) {
  return Array.from({ length: 7 }, () => Array.from({ length: 24 }, () => v));
}

test("the script has the helpers before the main closure", () => {
  assert.ok(head.length > 500);
  assert.strictEqual(typeof G.heatCells, "function");
});

test("heat colors run dark to ember and stay inside range", () => {
  assert.strictEqual(G.heatColor(0, 10), "rgb(28,32,41)");
  assert.strictEqual(G.heatColor(10, 10), "rgb(255,138,61)");
  assert.strictEqual(G.heatColor(99, 10), "rgb(255,138,61)");
  assert.strictEqual(G.heatColor(-4, 10), "rgb(28,32,41)");
  assert.strictEqual(G.heatColor(5, 0), "rgb(28,32,41)");
  const mid = G.heatColor(2.5, 10).match(/\d+/g).map(Number);
  assert.ok(mid[0] > 28 && mid[0] < 255);
});

test("quiet window cells match the days and hours", () => {
  const cells = G.heatCells(flat(1), quietWindow, null, null);
  assert.strictEqual(cells.length, 168);
  const lit = cells.filter(c => c.quiet);
  assert.strictEqual(lit.length, 12);
  assert.ok(lit.every(c => [1, 2, 3].includes(c.d) && c.h >= 4 && c.h < 8));
  assert.ok(cells.every(c => !c.busy && !c.now));
});

test("a window that wraps past midnight spills into the next day", () => {
  const lit = G.heatCells(flat(1), wrapWindow, null, null).filter(c => c.quiet).map(c => c.d + ":" + c.h);
  assert.deepStrictEqual(lit, ["0:0", "0:1", "6:22", "6:23"]);
});

test("sunday night wraps around to monday morning", () => {
  assert.strictEqual(G.inWindow(wrapWindow, 0, 1), true);
  assert.strictEqual(G.inWindow(wrapWindow, 0, 2), false);
  assert.strictEqual(G.inWindow(wrapWindow, 5, 23), false);
  assert.strictEqual(G.inWindow(null, 0, 0), false);
});

test("the current hour is marked once", () => {
  const cells = G.heatCells(flat(0), null, null, { dow: 2, hour: 14 });
  const now = cells.filter(c => c.now);
  assert.strictEqual(now.length, 1);
  assert.deepStrictEqual([now[0].d, now[0].h], [2, 14]);
});

test("outline only draws the outer edge of the window", () => {
  const cells = G.heatCells(flat(0), { start: 4, hours: 2, days: [true, true, false, false, false, false, false] }, null, null);
  const e = G.edges(cells, "quiet", 10);
  assert.strictEqual(e.length, 2 + 2 + 2 + 2);
  assert.strictEqual(G.edges(cells, "busy", 10).length, 0);
  const single = G.edges(G.heatCells(flat(0), { start: 4, hours: 1, days: [false, false, true, false, false, false, false] }, null, null), "quiet", 10);
  assert.strictEqual(single.length, 4);
});

test("hour bars scale to the tallest and shade the window hours", () => {
  const profile = Array.from({ length: 24 }, (_, h) => h === 10 ? 8 : 2);
  const bars = G.hourBars(profile, { start: 22, hours: 4, days: [] }, 240, 100);
  assert.strictEqual(bars.length, 24);
  assert.strictEqual(bars[10].h, 100);
  assert.strictEqual(bars[0].h, 25);
  assert.deepStrictEqual(bars.filter(b => b.shaded).map(b => b.hour), [0, 1, 22, 23]);
  assert.ok(bars.every(b => b.y + b.h === 100));
  const empty = G.hourBars(Array(24).fill(0), null, 240, 100);
  assert.ok(empty.every(b => b.h === 0 && !b.shaded));
});

test("timeline bars and run marks line up with the days", () => {
  const daily = Array(28).fill(0);
  daily[27] = 40;
  daily[3] = 10;
  const runs = [{ day: 3, outcome: "promoted", ts: 1 }, { day: 27, outcome: "rejected", ts: 2 }, { day: 30, outcome: "aborted", ts: 3 }, { day: null, outcome: "failed", ts: 4 }];
  const t = G.dayBars(daily, runs, 280, 100);
  assert.strictEqual(t.bars.length, 28);
  assert.strictEqual(t.max, 40);
  assert.strictEqual(t.bars[27].h, 100);
  assert.strictEqual(t.bars[3].h, 25);
  assert.strictEqual(t.marks.length, 2);
  assert.deepStrictEqual(t.marks.map(m => m.color), [G.OUTCOME.promoted, G.OUTCOME.rejected]);
  assert.strictEqual(t.marks[0].x, 35);
  assert.strictEqual(G.dayBars([], [], 100, 50).bars.length, 0);
});

test("day labels count forward across month and year ends", () => {
  assert.strictEqual(G.dayLabel("2026-01-20", 0), "Jan 20");
  assert.strictEqual(G.dayLabel("2026-01-20", 12), "Feb 1");
  assert.strictEqual(G.dayLabel("2025-12-30", 3), "Jan 2");
});

test("confidence says still learning under two weeks", () => {
  assert.deepStrictEqual(G.confidence(0.6, true), { text: "still learning", kind: "warn", pct: 15 });
  assert.deepStrictEqual(G.confidence(6, false), { text: "learned", kind: "ok", pct: 100 });
  assert.strictEqual(G.confidence(undefined, true).pct, 0);
});

test("peak finds the hottest slot", () => {
  const h = flat(1);
  h[4][9] = 7;
  assert.strictEqual(G.peak(h), 7);
});
