const test = require("node:test");
const assert = require("node:assert");
const { alertStep, badgeText, alertNotices, mintOfNotice, alertsModel, gradeOf, NOTIFY_MAX } =
  require("../../extension/notify.js");

const MINT = "7GCihgDB8fe6KNjn2MYtkzZcRjQy3t9GHdC8uHYmW2hr";
const a = (id, extra = {}) => ({ id, mint: MINT, symbol: "FROG", name: "Froggy", try_id: "H10a@T2", alert_ts: 1000 + id,
  age_at_alert_s: 125, graded_ts: null, runner: null, ...extra });

test("the first check only remembers where the list stands (no flood of old alerts)", () => {
  const first = alertStep(undefined, [a(7), a(6)]);
  assert.deepStrictEqual(first, { state: { lastId: 7, unseen: 0 }, fresh: [] });
  assert.deepStrictEqual(alertStep({ lastId: null, unseen: 0 }, []), { state: { lastId: 0, unseen: 0 }, fresh: [] });
});

test("new alerts are counted for the badge, oldest first, and never twice", () => {
  const r = alertStep({ lastId: 5, unseen: 1 }, [a(8), a(7), a(5), a(4)]);
  assert.deepStrictEqual(r.fresh.map((x) => x.id), [7, 8]);
  assert.deepStrictEqual(r.state, { lastId: 8, unseen: 3 });
  assert.deepStrictEqual(alertStep(r.state, [a(8), a(7)]).fresh, []);
  assert.deepStrictEqual(alertStep({ lastId: 9, unseen: 0 }, []).state, { lastId: 9, unseen: 0 });   // tracker empty
  assert.strictEqual(badgeText(0), "");
  assert.strictEqual(badgeText(3), "3");
  assert.strictEqual(badgeText(140), "99+");
});

test("notifications: one per alert with the coin in its id, or one summary; always 'not a buy signal' on trial", () => {
  const one = alertNotices([a(7)], "Unproven");
  assert.strictEqual(one.length, 1);
  assert.strictEqual(one[0].title, "Runner radar: $FROG");
  assert.match(one[0].message, /^Froggy · at 2 min old · idea H10a@T2\nOn trial \(Unproven\) -- not a buy signal\.$/);
  assert.strictEqual(mintOfNotice(one[0].id), MINT);
  const many = alertNotices([1, 2, 3, 4, 5].map((i) => a(i)), "Unproven");
  assert.strictEqual(many.length, 1);
  assert.strictEqual(many[0].title, "Runner radar: 5 new alerts");
  assert.strictEqual(mintOfNotice(many[0].id), null);
  assert.ok(NOTIFY_MAX >= 1 && alertNotices([], "Unproven").length === 0);
  assert.match(alertNotices([a(1)], "Proven")[0].message, /still not financial advice/);
  assert.strictEqual(mintOfNotice("alert:3:not-a-mint<script>"), null);
  assert.strictEqual(mintOfNotice(alertNotices([a(2, { mint: "bad" })], null)[0].id), null);
});

test("grades in plain words", () => {
  assert.deepStrictEqual(gradeOf(a(1)), { text: "24 h grade pending", tone: "pending" });
  assert.deepStrictEqual(gradeOf(a(1, { graded_ts: 9, runner: 1, mins_to_10x: 46.6 })), { text: "Ran 10x in 47 min", tone: "good" });
  assert.deepStrictEqual(gradeOf(a(1, { graded_ts: 9, runner: 0, peak_x: 2.34 })), { text: "No 10x (best 2.3x)", tone: "muted" });
  assert.deepStrictEqual(gradeOf(a(1, { graded_ts: 9, grade_note: "no price data" })), { text: "No price data", tone: "muted" });
});

test("pop-up list: latest 5, the scorecard verdict, honest notes", () => {
  const card = { ok: true, data: { status: "Unproven" } };
  const m = alertsModel({ ok: true, data: { alerts: [8, 7, 6, 5, 4, 3].map((i) => a(i)) } }, card, 1000 + 8 + 600);
  assert.strictEqual(m.state, "ok");
  assert.strictEqual(m.rows.length, 5);
  assert.strictEqual(m.rows[0].sub, "10 min ago · at 2 min old · idea H10a@T2");
  assert.strictEqual(m.rows[0].pump, `https://pump.fun/coin/${MINT}`);
  assert.strictEqual(m.note, "Alerts are on trial (Unproven) — not buy signals yet.");
  const none = alertsModel({ ok: true, data: { alerts: [] } }, { ok: true, data: { status: "Nothing has passed the bar yet" } }, 0);
  assert.strictEqual(none.state, "empty");
  assert.strictEqual(none.message, "No alerts: no idea is live yet.");
  assert.strictEqual(none.note, "No predictions yet — nothing has passed the bar.");
  assert.deepStrictEqual(alertsModel({ ok: false }, card, 0), { state: "down" });
  assert.strictEqual(alertsModel({ ok: true, data: { alerts: [a(1, { mint: "<b>x</b>" })] } }, card, 0).state, "empty");
});
