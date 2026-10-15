// Toolbar pop-up, same Candle card: is the tracker running, and how many coins has it seen.
(() => {
  const style = document.createElement("style");
  style.textContent = CARD_CSS.replace(":host { all: initial; }", "");
  document.head.appendChild(style);

  function draw(s) {
    const card = rtEl("div", "card static");
    const body = rtEl("div", "body");
    if (s.running) {
      body.append(rtTiles(s.tiles));
    } else {
      body.append(rtEl("div", "msg bad", "The tracker isn't running"), rtEl("div", "note", s.hint));
    }
    body.append(rtEl("div", "note", "Watch-only: it never trades. No predictions yet."));
    card.append(rtHead(s.running ? "Running" : "Not running", s.running ? "good" : "bad"), body);
    document.getElementById("root").replaceChildren(card);
  }

  chrome.runtime.sendMessage({ type: "status" }, (resp) => {
    if (chrome.runtime.lastError) resp = { ok: false };
    draw(statusModel(resp));
  });
})();
