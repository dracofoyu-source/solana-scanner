// Toolbar pop-up, same Candle card: tracker status, the live "Alerts" (stage 3: latest 5 with their 24 h grades,
// each marked with its own idea's status, and the scorecard's verdict; opening the pop-up clears the badge number) +
// "Running now" (biggest 1-hour rise -- already moving, not a prediction) with each coin's contract address and a
// copy button.
(() => {
  const style = document.createElement("style");
  // an alert's grade may be long ("Price history incomplete (counts as $50 lost)"): it wraps instead of spilling out
  style.textContent = CARD_CSS.replace(":host { all: initial !important; }", "")
    + ".alerts .rt { flex: none; max-width: 50%; } .alerts .chg { white-space: normal; text-align: right; }";
  document.head.appendChild(style);
  const card = rtEl("div", "card static");
  document.getElementById("root").replaceChildren(card);

  function copy(text, btn) {
    const show = (ok) => {
      btn.textContent = ok ? "Copied" : "Copy failed";
      btn.classList.add(ok ? "done" : "fail");
      setTimeout(() => { btn.textContent = "Copy CA"; btn.classList.remove("done", "fail"); }, ok ? 1500 : 4000);
    };
    const fallback = () => {                       // older clipboard path, still allowed in extension pages
      const t = document.createElement("textarea");
      t.value = text;
      document.body.appendChild(t);
      t.select();
      let ok = false;
      try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
      t.remove();
      show(ok);                                    // never say "Copied" unless it really was
    };
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(() => show(true), fallback);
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
      if (m.staleNote) sec.append(rtEl("div", "note pending", m.staleNote));
      for (const r of m.rows) {
        const row = rtEl("div", "row");
        const top = rtEl("div", "rtop");
        top.append(rtEl("span", "rt", r.title), rtEl("span", "chg good", r.change));
        const sub = rtEl("div", "rsub muted", `${r.age} · ${r.sub}`);
        if (r.m5) sub.append(" · ", rtEl("span", r.m5.tone, r.m5.text));   // a coin dumping right now shows pink
        const full = rtEl("div", "full", r.mint);                          // the whole address, selectable by hand
        const ca = rtEl("div", "rca");
        const btn = rtEl("button", "btn", "Copy CA");
        btn.addEventListener("click", () => copy(r.mint, btn));
        ca.append(btn, link(r.pump, "pump.fun"), link(r.gmgn, "GMGN"));
        row.append(top, sub, full, ca);
        sec.append(row);
      }
    }
    return sec;
  }

  function alertsSection(m) {
    const sec = rtEl("div", "run alerts");
    const head = rtEl("div", "runhead");
    head.append(rtEl("span", "h", "Alerts"), rtEl("span", "side", m.status || ""));
    sec.append(head);
    if (m.state === "loading") sec.append(rtEl("div", "note", "Checking alerts…"));
    if (m.state === "down") sec.append(rtEl("div", "note", "Alerts unavailable (an older tracker, or busy)"));
    if (m.state === "empty") sec.append(rtEl("div", "note", m.message));
    if (m.state === "ok") {
      for (const r of m.rows) {
        const row = rtEl("div", "row");
        const top = rtEl("div", "rtop");
        top.append(rtEl("span", "rt", r.title), rtEl("span", `chg ${r.grade.tone}`, r.grade.text));
        const ca = rtEl("div", "rca");
        const btn = rtEl("button", "btn", "Copy CA");
        btn.addEventListener("click", () => copy(r.mint, btn));
        ca.append(btn, link(r.pump, "pump.fun"), link(r.gmgn, "GMGN"));
        row.append(top, rtEl("div", "rsub muted", r.sub), ca);
        sec.append(row);
      }
    }
    if (m.note) sec.append(rtEl("div", "note", m.note));
    return sec;
  }

  let alerts = null;
  function draw(s, running) {
    const body = rtEl("div", "body");
    if (s.running) {
      body.append(rtTiles(s.tiles));
    } else {
      body.append(rtEl("div", "msg bad", "The tracker isn't running"), rtEl("div", "note", s.hint));
    }
    body.append(rtEl("div", "note", "Watch-only: it never trades."));
    const parts = [rtHead(s.running ? "Recording" : "Not recording", s.running ? "good" : "bad"), body];
    if (s.running && alerts) parts.push(alertsSection(alerts));
    if (s.running && running) parts.push(runningSection(running));
    card.replaceChildren(...parts);
  }

  chrome.runtime.sendMessage({ type: "status" }, (resp) => {
    if (chrome.runtime.lastError) resp = { ok: false };
    const s = statusModel(resp);
    let run = s.running ? { state: "loading" } : null;
    alerts = s.running ? { state: "loading" } : null;
    draw(s, run);
    if (!s.running) return;
    chrome.runtime.sendMessage({ type: "alerts" }, (a) => {
      if (chrome.runtime.lastError || !a) a = { alerts: { ok: false } };
      alerts = alertsModel(a.alerts, a.card, Date.now() / 1000);
      draw(s, run);
    });
    chrome.runtime.sendMessage({ type: "running" }, (r) => {
      if (chrome.runtime.lastError) r = { ok: false };
      const m = runningModel(r);
      run = m.state === "down" ? { state: "error", message: "Prices unavailable right now" } : m;
      draw(s, run);
    });
  });
})();
