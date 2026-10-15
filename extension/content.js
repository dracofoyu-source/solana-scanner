// Draws the tracker's info box on pump.fun / GMGN coin pages. Reads only the page's address (URL);
// writes only plain text (textContent), so nothing from a page or a coin name can run as code.
(() => {
  const BOX_ID = "runner-tracker-box";
  let current = null;
  const timers = [];

  function reloaded() {                           // the extension was updated/reloaded: this page's copy is orphaned
    timers.forEach(clearInterval);
    render(boxLines({ reloaded: true }));
  }

  function render(lines) {
    let box = document.getElementById(BOX_ID);
    if (!box) {
      box = document.createElement("div");
      box.id = BOX_ID;
      const head = document.createElement("div");
      head.className = "rt-head";
      head.textContent = "Runner tracker (watch-only)";
      head.title = "Click to fold / unfold";
      head.addEventListener("click", () => {
        const folded = box.classList.toggle("rt-collapsed");
        try { sessionStorage.setItem("rt-collapsed", folded ? "1" : ""); } catch (e) { /* storage blocked: fine */ }
      });
      const body = document.createElement("div");
      body.className = "rt-body";
      box.append(head, body);
      try { if (sessionStorage.getItem("rt-collapsed")) box.classList.add("rt-collapsed"); } catch (e) { /* fine */ }
      document.documentElement.appendChild(box);
    }
    box.querySelector(".rt-body").replaceChildren(...lines.map((t) => {
      const line = document.createElement("div");
      line.textContent = t;
      return line;
    }));
  }

  function refresh() {
    if (!current) return;
    if (!chrome.runtime || !chrome.runtime.id) return reloaded();
    const mint = current;
    try {
      chrome.runtime.sendMessage({ type: "coin", mint }, (resp) => {
        if (chrome.runtime.lastError) resp = { ok: false };
        if (mint === current) render(boxLines(resp));
      });
    } catch (e) {
      reloaded();
    }
  }

  function check() {                               // these sites change page without reloading
    const mint = extractMint(location.href);
    if (mint === current) return;
    current = mint;
    if (!mint) {
      const old = document.getElementById(BOX_ID);
      if (old) old.remove();
      return;
    }
    render(["Looking up this coin..."]);
    refresh();
  }

  check();
  timers.push(setInterval(check, 1000), setInterval(refresh, 30000));
})();
