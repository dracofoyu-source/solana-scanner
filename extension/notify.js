// Live alerts in the extension (stage 3, 17 Oct): what the toolbar badge, the desktop notifications and the pop-up's
// "Alerts" list show. Plain data only (no chrome.* calls) so node tests can check it; background.js polls
// /api/alerts every 30 s and keeps { lastId, unseen } in chrome.storage.
const ALERT_POLL_MIN = 0.5;
const NOTIFY_MAX = 3;                 // more new alerts at once than this -> one summary notification
const ALERT_RE = /^[1-9A-HJ-NP-Za-km-z]{32,44}$/;
const NOTHING = "Nothing has passed the bar yet";

function alertTitle(a) {
  if (a.symbol) return "$" + a.symbol;
  if (a.name) return a.name;
  const m = String(a.mint || "?");
  return m.length > 10 ? `${m.slice(0, 4)}…${m.slice(-4)}` : m;
}

function shortAge(s) {
  s = Math.max(0, Number(s) || 0);
  if (s < 90) return `${Math.round(s)} s`;
  if (s < 5400) return `${Math.round(s / 60)} min`;
  if (s < 172800) return `${(s / 3600).toFixed(1)} h`;
  return `${Math.round(s / 86400)} days`;
}

// state: { lastId: number | null, unseen: number }; alerts: as /api/alerts sends them (newest first).
// The very first check only remembers where the list stands: old alerts never flood in as notifications.
function alertStep(state, alerts) {
  const ids = (alerts || []).map((a) => a.id).filter(Number.isFinite);
  const top = ids.length ? Math.max(...ids) : null;
  const unseen = (state && state.unseen) || 0;
  if (!state || state.lastId === null || state.lastId === undefined) {
    return { state: { lastId: top === null ? 0 : top, unseen }, fresh: [] };
  }
  const fresh = alerts.filter((a) => Number.isFinite(a.id) && a.id > state.lastId).sort((a, b) => a.id - b.id);
  return { state: { lastId: Math.max(state.lastId, top === null ? state.lastId : top), unseen: unseen + fresh.length },
    fresh };
}

function badgeText(unseen) {
  return unseen > 99 ? "99+" : unseen > 0 ? String(unseen) : "";
}

function trialWords(status) {
  if (status === "Proven") return "An idea passed the bar (200+ graded alerts) -- still not financial advice.";
  return "On trial (Unproven) -- not a buy signal.";
}

// One notification per new alert (oldest first), or one summary when many arrive at once. The notification id
// carries the coin address so a click can open its page even after the service worker slept.
function alertNotices(fresh, status) {
  if (!fresh || !fresh.length) return [];
  const words = trialWords(status);
  if (fresh.length > NOTIFY_MAX) {
    const last = fresh[fresh.length - 1];
    return [{ id: `alerts:${last.id}:`, title: `Runner radar: ${fresh.length} new alerts`,
      message: `${fresh.slice(-NOTIFY_MAX).map(alertTitle).join(", ")} and more\n${words}` }];
  }
  return fresh.map((a) => ({
    id: `alert:${a.id}:${ALERT_RE.test(a.mint || "") ? a.mint : ""}`,
    title: `Runner radar: ${alertTitle(a)}`,
    message: `${a.name && a.symbol ? a.name + " · " : ""}at ${shortAge(a.age_at_alert_s)} old · idea ${a.try_id}\n${words}`,
  }));
}

function mintOfNotice(id) {
  const m = String(id || "").split(":")[2] || "";
  return ALERT_RE.test(m) ? m : null;
}

function gradeOf(a) {
  if (a.graded_ts === null || a.graded_ts === undefined) return { text: "24 h grade pending", tone: "pending" };
  if (a.runner === 1) {
    return { text: a.mins_to_10x !== null && a.mins_to_10x !== undefined
      ? `Ran 10x in ${Math.round(a.mins_to_10x)} min` : "Ran 10x", tone: "good" };
  }
  if (a.runner === 0) {
    return { text: Number.isFinite(a.peak_x) ? `No 10x (best ${a.peak_x.toFixed(1)}x)` : "No 10x", tone: "muted" };
  }
  return { text: a.grade_note === "no price data" ? "No price data" : (a.grade_note || "Not graded"), tone: "muted" };
}

// The pop-up's "Alerts" list: the latest 5 with their 24 h grades, and the scorecard's verdict.
function alertsModel(resp, card, now) {
  if (!resp || !resp.ok) return { state: "down" };
  const status = card && card.ok && card.data ? card.data.status : null;
  const note = status === NOTHING || !status ? "No predictions yet — nothing has passed the bar."
    : status === "Proven" ? "An idea passed the bar (200+ graded alerts). Still not financial advice."
    : "Alerts are on trial (Unproven) — not buy signals yet.";
  const rows = ((resp.data && resp.data.alerts) || []).filter((a) => ALERT_RE.test(a.mint || "")).slice(0, 5)
    .map((a) => ({
      title: alertTitle(a),
      sub: `${shortAge(now - a.alert_ts)} ago · at ${shortAge(a.age_at_alert_s)} old · idea ${a.try_id}`,
      grade: gradeOf(a),
      mint: a.mint,
      pump: `https://pump.fun/coin/${a.mint}`,
      gmgn: `https://gmgn.ai/sol/token/${a.mint}`,
    }));
  return { state: rows.length ? "ok" : "empty", status: status || "Scorecard unavailable", note, rows,
    message: status === NOTHING || !status ? "No alerts: no idea is live yet." : "No alerts yet." };
}

if (typeof module !== "undefined") {
  module.exports = { alertStep, badgeText, alertNotices, mintOfNotice, alertsModel, gradeOf, alertTitle, shortAge,
    ALERT_POLL_MIN, NOTIFY_MAX };
}
