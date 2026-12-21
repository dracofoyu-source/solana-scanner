const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { alertStep, badgeText, alertNotices, mintOfNotice, alertsModel, gradeOf, ALERTS_LIMIT, NOTIFY_MAX, LATE_S } =
  require("../../extension/notify.js");

const MINT = "7GCihgDB8fe6KNjn2MYtkzZcRjQy3t9GHdC8uHYmW2hr";
const a = (id, extra = {}) => ({ id, mint: MINT, symbol: "FROG", name: "Froggy", try_id: "H10a@T2", freeze_id: "F1",
  alert_ts: 1000 + id, age_at_alert_s: 125, graded_ts: null, runner: null, ...extra });
const idea = (freeze, tryId, status) => ({ try: tryId, freeze, status, live: true });
const UNPROVEN = { status: "Unproven", ideas: [idea("F1", "H10a@T2", "Unproven")] };
const TRIAL = "On trial (Unproven) -- not a buy signal.";
const PROVEN = "This idea passed the bar (200+ graded alerts) -- still not financial advice.";

test("the first check only remembers where the list stands (no flood of old alerts)", () => {
  const first = alertStep(undefined, [a(7), a(6)]);
  assert.deepStrictEqual(first, { state: { lastId: 7, unseen: 0 }, fresh: [], more: false });
  assert.deepStrictEqual(alertStep({ lastId: null, unseen: 0 }, []),
    { state: { lastId: 0, unseen: 0 }, fresh: [], more: false });
});

test("new alerts are counted for the badge, oldest first, and never twice", () => {
  const r = alertStep({ lastId: 5, unseen: 1 }, [a(8), a(7), a(5), a(4)]);
  assert.deepStrictEqual(r.fresh.map((x) => x.id), [7, 8]);
  assert.deepStrictEqual(r.state, { lastId: 8, unseen: 3 });
  assert.strictEqual(r.more, false);
  assert.deepStrictEqual(alertStep(r.state, [a(8), a(7)]).fresh, []);
  assert.deepStrictEqual(alertStep({ lastId: 9, unseen: 0 }, []).state, { lastId: 9, unseen: 0 });   // tracker empty
  assert.strictEqual(badgeText(0), "");
  assert.strictEqual(badgeText(3), "3");
  assert.strictEqual(badgeText(140), "99+");
});

test("a burst bigger than one check can fetch says '500+' (the count is a lower bound)", () => {
  assert.strictEqual(ALERTS_LIMIT, 500);
  const full = Array.from({ length: 500 }, (_, i) => a(511 - i));            // ids 511..12, all newer than 10
  const r = alertStep({ lastId: 10, unseen: 0 }, full);
  assert.strictEqual(r.fresh.length, 500);
  assert.strictEqual(r.more, true);
  assert.deepStrictEqual(r.state, { lastId: 511, unseen: 500 });
  const n = alertNotices(r.fresh, UNPROVEN, 1000 + 511, r.more);
  assert.strictEqual(n.length, 1);
  assert.strictEqual(n[0].title, "Runner radar: 500+ new alerts");
  // a full list that reaches back to alerts already seen is complete: no "+"
  assert.strictEqual(alertStep({ lastId: 12, unseen: 0 }, full).more, false);
  // a short list is complete too
  assert.strictEqual(alertStep({ lastId: 10, unseen: 0 }, full.slice(0, 499)).more, false);
  assert.strictEqual(alertNotices(full.slice(0, 5), UNPROVEN, 1000, false)[0].title, "Runner radar: 5 new alerts");
});

test("notifications: one per alert with the coin in its id, or one summary that opens nothing", () => {
  const one = alertNotices([a(7)], UNPROVEN, 1000 + 7 + 30);
  assert.strictEqual(one.length, 1);
  assert.strictEqual(one[0].title, "Runner radar: $FROG");
  assert.strictEqual(one[0].message, `Froggy · at 2 min old · idea H10a@T2\n${TRIAL}`);
  assert.strictEqual(mintOfNotice(one[0].id), MINT);
  const many = alertNotices([1, 2, 3, 4, 5].map((i) => a(i)), UNPROVEN, 1010);
  assert.strictEqual(many.length, 1);
  assert.strictEqual(many[0].title, "Runner radar: 5 new alerts");
  assert.strictEqual(many[0].message, `$FROG, $FROG, $FROG and more\n${TRIAL}`);
  assert.strictEqual(mintOfNotice(many[0].id), null);
  assert.strictEqual(alertNotices([1, 2, 3].map((i) => a(i)), UNPROVEN, 1010).length, NOTIFY_MAX);
  assert.strictEqual(alertNotices([], UNPROVEN, 0).length, 0);
  assert.strictEqual(mintOfNotice("alert:3:not-a-mint<script>"), null);
  assert.strictEqual(mintOfNotice(alertNotices([a(2, { mint: "bad" })], null, 1002)[0].id), null);
});

test("notifications use the status of the idea that fired each alert, not the overall verdict", () => {
  const card = { status: "Proven", ideas: [idea("F1", "A", "Proven"), idea("F1", "B", "Unproven")] };
  const [p, u, other] = alertNotices([a(1, { try_id: "A" }), a(2, { try_id: "B" }),
    a(3, { try_id: "A", freeze_id: "F0" })], card, 1010);
  const [gone] = alertNotices([a(4, { try_id: "Z" })], card, 1010);
  assert.ok(p.message.endsWith(PROVEN));
  assert.ok(u.message.endsWith(TRIAL));                       // the scorecard says Proven, but not for this idea
  assert.ok(other.message.endsWith(TRIAL));                   // the same try in another freeze is another idea
  assert.ok(gone.message.endsWith(TRIAL));                    // an idea the scorecard doesn't list counts as Unproven
  assert.ok(alertNotices([a(1, { try_id: "A" })], null, 1010)[0].message.endsWith(TRIAL));   // scorecard unreadable
  // the summary says Proven only if every alert in it is from a Proven idea
  const four = (tryId) => [1, 2, 3, 4].map((i) => a(i, { try_id: tryId }));
  assert.ok(alertNotices(four("A"), card, 1010)[0].message.endsWith("Their ideas passed the bar (200+ graded alerts) -- still not financial advice."));
  assert.ok(alertNotices(four("B"), card, 1010)[0].message.endsWith(TRIAL));
  assert.match(alertNotices([...four("A").slice(0, 2), ...four("B").slice(2)], card, 1010)[0].message,
    /\nOnly some come from a Proven idea -- the rest are on trial, not buy signals\.$/);
});

test("an alert first seen late says how long ago it fired; fresh ones stay as they are", () => {
  const x = a(7);                                             // alert_ts 1007
  assert.strictEqual(alertNotices([x], UNPROVEN, 1007 + 35 * 60)[0].message,
    `35 min ago · Froggy · at 2 min old · idea H10a@T2\n${TRIAL}`);
  assert.strictEqual(alertNotices([x], UNPROVEN, 1007 + LATE_S)[0].message,           // exactly 2 min: still fresh
    `Froggy · at 2 min old · idea H10a@T2\n${TRIAL}`);
  assert.match(alertNotices([x], UNPROVEN, 1007 + 3 * 3600)[0].message, /^3\.0 h ago · Froggy/);
  assert.strictEqual(alertNotices([a(7, { alert_ts: undefined })], UNPROVEN, 99999)[0].message,
    `Froggy · at 2 min old · idea H10a@T2\n${TRIAL}`);
  const late = alertNotices([1, 2, 3, 4].map((i) => a(i)), UNPROVEN, 1001 + 35 * 60)[0];
  assert.strictEqual(late.message, `$FROG, $FROG, $FROG and more · first one 35 min ago\n${TRIAL}`);
  const burst = Array.from({ length: 500 }, (_, i) => a(i + 1));
  assert.match(alertNotices(burst, UNPROVEN, 1001 + 35 * 60, true)[0].message, / · first one over 35 min ago\n/);
});

test("grades in plain words; a near-miss never reads 10.0x", () => {
  const g = (extra) => gradeOf(a(1, { graded_ts: 9, ...extra }));
  assert.deepStrictEqual(gradeOf(a(1)), { text: "24 h grade pending", tone: "pending" });
  assert.deepStrictEqual(g({ runner: 1, mins_to_10x: 46.6 }), { text: "Ran 10x in 47 min", tone: "good" });
  assert.deepStrictEqual(g({ runner: 0, peak_x: 2.34 }), { text: "No 10x (best 2.3x)", tone: "muted" });
  assert.strictEqual(g({ runner: 0, peak_x: 2.3 }).text, "No 10x (best 2.3x)");
  assert.strictEqual(g({ runner: 0, peak_x: 9.96 }).text, "No 10x (best 9.9x)");
  assert.strictEqual(g({ runner: 0, peak_x: 9.99999999999 }).text, "No 10x (best 9.9x)");
  assert.strictEqual(g({ runner: 0, peak_x: null }).text, "No 10x");
  assert.deepStrictEqual(g({ grade_note: "no price data" }), { text: "No price data (counts as $50 lost)", tone: "muted" });
  assert.strictEqual(g({ grade_note: "history incomplete" }).text, "Price history incomplete (counts as $50 lost)");
  assert.strictEqual(g({ grade_note: "not alertable" }).text, "Not gradable (no trade by the alert time)");
  assert.strictEqual(g({ grade_note: "something new" }).text, "something new");
  assert.strictEqual(g({ grade_note: "toString" }).text, "toString");
});

test("pop-up list: latest 5, each marked with its own idea's status, honest notes", () => {
  const card = { ok: true, data: UNPROVEN };
  const m = alertsModel({ ok: true, data: { alerts: [8, 7, 6, 5, 4, 3].map((i) => a(i)) } }, card, 1000 + 8 + 600);
  assert.strictEqual(m.state, "ok");
  assert.strictEqual(m.rows.length, 5);
  assert.strictEqual(m.rows[0].sub, "10 min ago · at 2 min old · idea H10a@T2 (on trial)");
  assert.deepStrictEqual(m.rows[0].links, [{ label: "Terminal", href: `https://trade.padre.gg/trade/solana/${MINT}` },
    { label: "Fomo", href: `https://fomo.family/tokens/solana/${MINT}` }]);
  assert.strictEqual(m.status, "Scorecard: Unproven");
  assert.strictEqual(m.note, "Alerts are on trial (Unproven) — not buy signals yet.");
  const none = alertsModel({ ok: true, data: { alerts: [] } }, { ok: true, data: { status: "Nothing has passed the bar yet" } }, 0);
  assert.strictEqual(none.state, "empty");
  assert.strictEqual(none.message, "No alerts: no idea is live yet.");
  assert.strictEqual(none.note, "No predictions yet — nothing has passed the bar.");
  assert.deepStrictEqual(alertsModel({ ok: false }, card, 0), { state: "down" });
  assert.strictEqual(alertsModel({ ok: true, data: { alerts: [a(1, { mint: "<b>x</b>" })] } }, card, 0).state, "empty");

  // one Proven idea doesn't make the other idea's alerts look proven
  const mixed = { ok: true, data: { status: "Proven", ideas: [idea("F1", "A", "Proven"), idea("F1", "B", "Unproven")] } };
  const rowsOf = (...tries) => ({ ok: true, data: { alerts: tries.map((t, i) => a(9 - i, { try_id: t })) } });
  const both = alertsModel(rowsOf("A", "B"), mixed, 1100);
  assert.deepStrictEqual(both.rows.map((r) => r.status), ["Proven", "Unproven"]);
  assert.match(both.rows[0].sub, /idea A \(Proven\)$/);
  assert.match(both.rows[1].sub, /idea B \(on trial\)$/);
  assert.strictEqual(both.note, "Only ideas marked Proven passed the bar; the rest are on trial — not buy signals.");
  assert.strictEqual(alertsModel(rowsOf("B"), mixed, 1100).note, "Alerts are on trial (Unproven) — not buy signals yet.");
  assert.strictEqual(alertsModel(rowsOf("A"), mixed, 1100).note,
    "Their ideas passed the bar (200+ graded alerts). Still not financial advice.");
  assert.strictEqual(alertsModel(rowsOf(), mixed, 1100).note,
    "An idea passed the bar (200+ graded alerts). Still not financial advice.");
});

test("pop-up list when the scorecard can't be read: never 'no idea is live'", () => {
  for (const card of [null, undefined, { ok: false }, { ok: true, data: null }, { ok: true, data: {} }]) {
    const empty = alertsModel({ ok: true, data: { alerts: [] } }, card, 0);
    assert.strictEqual(empty.state, "empty");
    assert.strictEqual(empty.note, "Scorecard unavailable right now.");
    assert.strictEqual(empty.message, "No alerts yet.");
    assert.strictEqual(empty.status, "Scorecard unavailable");
    const some = alertsModel({ ok: true, data: { alerts: [a(3)] } }, card, 1100);
    assert.strictEqual(some.note, "Scorecard unavailable right now.");
    assert.strictEqual(some.rows[0].status, "Unproven");                // unknown -> on trial
  }
});

// background.js, run with a stand-in for Chrome: storage reads/writes wait until the test lets them through, so the
// test can force the worst order (both reads before either write).
function fakeBrowser(alertsList) {
  const pending = [], urls = [], notes = [], badges = [], opened = [];
  const store = { alertState: { lastId: 5, unseen: 2 } };
  let onMessage = null, popupGate = null, onClick = null;
  const reply = (data) => ({ ok: true, json: async () => data });
  const chrome = {
    action: { setBadgeBackgroundColor: async () => {}, setBadgeText: async ({ text }) => { badges.push(text); } },
    storage: { local: {
      get: (k) => new Promise((res) => pending.push({ kind: "get", run: () => res({ [k]: store[k] && { ...store[k] } }) })),
      set: (o) => new Promise((res) => pending.push({ kind: "set", run: () => { Object.assign(store, o); res(); } })),
    } },
    notifications: { create: (id, o) => notes.push(id), clear: () => {}, onClicked: { addListener: (f) => { onClick = f; } } },
    alarms: { get: (n, cb) => cb({ name: n }), create: () => {}, onAlarm: { addListener: () => {} } },
    runtime: { onInstalled: { addListener: () => {} }, onStartup: { addListener: () => {} },
      onMessage: { addListener: (f) => { onMessage = f; } } },
    tabs: { create: (o) => opened.push(o.url) },
  };
  const fetch = async (url) => {
    urls.push(url);
    if (url.endsWith("alerts?limit=5")) await popupGate;      // the pop-up's own fetch, held until the test says
    if (url.endsWith("scorecard")) return reply(UNPROVEN);
    return reply({ alerts: alertsList });
  };
  const ctx = vm.createContext({ chrome, fetch, AbortSignal });
  const dir = path.join(__dirname, "../../extension");
  ctx.importScripts = (...files) => files.forEach((f) =>
    vm.runInContext(fs.readFileSync(path.join(dir, f), "utf8"), ctx, { filename: f }));
  vm.runInContext(fs.readFileSync(path.join(dir, "background.js"), "utf8"), ctx, { filename: "background.js" });
  const settle = async () => { for (let i = 0; i < 30; i++) await new Promise((r) => setImmediate(r)); };
  return {
    ctx, store, urls, notes, badges, settle, opened, click: (id) => onClick(id),
    hold() { let open; popupGate = new Promise((r) => { open = r; }); return open; },
    openPopup() { return new Promise((res) => onMessage({ type: "alerts" }, {}, res)); },
    async drain() {                                            // reads first, then writes: the worst order
      for (;;) {
        await settle();
        if (!pending.length) return;
        const i = pending.findIndex((op) => op.kind === "get");
        pending.splice(i >= 0 ? i : 0, 1)[0].run();
      }
    },
  };
}

test("background: opening the pop-up never rolls the alert state back (no repeat notifications)", async () => {
  const b = fakeBrowser([a(7), a(6), a(5)]);
  const open = b.hold();
  const popup = b.openPopup();                     // reads the list, then clears the badge number
  const check = b.ctx.checkAlerts();               // meanwhile a check finds alerts 6 and 7
  await b.settle();
  open();
  await b.drain();
  await check;
  const resp = await popup;
  assert.strictEqual(resp.alerts.ok, true);
  assert.ok(b.urls.includes("http://127.0.0.1:8790/api/alerts?limit=500"));
  assert.deepStrictEqual(JSON.parse(JSON.stringify(b.store.alertState)), { lastId: 7, unseen: 0 });
  assert.deepStrictEqual(b.notes.map((id) => id.split(":")[1]), ["6", "7"]);
  assert.strictEqual(b.badges[b.badges.length - 1], "");
  const again = b.ctx.checkAlerts();               // the next check: nothing new, nothing shown twice
  await b.drain();
  await again;
  assert.strictEqual(b.notes.length, 2);
  assert.deepStrictEqual(JSON.parse(JSON.stringify(b.store.alertState)), { lastId: 7, unseen: 0 });
});

test("background: the badge reset only touches the number, on the state as it is now", async () => {
  const b = fakeBrowser([]);
  b.store.alertState = { lastId: 42, unseen: 9 };
  const popup = b.openPopup();
  await b.drain();
  await popup;
  assert.deepStrictEqual(JSON.parse(JSON.stringify(b.store.alertState)), { lastId: 42, unseen: 0 });
  assert.strictEqual(b.badges[b.badges.length - 1], "");
  const fresh = fakeBrowser([]);                    // never checked yet: nothing is written, the badge is blank
  delete fresh.store.alertState;
  const p2 = fresh.openPopup();
  await fresh.drain();
  await p2;
  assert.strictEqual(fresh.store.alertState, undefined);
  assert.strictEqual(fresh.badges[fresh.badges.length - 1], "");
});


test("clicking a notification opens the coin on Terminal (owner, 17 Oct: Terminal and Fomo, not pump.fun and GMGN)", () => {
  const b = fakeBrowser([]);
  b.click(`alert:7:${MINT}`);
  b.click("alerts:9:");                                     // a summary carries no coin: opens nothing
  assert.deepStrictEqual(b.opened, [`https://trade.padre.gg/trade/solana/${MINT}`]);
});
