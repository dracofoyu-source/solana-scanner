// Where a coin's buttons go (owner, 17 Oct 2026: Terminal and Fomo instead of pump.fun and GMGN). One place for the
// addresses: the pop-up's lists and the notification click both use these. Loaded before format.js / notify.js in the
// pop-up and by background.js; node tests require it.
const COIN_SITES = [
  { label: "Terminal", url: (mint) => `https://trade.padre.gg/trade/solana/${mint}` },
  { label: "Fomo", url: (mint) => `https://fomo.family/tokens/solana/${mint}` },
];

function coinLinks(mint) {
  return COIN_SITES.map((s) => ({ label: s.label, href: s.url(mint) }));
}

if (typeof module !== "undefined") module.exports = { COIN_SITES, coinLinks };
