// Asks the local tracker (127.0.0.1:8790, read-only) on behalf of the page box and the pop-up, and (stage 3,
// 17 Oct) checks for new live alerts every 30 s: a number on the toolbar button + a desktop notification each.
importScripts("notify.js");

const API = "http://127.0.0.1:8790/api/";
const MINT_RE = /^[1-9A-HJ-NP-Za-km-z]{32,44}$/;
const STATE_KEY = "alertState";

async function ask(path) {
  try {
    // the header marks the request as the extension's (the tracker refuses /api/running without it);
    // a 10 s limit means a stuck tracker shows "unavailable" instead of hanging
    const r = await fetch(API + path, { cache: "no-store", headers: { "X-Runner-Tracker": "1" },
      signal: AbortSignal.timeout(10000) });
    if (!r.ok) return { ok: false, status: r.status };
    return { ok: true, data: await r.json() };
  } catch (e) {
    return { ok: false };
  }
}

async function setBadge(unseen) {
  await chrome.action.setBadgeBackgroundColor({ color: "#FF9A1F" });
  await chrome.action.setBadgeText({ text: badgeText(unseen) });
}

let checking = false;
async function checkAlerts() {
  if (checking) return;
  checking = true;
  try {
    const r = await ask("alerts?limit=50");
    if (!r.ok) return;                                  // tracker down or older: try again next time
    const got = await chrome.storage.local.get(STATE_KEY);
    const { state, fresh } = alertStep(got[STATE_KEY], (r.data && r.data.alerts) || []);
    await chrome.storage.local.set({ [STATE_KEY]: state });
    await setBadge(state.unseen);
    if (!fresh.length) return;
    const card = await ask("scorecard");
    for (const n of alertNotices(fresh, card.ok && card.data ? card.data.status : null)) {
      chrome.notifications.create(n.id, { type: "basic", iconUrl: "icon128.png", title: n.title, message: n.message,
        priority: 1 });
    }
  } finally {
    checking = false;
  }
}

function ensureAlarm() {
  chrome.alarms.get("alerts", (a) => { if (!a) chrome.alarms.create("alerts", { periodInMinutes: ALERT_POLL_MIN }); });
}
chrome.runtime.onInstalled.addListener(() => { ensureAlarm(); checkAlerts(); });
chrome.runtime.onStartup.addListener(() => { ensureAlarm(); checkAlerts(); });
chrome.alarms.onAlarm.addListener((a) => { if (a.name === "alerts") checkAlerts(); });
ensureAlarm();                                          // alarms can be cleared when the browser restarts

chrome.notifications.onClicked.addListener((id) => {
  const mint = mintOfNotice(id);
  if (mint) chrome.tabs.create({ url: `https://pump.fun/coin/${mint}` });
  chrome.notifications.clear(id);
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg && msg.type === "coin" && MINT_RE.test(msg.mint || "")) {
    ask("coin/" + msg.mint).then(sendResponse);
    return true;                                   // answer asynchronously
  }
  if (msg && msg.type === "running") {
    ask("running").then(sendResponse);
    return true;
  }
  if (msg && msg.type === "status") {
    ask("status").then(sendResponse);
    return true;
  }
  if (msg && msg.type === "alerts") {             // the pop-up's list; opening it also clears the badge number
    Promise.all([ask("alerts?limit=5"), ask("scorecard")]).then(async ([alerts, card]) => {
      const got = await chrome.storage.local.get(STATE_KEY);
      if (got[STATE_KEY]) await chrome.storage.local.set({ [STATE_KEY]: { ...got[STATE_KEY], unseen: 0 } });
      await setBadge(0);
      sendResponse({ alerts, card });
    });
    return true;
  }
  return false;
});
