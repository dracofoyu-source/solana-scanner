const test = require("node:test");
const assert = require("node:assert");
const { boxLines, LABEL } = require("../../extension/format.js");

const base = { known: true, mint: "M", name: "Goose", symbol: "GOOSE", created: 1000, age_min: 12, instant: false,
  graduated_at: null, peak_m5: 40, last_m5: 12, last_h1: 90, dead: false, trades_saved: 0, trade_fetches: 0,
  snapshots: 5, graded: 0, grades: [] };

test("tracker not running", () => {
  assert.deepStrictEqual(boxLines({ ok: false }), ["Tracker not running"]);
});

test("coin the tracker never saw", () => {
  assert.deepStrictEqual(boxLines({ ok: true, data: { known: false, mint: "M" } }),
    ["Not recorded by the tracker (launched before it started, or not a pump.fun launch).", LABEL]);
});

test("fresh coin", () => {
  assert.deepStrictEqual(boxLines({ ok: true, data: base }), [
    "GOOSE (Goose)", "Launched 12 min ago", "Not graduated", "Busiest 5 min: 40 trades", "Trades saved: 0",
    "Snapshots: 5", "24 h grade: comes 25.5 h after launch", LABEL]);
});

test("copycat instant coin, graduated at launch, older", () => {
  const lines = boxLines({ ok: true, data: { ...base, instant: true, graduated_at: 1000.4, age_min: 200 } });
  assert.ok(lines.includes("Launched 3.3 h ago"));
  assert.ok(lines.includes("Copycat instant coin (creator bought the whole curve at launch)"));
  assert.ok(lines.includes("Graduated at launch"));
});

test("graduated later", () => {
  assert.ok(boxLines({ ok: true, data: { ...base, graduated_at: 1000 + 9 * 60 } }).includes("Graduated 9 min after launch"));
});

test("graded runner and graded non-runner", () => {
  const ran = { ...base, age_min: 1600, graded: 1, grades: [
    { moment: 2, runner: false, mins_to_10x: null, peak_x: 6.1, p24: 0.2 },
    { moment: 5, runner: true, mins_to_10x: 18, peak_x: 14.2, p24: 0.3 }] };
  assert.ok(boxLines({ ok: true, data: ran }).includes("24 h grade: ran 10x after the 5-min mark, in 18 min (best 14.2x)"));
  const flat = { ...base, age_min: 1600, graded: 1, grades: [{ moment: 2, runner: false, mins_to_10x: null, peak_x: 1.8, p24: 0.1 }] };
  assert.ok(boxLines({ ok: true, data: flat }).includes("24 h grade: no 10x (best 1.8x after the 2-min mark)"));
});

test("incomplete, never traded, stayed quiet", () => {
  assert.ok(boxLines({ ok: true, data: { ...base, graded: 2, age_min: 1600 } }).includes("24 h grade: history incomplete"));
  assert.ok(boxLines({ ok: true, data: { ...base, graded: 1, age_min: 1600, grades: [] } }).includes("24 h grade: never traded"));
  assert.ok(boxLines({ ok: true, data: { ...base, graded: 0, age_min: 1600 } }).includes("24 h grade: not graded (it stayed quiet)"));
  // a coin that is a grading candidate (graduated / trades saved) but isn't graded yet must not say "stayed quiet"
  assert.ok(boxLines({ ok: true, data: { ...base, graded: 0, age_min: 1600, graduated_at: 1240 } }).includes("24 h grade: not done yet"));
  assert.ok(boxLines({ ok: true, data: { ...base, graded: 0, age_min: 1600, trades_saved: 300 } }).includes("24 h grade: not done yet"));
  assert.ok(boxLines({ ok: true, data: { ...base, age_min: 3 * 24 * 60 } }).includes("Launched 3 days ago"));
});

const { statusLines } = require("../../extension/format.js");

test("pop-up status lines", () => {
  assert.deepStrictEqual(statusLines({ ok: false }), ["Tracker not running", "Start it with start_tracker.ps1"]);
  assert.deepStrictEqual(
    statusLines({ ok: true, data: { running: true, coins_total: 9000, coins_last_hour: 1300, coins_24h: 8800,
      last_launch: 1000, now: 1090 } }),
    ["Tracker is running", "Coins in the last hour: 1300", "Coins in the last 24 h: 8800",
     "Coins recorded in total: 9000", "Last launch seen: 2 min ago"]);
});

test("spot-check (audit) grades are labelled as such", () => {
  const audited = { ...base, age_min: 2400, graded: 1, grades: [
    { moment: 2, runner: false, mins_to_10x: null, peak_x: 3, p24: 0.2, audit: true }] };
  assert.ok(boxLines({ ok: true, data: audited }).includes("24 h spot-check grade: no 10x (best 3x after the 2-min mark)"));
});

test("extension updated: tell the owner to refresh, not that the tracker stopped", () => {
  assert.deepStrictEqual(boxLines({ ok: false, reloaded: true }), ["Extension was updated -- refresh this page"]);
});
