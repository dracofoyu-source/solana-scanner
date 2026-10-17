// Live alerts in the extension (stage 3, 17 Oct): what the toolbar badge, the desktop notifications and the pop-up's
// "Alerts" list show. Plain data only (no chrome.* calls) so node tests can check it; background.js polls
// /api/alerts every 30 s and keeps { lastId, unseen } in chrome.storage.
const ALERT_POLL_MIN = 0.5;
const ALERTS_LIMIT = 500;             // alerts asked for per check: the API's maximum
const NOTIFY_MAX = 3;                 // more new alerts at once than this -> one summary notification
const LATE_S = 120;                   // an alert first seen later than this (PC slept, browser shut) says when it fired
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
// more: the list was full and every alert in it is new, so even more arrived than were sent (a lower bound).
function alertStep(state, alerts, limit = ALERTS_LIMIT) {
  alerts = alerts || [];
  const ids = alerts.map((a) => a.id).filter(Number.isFinite);
  const top = ids.length ? Math.max(...ids) : null;
  const unseen = (state && state.unseen) || 0;
  if (!state || state.lastId === null || state.lastId === undefined) {
    return { state: { lastId: top === null ? 0 : top, unseen }, fresh: [], more: false };
  }
  const fresh = alerts.filter((a) => Number.isFinite(a.id) && a.id > state.lastId).sort((a, b) => a.id - b.id);
  return { state: { lastId: Math.max(state.lastId, top === null ? state.lastId : top), unseen: unseen + fresh.length },
    fresh, more: alerts.length >= limit && fresh.length === alerts.length };
}

function badgeText(unseen) {
  return unseen > 99 ? "99+" : unseen > 0 ? String(unseen) : "";
}

// Each alert is judged by the idea that fired it (one freeze's try), never by the overall scorecard: one Proven idea
// must not make another idea's alerts look proven. card: the scorecard (/api/scorecard), or null if it can't be read.
function ideaStatuses(card) {
  const out = new Map();
  for (const i of (card && Array.isArray(card.ideas) ? card.ideas : [])) {
    out.set(JSON.stringify([i.freeze, i.try]), i.status);
  }
  return out;
}

// An alert whose idea isn't on the scorecard counts as Unproven.
function statusOf(statuses, a) {
  return statuses.get(JSON.stringify([a.freeze_id, a.try_id])) || "Unproven";
}

function trialWords(status) {
  if (status === "Proven") return "This idea passed the bar (200+ graded alerts) -- still not financial advice.";
  return "On trial (Unproven) -- not a buy signal.";
}

// One notification per new alert (oldest first), or one summary when many arrive at once (clicking the summary opens
// nothing). The notification id carries the coin address so a click can open its page even after the service worker
// slept. An alert seen late (the PC slept) says how long ago it fired; more: over ALERTS_LIMIT arrived ("500+").
function alertNotices(fresh, card, now, more) {
  if (!fresh || !fresh.length) return [];
  const statuses = ideaStatuses(card);
  const late = (a) => (Number.isFinite(a.alert_ts) && now - a.alert_ts > LATE_S ? shortAge(now - a.alert_ts) : null);
  if (fresh.length > NOTIFY_MAX || more) {
    const last = fresh[fresh.length - 1];
    const trial = fresh.filter((a) => statusOf(statuses, a) !== "Proven").length;
    const words = !trial ? "Their ideas passed the bar (200+ graded alerts) -- still not financial advice."
      : trial === fresh.length ? trialWords("Unproven")
      : "Only some come from a Proven idea -- the rest are on trial, not buy signals.";
    const first = late(fresh[0]);
    const since = first ? ` · first one ${more ? "over " : ""}${first} ago` : "";
    return [{ id: `alerts:${last.id}:`, title: `Runner radar: ${fresh.length}${more ? "+" : ""} new alerts`,
      message: `${fresh.slice(-NOTIFY_MAX).map(alertTitle).join(", ")} and more${since}\n${words}` }];
  }
  return fresh.map((a) => {
    const ago = late(a);
    return {
      id: `alert:${a.id}:${ALERT_RE.test(a.mint || "") ? a.mint : ""}`,
      title: `Runner radar: ${alertTitle(a)}`,
      message: `${ago ? ago + " ago · " : ""}${a.name && a.symbol ? a.name + " · " : ""}`
        + `at ${shortAge(a.age_at_alert_s)} old · idea ${a.try_id}\n${trialWords(statusOf(statuses, a))}`,
    };
  });
}

// the coin's buttons (links.js, loaded first in the pop-up and the background; node tests load it here)
function alertLinks(mint) {
  return (typeof coinLinks === "function" ? coinLinks : require("./links.js").coinLinks)(mint);
}

function mintOfNotice(id) {
  const m = String(id || "").split(":")[2] || "";
  return ALERT_RE.test(m) ? m : null;
}

const GRADE_NOTES = new Map([
  ["no price data", "No price data (counts as $50 lost)"],
  ["history incomplete", "Price history incomplete (counts as $50 lost)"],
  ["not alertable", "Not gradable (no trade by the alert time)"],
]);

function gradeOf(a) {
  if (a.graded_ts === null || a.graded_ts === undefined) return { text: "24 h grade pending", tone: "pending" };
  if (a.runner === 1) {
    return { text: a.mins_to_10x !== null && a.mins_to_10x !== undefined
      ? `Ran 10x in ${Math.round(a.mins_to_10x)} min` : "Ran 10x", tone: "good" };
  }
  if (a.runner === 0) {
    if (!Number.isFinite(a.peak_x)) return { text: "No 10x", tone: "muted" };
    // rounded DOWN (a near-miss of 9.96x reads 9.9x, never "10.0x"); the tiny nudge keeps 2.3 from reading 2.2
    const best = Math.min(Math.floor(a.peak_x * 10 + 1e-9) / 10, 9.9);
    return { text: `No 10x (best ${best.toFixed(1)}x)`, tone: "muted" };
  }
  return { text: GRADE_NOTES.get(a.grade_note) || a.grade_note || "Not graded", tone: "muted" };
}

// The pop-up's "Alerts" list: the latest 5 with their 24 h grades and each one's own idea status, plus the
// scorecard's verdict. card: { ok, data } as background.js sends it.
function alertsModel(resp, card, now) {
  if (!resp || !resp.ok) return { state: "down" };
  const status = card && card.ok && card.data && card.data.status ? card.data.status : null;
  const statuses = ideaStatuses(status ? card.data : null);
  const rows = ((resp.data && resp.data.alerts) || []).filter((a) => ALERT_RE.test(a.mint || "")).slice(0, 5)
    .map((a) => {
      const st = statusOf(statuses, a);
      return {
        title: alertTitle(a),
        sub: `${shortAge(now - a.alert_ts)} ago · at ${shortAge(a.age_at_alert_s)} old · idea ${a.try_id}`
          + ` (${st === "Proven" ? "Proven" : "on trial"})`,
        status: st,
        grade: gradeOf(a),
        mint: a.mint,
        links: alertLinks(a.mint),
      };
    });
  const proven = rows.filter((r) => r.status === "Proven").length;
  // the rows' own ideas decide the words first, so a row marked Proven never sits next to "nothing has passed"
  let note = "Alerts are on trial (Unproven) — not buy signals yet.";
  if (!status) note = "Scorecard unavailable right now.";
  else if (rows.length && proven === rows.length) {
    note = "Their ideas passed the bar (200+ graded alerts). Still not financial advice.";
  } else if (proven) note = "Only ideas marked Proven passed the bar; the rest are on trial — not buy signals.";
  else if (status === NOTHING) {
    note = rows.length ? "No idea is live now: these are older alerts, on trial — not buy signals."
      : "No predictions yet — nothing has passed the bar.";
  } else if (!rows.length && status === "Proven") {
    note = "An idea passed the bar (200+ graded alerts). Still not financial advice.";
  }
  // the header shows the overall verdict as "Scorecard: ...", so it never reads as these alerts' own status
  return { state: rows.length ? "ok" : "empty", status: status ? `Scorecard: ${status}` : "Scorecard unavailable", note, rows,
    message: status === NOTHING ? "No alerts: no idea is live yet." : "No alerts yet." };
}

if (typeof module !== "undefined") {
  module.exports = { alertStep, badgeText, alertNotices, mintOfNotice, alertsModel, gradeOf, alertTitle, shortAge,
    ideaStatuses, ALERT_POLL_MIN, ALERTS_LIMIT, NOTIFY_MAX, LATE_S };
}
