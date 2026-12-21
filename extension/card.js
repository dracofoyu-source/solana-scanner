// Candle-style card: styling + small builders shared by the page box (content.js) and the toolbar pop-up.
// Everything is built with textContent (no HTML from data). No animations (the owner's PC has them off).
const CARD_CSS = `
:host { all: initial !important; }
.card { position: fixed; right: 16px; bottom: 16px; z-index: 2147483647; width: 296px; max-width: calc(100vw - 32px);
  box-sizing: border-box; background: #15140f; color: #f3f1ea; border: 1px solid #34322b; border-radius: 14px;
  font: 12px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; text-align: left; overflow: hidden;
  font-variant-numeric: tabular-nums; box-shadow: 0 12px 32px rgba(0, 0, 0, 0.5), 0 0 0 1px rgba(0, 0, 0, 0.4); }
.card.static { position: static; width: auto; max-width: none; box-shadow: none; border-radius: 0; border: 0; }
.card * { box-sizing: border-box; margin: 0; }
.head { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 11px 14px;
  border-bottom: 1px solid #2a2822; background: linear-gradient(180deg, #1d1b15, #15140f); user-select: none; }
.card.clickable .head { cursor: pointer; }
.card.folded .head { border-bottom: 0; }
.brand { display: flex; align-items: center; gap: 8px; font-size: 13px; font-weight: 700; letter-spacing: .01em;
  white-space: nowrap; }
.dot { width: 8px; height: 8px; border-radius: 50%; background: #ff9a1f; flex: none;
  box-shadow: 0 0 0 3px rgba(255, 154, 31, 0.18), 0 0 10px rgba(255, 154, 31, 0.55); }
.side { font-size: 11px; color: #8f8b80; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.body { padding: 12px 14px 14px; display: flex; flex-direction: column; gap: 10px; }
.card.folded .body { display: none; }
.top { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; }
.names { min-width: 0; }
.title { font-size: 17px; font-weight: 700; letter-spacing: -0.01em; overflow: hidden; text-overflow: ellipsis;
  white-space: nowrap; }
.sub { font-size: 11px; color: #8f8b80; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.chips { display: flex; flex-wrap: wrap; gap: 6px; }
.chip { display: inline-flex; align-items: center; font-size: 11px; font-weight: 600; padding: 2px 9px;
  border-radius: 999px; white-space: nowrap; border: 1px solid transparent; }
.head .chip.good::before, .head .chip.bad::before { content: ""; width: 6px; height: 6px; border-radius: 50%;
  background: currentColor; margin-right: 6px; }
.tiles { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.tile { background: #1e1d17; border: 1px solid #2c2a23; border-radius: 10px; padding: 8px 10px 9px; min-width: 0; }
.tile .k { font-size: 10px; font-weight: 600; letter-spacing: .07em; text-transform: uppercase; color: #7d796e; }
.tile .v { font-size: 16px; font-weight: 700; letter-spacing: -0.01em; margin-top: 1px; overflow: hidden;
  text-overflow: ellipsis; white-space: nowrap; }
.badge { font-size: 11.5px; font-weight: 600; padding: 7px 10px; border-radius: 9px; border: 1px solid transparent; }
.note { font-size: 11px; color: #77736a; }
.msg { font-size: 12.5px; font-weight: 600; }
.plain { color: #f3f1ea; }
.muted { color: #9a968b; }
.good { color: #3fd0a4; }
.bad { color: #f0808c; }
.pending { color: #ffa53a; }
.chip.plain, .chip.muted, .badge.plain, .badge.muted { background: #24231d; border-color: #312f28; }
.chip.good, .badge.good { background: rgba(63, 208, 164, 0.12); border-color: rgba(63, 208, 164, 0.28); }
.chip.bad, .badge.bad { background: rgba(240, 128, 140, 0.12); border-color: rgba(240, 128, 140, 0.3); }
.chip.pending, .badge.pending { background: rgba(255, 154, 31, 0.11); border-color: rgba(255, 154, 31, 0.28); }
.run { display: flex; flex-direction: column; gap: 8px; padding: 13px 14px 14px; border-top: 1px solid #2a2822; }
.runhead { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; margin-bottom: 1px; }
.runhead .h { font-size: 10.5px; font-weight: 700; letter-spacing: .09em; text-transform: uppercase; color: #c9c5ba;
  white-space: nowrap; }
.runhead .side { font-size: 10.5px; color: #77736a; }
.row { background: #1e1d17; border: 1px solid #2c2a23; border-radius: 11px; padding: 10px 11px 11px; display: flex;
  flex-direction: column; gap: 5px; }
.rtop { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.rt { font-size: 14px; font-weight: 700; letter-spacing: .01em; overflow: hidden; text-overflow: ellipsis;
  white-space: nowrap; }
.chg { font-size: 11.5px; font-weight: 700; white-space: nowrap; }
.rtop .chg { padding: 2px 8px; border-radius: 7px; border: 1px solid transparent; }
.rtop .chg.good { background: rgba(63, 208, 164, 0.12); border-color: rgba(63, 208, 164, 0.25); }
.rtop .chg.bad { background: rgba(240, 128, 140, 0.12); border-color: rgba(240, 128, 140, 0.28); }
.rtop .chg.pending { background: rgba(255, 154, 31, 0.1); border-color: rgba(255, 154, 31, 0.25); }
.rtop .chg.muted, .rtop .chg.plain { background: #24231d; border-color: #312f28; }
.rsub { font-size: 11px; }
.rca { display: flex; align-items: center; gap: 6px; font-size: 11px; flex-wrap: wrap; margin-top: 3px; }
.mono { font-family: ui-monospace, Consolas, monospace; color: #9a968b; }
.btn { background: #ff9a1f; color: #1d1203; border: 1px solid #ff9a1f; border-radius: 7px; padding: 3px 10px;
  font: inherit; font-weight: 700; cursor: pointer; }
.btn:hover { background: #ffad4d; border-color: #ffad4d; }
.btn.done { background: #3fd0a4; border-color: #3fd0a4; color: #062218; }
.btn.fail { background: #f0808c; border-color: #f0808c; color: #2a070c; }
.full { font-family: ui-monospace, "Cascadia Mono", Consolas, monospace; font-size: 10px; color: #cfcbc0;
  word-break: break-all; user-select: all; background: #121109; border: 1px solid #2a2822; border-radius: 7px;
  padding: 5px 7px; margin-top: 2px; letter-spacing: -0.01em; }
a.lnk { color: #e6e2d8; text-decoration: none; background: #25241e; border: 1px solid #36342c; border-radius: 7px;
  padding: 3px 10px; font-weight: 600; }
a.lnk:hover { color: #ff9a1f; border-color: rgba(255, 154, 31, 0.5); }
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
