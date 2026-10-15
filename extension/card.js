// Candle-style card: styling + small builders shared by the page box (content.js) and the toolbar pop-up.
// Everything is built with textContent (no HTML from data). No animations (the owner's PC has them off).
const CARD_CSS = `
:host { all: initial !important; }
.card { position: fixed; right: 16px; bottom: 16px; z-index: 2147483647; width: 280px; max-width: calc(100vw - 32px);
  box-sizing: border-box; background: #1c1b17; color: #f1efe8; border: 1px solid #38362f; border-radius: 10px;
  font: 12px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; text-align: left; overflow: hidden;
  box-shadow: 0 6px 20px rgba(0, 0, 0, 0.35); }
.card.static { position: static; width: auto; max-width: none; box-shadow: none; border-radius: 0; border: 0; }
.card * { box-sizing: border-box; margin: 0; }
.head { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 7px 10px;
  border-bottom: 1px solid #38362f; user-select: none; }
.card.clickable .head { cursor: pointer; }
.card.folded .head { border-bottom: 0; }
.brand { display: flex; align-items: center; gap: 6px; font-weight: 600; white-space: nowrap; }
.dot { width: 8px; height: 8px; border-radius: 50%; background: #FF9A1F; flex: none; }
.side { font-size: 11px; color: #aaa79e; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.body { padding: 9px 10px 10px; display: flex; flex-direction: column; gap: 8px; }
.card.folded .body { display: none; }
.top { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; }
.names { min-width: 0; }
.title { font-size: 15px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sub { font-size: 11px; color: #aaa79e; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.chips { display: flex; flex-wrap: wrap; gap: 6px; }
.chip { display: inline-block; font-size: 11px; padding: 1px 8px; border-radius: 999px; white-space: nowrap; }
.tiles { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; }
.tile { background: #24231e; border-radius: 7px; padding: 6px 8px; min-width: 0; }
.tile .k { font-size: 11px; color: #aaa79e; }
.tile .v { font-size: 15px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.badge { font-size: 11.5px; padding: 5px 8px; border-radius: 7px; }
.note { font-size: 11px; color: #8a867d; font-style: italic; }
.msg { font-size: 12px; }
.plain { color: #f1efe8; }
.muted { color: #aaa79e; }
.good { color: #42cba0; }
.bad { color: #eb7b87; }
.pending { color: #FF9A1F; }
.chip.plain, .chip.muted, .badge.plain, .badge.muted { background: #2a2924; }
.chip.good, .badge.good { background: #173a30; }
.chip.bad, .badge.bad { background: #3d1d22; }
.chip.pending, .badge.pending { background: #3a2a10; }
.run { display: flex; flex-direction: column; gap: 6px; padding: 9px 10px 10px; border-top: 1px solid #38362f; }
.runhead { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
.runhead .h { font-weight: 600; }
.row { background: #24231e; border-radius: 7px; padding: 7px 8px; display: flex; flex-direction: column; gap: 3px; }
.rtop { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
.rt { font-size: 13px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.chg { font-weight: 600; white-space: nowrap; }
.rsub { font-size: 11px; }
.rca { display: flex; align-items: center; gap: 8px; font-size: 11px; flex-wrap: wrap; }
.mono { font-family: ui-monospace, Consolas, monospace; color: #aaa79e; }
.btn { background: #3a2a10; color: #FF9A1F; border: 0; border-radius: 5px; padding: 2px 8px; font: inherit; cursor: pointer; }
.btn.done { background: #173a30; color: #42cba0; }
.btn.fail { background: #3d1d22; color: #eb7b87; }
.full { font-family: ui-monospace, Consolas, monospace; font-size: 10.5px; color: #d8d5cc; word-break: break-all;
  user-select: all; background: #1c1b17; border-radius: 5px; padding: 3px 6px; }
a.lnk { color: #FF9A1F; text-decoration: none; }
a.lnk:hover { text-decoration: underline; }
`;

function rtEl(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = text;
  return e;
}

function rtHead(sideText, sideTone) {
  const head = rtEl("div", "head");
  const brand = rtEl("span", "brand");
  brand.append(rtEl("span", "dot"), rtEl("span", null, "Runner tracker"));
  head.append(brand, sideTone ? rtEl("span", `chip ${sideTone}`, sideText) : rtEl("span", "side", sideText));
  return head;
}

function rtTiles(tiles) {
  const grid = rtEl("div", "tiles");
  for (const t of tiles) {
    const tile = rtEl("div", "tile");
    tile.append(rtEl("div", "k", t.label), rtEl("div", `v ${t.tone || "plain"}`, t.value));
    grid.append(tile);
  }
  return grid;
}

if (typeof module !== "undefined") module.exports = { CARD_CSS };
