// Reads a Solana coin address from a pump.fun or GMGN coin-page link; null for anything else.
const MINT_RE = /^[1-9A-HJ-NP-Za-km-z]{32,44}$/;

function extractMint(href) {
  let u;
  try {
    u = new URL(href);
  } catch (e) {
    return null;
  }
  if (u.protocol !== "https:") return null;
  const parts = u.pathname.split("/").filter(Boolean);
  let cand = null;
  if (u.hostname === "pump.fun" || u.hostname === "www.pump.fun") {
    if (parts.length === 2 && parts[0] === "coin") cand = parts[1];
  } else if (u.hostname === "gmgn.ai" || u.hostname === "www.gmgn.ai") {
    if (parts.length === 3 && parts[0] === "sol" && parts[1] === "token") {
      const seg = parts[2];
      const i = seg.lastIndexOf("_");                 // referral links look like <code>_<address>
      cand = i >= 0 ? seg.slice(i + 1) : seg;
    }
  }
  return cand && MINT_RE.test(cand) ? cand : null;
}

if (typeof module !== "undefined") module.exports = { extractMint };
