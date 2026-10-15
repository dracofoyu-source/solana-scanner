// Asks the local tracker (127.0.0.1:8790, read-only) on behalf of the page box and the pop-up.
const API = "http://127.0.0.1:8790/api/";
const MINT_RE = /^[1-9A-HJ-NP-Za-km-z]{32,44}$/;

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
  return false;
});
