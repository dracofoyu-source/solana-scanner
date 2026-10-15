// Toolbar pop-up: is the tracker running, and how many coins has it seen.
chrome.runtime.sendMessage({ type: "status" }, (resp) => {
  if (chrome.runtime.lastError) resp = { ok: false };
  document.getElementById("out").replaceChildren(...statusLines(resp).map((t) => {
    const line = document.createElement("div");
    line.textContent = t;
    return line;
  }));
});
