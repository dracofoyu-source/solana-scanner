// Toolbar pop-up, same Candle card: tracker status + "Running now" (biggest 1-hour rise -- already moving,
// not a prediction) with each coin's contract address and a copy button.
(() => {
  const style = document.createElement("style");
  style.textContent = CARD_CSS.replace(":host { all: initial; }", "");
  document.head.appendChild(style);
  const card = rtEl("div", "card static");
  document.getElementById("root").replaceChildren(card);

  function copy(text, btn) {
    const done = () => {
      btn.textContent = "Copied";
      btn.classList.add("done");
      setTimeout(() => { btn.textContent = "Copy CA"; btn.classList.remove("done"); }, 1500);
    };
    const fallback = () => {                       // older clipboard path, still allowed in extension pages
      const t = document.createElement("textarea");
      t.value = text;
      document.body.appendChild(t);
      t.select();
      document.execCommand("copy");
      t.remove();
      done();
    };
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(done, fallback);
    else fallback();
  }

  function link(href, text) {
    const a = rtEl("a", "lnk", text);
    a.href = href;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    return a;
  }

  function runningSection(m) {
    const sec = rtEl("div", "run");
    const head = rtEl("div", "runhead");
    head.append(rtEl("span", "h", "Running now"), rtEl("span", "side", m.note || "Already moving — not a prediction"));
    sec.append(head);
    if (m.state === "loading") sec.append(rtEl("div", "note", "Checking prices…"));
    if (m.state === "error" || m.state === "empty") sec.append(rtEl("div", "note", m.message));
    if (m.state === "ok") {
      if (m.stale) sec.append(rtEl("div", "note", "Prices are a little old (DexScreener didn't answer)"));
      for (const r of m.rows) {
        const row = rtEl("div", "row");
        const top = rtEl("div", "rtop");
        top.append(rtEl("span", "rt", r.title), rtEl("span", "chg good", r.change));
        const ca = rtEl("div", "rca");
        const btn = rtEl("button", "btn", "Copy CA");
        btn.title = r.mint;
        btn.addEventListener("click", () => copy(r.mint, btn));
        const short = rtEl("span", "mono", r.short);
        short.title = r.mint;
        ca.append(short, btn, link(r.pump, "pump.fun"), link(r.gmgn, "GMGN"));
        row.append(top, rtEl("div", "rsub muted", `${r.age} · ${r.sub}`), ca);
        sec.append(row);
      }
    }
    return sec;
  }

  function draw(s, running) {
    const body = rtEl("div", "body");
    if (s.running) {
      body.append(rtTiles(s.tiles));
    } else {
      body.append(rtEl("div", "msg bad", "The tracker isn't running"), rtEl("div", "note", s.hint));
    }
    body.append(rtEl("div", "note", "Watch-only: it never trades. No predictions yet."));
    const parts = [rtHead(s.running ? "Running" : "Not running", s.running ? "good" : "bad"), body];
    if (s.running && running) parts.push(runningSection(running));
    card.replaceChildren(...parts);
  }

  chrome.runtime.sendMessage({ type: "status" }, (resp) => {
    if (chrome.runtime.lastError) resp = { ok: false };
    const s = statusModel(resp);
    draw(s, s.running ? { state: "loading" } : null);
    if (!s.running) return;
    chrome.runtime.sendMessage({ type: "running" }, (r) => {
      if (chrome.runtime.lastError) r = { ok: false };
      const m = runningModel(r);
      draw(s, m.state === "down" ? { state: "error", message: "Prices unavailable right now" } : m);
    });
  });
})();
