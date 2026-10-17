// Draws the tracker's Candle-style card on pump.fun / GMGN / Terminal / Fomo coin pages. Reads only the page's address (URL);
// writes only plain text, inside its own shadow root so the site's styles can't distort it.
(() => {
  const HOST_ID = "runner-tracker-box";
  let current = null;
  let host = null;
  let card = null;
  let last = null;
  let folded = false;
  const timers = [];
  try { folded = !!sessionStorage.getItem("rt-collapsed"); } catch (e) { /* storage blocked: fine */ }

  function ensure() {
    if (host && host.isConnected) return;
    host = document.createElement("div");
    host.id = HOST_ID;
    const root = host.attachShadow({ mode: "open" });
    const style = document.createElement("style");
    style.textContent = CARD_CSS;
    card = rtEl("div", "card clickable");
    root.append(style, card);
    document.documentElement.appendChild(host);
  }

  function render(m) {
    last = m;
    ensure();
    card.classList.toggle("folded", folded);
    // folded: still show what matters -- the coin, or that the tracker is down / the extension was updated
    const side = !folded ? "watch-only" : m.state === "ok" ? `${m.title} · ${m.age}` : m.message || "watch-only";
    const head = rtHead(side);
    head.title = folded ? "Click to open" : "Click to fold";
    head.addEventListener("click", () => {
      folded = !folded;
      try { sessionStorage.setItem("rt-collapsed", folded ? "1" : ""); } catch (e) { /* fine */ }
      render(last);
    });
    const body = rtEl("div", "body");
    if (m.state === "ok") {
      const top = rtEl("div", "top");
      const names = rtEl("div", "names");
      names.append(rtEl("div", "title", m.title));
      if (m.subtitle) names.append(rtEl("div", "sub", m.subtitle));
      top.append(names, rtEl("span", "chip muted", m.age));
      body.append(top);
      if (m.tags.length) {
        const chips = rtEl("div", "chips");
        for (const t of m.tags) chips.append(rtEl("span", `chip ${t.tone}`, t.text));
        body.append(chips);
      }
      body.append(rtTiles(m.tiles), rtEl("div", `badge ${m.badge.tone}`, m.badge.text), rtEl("div", "note", m.note));
    } else {
      body.append(rtEl("div", `msg ${m.state === "down" ? "bad" : m.state === "reloaded" ? "pending" : "plain"}`, m.message));
      if (m.note) body.append(rtEl("div", "note", m.note));
    }
    card.replaceChildren(head, body);
  }

  function remove() {
    if (host) host.remove();
    host = null;
  }

  function reloaded() {                           // the extension was updated/reloaded: this page's copy is orphaned
    timers.forEach(clearInterval);
    render(boxModel({ reloaded: true }));
  }

  function refresh() {
    if (!current) return;
    if (!chrome.runtime || !chrome.runtime.id) return reloaded();
    const mint = current;
    try {
      chrome.runtime.sendMessage({ type: "coin", mint }, (resp) => {
        if (chrome.runtime.lastError) resp = { ok: false };
        if (mint === current) render(boxModel(resp));
      });
    } catch (e) {
      reloaded();
    }
  }

  function check() {                               // these sites change page without reloading
    const mint = extractMint(location.href);
    if (mint && mint === current && host && !host.isConnected && last) render(last);   // the page removed our box
    if (mint === current) return;
    current = mint;
    if (!mint) return remove();
    render({ state: "loading", message: "Looking up this coin..." });
    refresh();
  }

  check();
  timers.push(setInterval(check, 1000), setInterval(refresh, 30000));
})();
