const test = require("node:test");
const assert = require("node:assert");
const { boxModel, statusModel, NOTE } = require("../../extension/format.js");

const base = { known: true, mint: "M", name: "Wonkacoin", symbol: "WONKA", created: 1000, age_min: 23, instant: false,
  graduated_at: null, peak_m5: 1975, last_m5: 12, last_h1: 90, dead: false, trades_saved: 3389, trade_fetches: 1,
  snapshots: 6, graded: 0, grades: [] };
const ok = (data) => boxModel({ ok: true, data });

test("tracker not running / extension updated / unknown coin", () => {
  assert.deepStrictEqual(boxModel({ ok: false }), { state: "down", message: "Tracker not running" });
  assert.deepStrictEqual(boxModel({ reloaded: true }), { state: "reloaded", message: "Extension was updated — refresh this page" });
  assert.deepStrictEqual(ok({ known: false, mint: "M" }), { state: "unknown",
    message: "Not recorded by the tracker (launched before it started, or not a pump.fun launch).", note: NOTE });
});

test("fresh coin: title, age chip, four tiles, pending grade badge", () => {
  assert.deepStrictEqual(ok(base), {
    state: "ok", title: "WONKA", subtitle: "Wonkacoin", age: "23 min old", tags: [],
    tiles: [
      { label: "Busiest 5 min", value: "1,975", tone: "plain" },
      { label: "Trades saved", value: "3,389", tone: "plain" },
      { label: "Snapshots", value: "6", tone: "plain" },
      { label: "Graduated", value: "Not yet", tone: "muted" }],
    badge: { text: "24 h grade in 25 h", tone: "pending" },
    note: NOTE });
});

test("copycat instant coin graduated at launch, older coin", () => {
  const m = ok({ ...base, instant: true, graduated_at: 1000.4, age_min: 200 });
  assert.strictEqual(m.age, "3.3 h old");
  assert.deepStrictEqual(m.tags, [{ text: "Copycat instant coin", tone: "bad" }]);
  assert.deepStrictEqual(m.tiles[3], { label: "Graduated", value: "At launch", tone: "good" });
});

test("graduated later; title falls back to name, then short address", () => {
  assert.deepStrictEqual(ok({ ...base, graduated_at: 1000 + 9 * 60 }).tiles[3], { label: "Graduated", value: "After 9 min", tone: "good" });
  assert.strictEqual(ok({ ...base, symbol: null }).title, "Wonkacoin");
  assert.strictEqual(ok({ ...base, symbol: null, name: null, mint: "CQCDTp8rsFV3PhaPeYjcCW5LdGTxi6jFx7eC3UXnpump" }).title, "CQCD…pump");
});

test("grade badges: ran 10x, no 10x, spot-check, incomplete, never traded, quiet, not done yet, within the hour", () => {
  const ran = { ...base, age_min: 1600, graded: 1, grades: [
    { moment: 2, runner: false, mins_to_10x: null, peak_x: 6.1, p24: 0.2, audit: false },
    { moment: 5, runner: true, mins_to_10x: 18, peak_x: 14.2, p24: 0.3, audit: false }] };
  assert.deepStrictEqual(ok(ran).badge, { text: "Ran 10x after the 5-min mark (in 18 min, best 14.2x)", tone: "good" });
  const flat = { ...base, age_min: 1600, graded: 1, grades: [{ moment: 2, runner: false, mins_to_10x: null, peak_x: 1.8, p24: 0.1, audit: false }] };
  assert.deepStrictEqual(ok(flat).badge, { text: "No 10x (best 1.8x after the 2-min mark)", tone: "muted" });
  const audited = { ...flat, grades: [{ ...flat.grades[0], audit: true }] };
  assert.deepStrictEqual(ok(audited).badge, { text: "Spot-check: no 10x (best 1.8x after the 2-min mark)", tone: "muted" });
  assert.deepStrictEqual(ok({ ...base, graded: 2, age_min: 1600 }).badge, { text: "Grade: history incomplete", tone: "muted" });
  assert.deepStrictEqual(ok({ ...base, graded: 1, age_min: 1600 }).badge, { text: "Never traded", tone: "muted" });
  assert.deepStrictEqual(ok({ ...base, trades_saved: 0, graded: 0, age_min: 1600 }).badge, { text: "Not graded (it stayed quiet)", tone: "muted" });
  assert.deepStrictEqual(ok({ ...base, graded: 0, age_min: 1600 }).badge, { text: "24 h grade not done yet", tone: "pending" });
  assert.deepStrictEqual(ok({ ...base, age_min: 25.2 * 60 }).badge, { text: "24 h grade within the hour", tone: "pending" });
  assert.strictEqual(ok({ ...base, age_min: 3 * 24 * 60 }).age, "3 days old");
});

test("pop-up status model", () => {
  assert.deepStrictEqual(statusModel({ ok: false }), { running: false, hint: "Start it with start_tracker.ps1" });
  assert.deepStrictEqual(
    statusModel({ ok: true, data: { running: true, coins_total: 9000, coins_last_hour: 1300, coins_24h: 8800,
      last_launch: 1000, now: 1090 } }),
    { running: true, tiles: [
      { label: "Last hour", value: "1,300", tone: "plain" }, { label: "Last 24 h", value: "8,800", tone: "plain" },
      { label: "All coins", value: "9,000", tone: "plain" }, { label: "Last launch", value: "2 min ago", tone: "plain" }] });
});

test("note uses a proper dash", () => {
  assert.strictEqual(NOTE, "No predictions yet — the tracker is still collecting data.");
});

const { runningModel, RUN_NOTE } = require("../../extension/format.js");
const CA = "CQCDTp8rsFV3PhaPeYjcCW5LdGTxi6jFx7eC3UXnpump";

test("running list: rows with change, size, short + full address and links", () => {
  const m = runningModel({ ok: true, data: { updated: 5000, coins: [
    { mint: CA, symbol: "WONKA", name: "Wonkacoin", age_min: 47, mc: 48200, change_h1: 312.4, change_m5: 5, vol_h1: 5000, graduated: false },
    { mint: CA, symbol: null, name: "Big", age_min: 200, mc: 1234567, change_h1: 1234.4, change_m5: -2, vol_h1: 9e5, graduated: true }] } });
  assert.strictEqual(m.state, "ok");
  assert.strictEqual(m.note, RUN_NOTE);
  assert.strictEqual(RUN_NOTE, "Already moving — not a prediction");
  assert.deepStrictEqual(m.rows[0], { title: "WONKA", age: "47 min old", change: "+312% since launch", sub: "MC $48.2K",
    m5: { text: "5 min: +5%", tone: "good" }, mint: CA, links: [{ label: "Terminal", href: `https://trade.padre.gg/trade/solana/${CA}` },
      { label: "Fomo", href: `https://fomo.family/tokens/solana/${CA}` }] });
  assert.strictEqual(m.rows[1].title, "Big");
  assert.strictEqual(m.rows[1].change, "+1,234% in 1 h");
  assert.strictEqual(m.rows[1].sub, "MC $1.2M");
  assert.deepStrictEqual(m.rows[1].m5, { text: "5 min: −2%", tone: "bad" });
  assert.strictEqual(m.staleNote, null);
});

test("running list: empty, unavailable, stale, tracker down, bad address dropped", () => {
  assert.deepStrictEqual(runningModel({ ok: false }), { state: "down" });
  assert.deepStrictEqual(runningModel({ ok: true, data: { updated: null, coins: [], error: "prices unavailable right now" } }),
    { state: "error", message: "Prices unavailable right now" });
  assert.deepStrictEqual(runningModel({ ok: true, data: { updated: 5, coins: [] } }),
    { state: "empty", message: "None of the 60 busiest coins checked is up 20%+ in the last hour with $10K+ size" });
  const st = runningModel({ ok: true, data: { updated: 1000, now: 1300, stale: true, coins: [
    { mint: CA, symbol: "X", age_min: 5, mc: 20000, change_h1: 50, change_m5: null, vol_h1: 3000 }] } });
  assert.strictEqual(st.staleNote, "Prices from 5 min ago (DexScreener didn't answer)");
  assert.strictEqual(st.rows[0].m5, null);
  const bad = runningModel({ ok: true, data: { updated: 5, coins: [
    { mint: "not-a-real-address", symbol: "X", age_min: 5, mc: 20000, change_h1: 50, vol_h1: 3000 }] } });
  assert.deepStrictEqual(bad, { state: "empty", message: "None of the 60 busiest coins checked is up 20%+ in the last hour with $10K+ size" });
});
