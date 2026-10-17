const test = require("node:test");
const assert = require("node:assert");
const { extractMint } = require("../../extension/mint.js");

const M = "CQCDTp8rsFV3PhaPeYjcCW5LdGTxi6jFx7eC3UXnpump";

test("pump.fun coin pages", () => {
  assert.strictEqual(extractMint(`https://pump.fun/coin/${M}`), M);
  assert.strictEqual(extractMint(`https://pump.fun/coin/${M}?include-nsfw=true`), M);
  assert.strictEqual(extractMint(`https://www.pump.fun/coin/${M}#chart`), M);
});

test("gmgn coin pages incl. referral links", () => {
  assert.strictEqual(extractMint(`https://gmgn.ai/sol/token/${M}`), M);
  assert.strictEqual(extractMint(`https://gmgn.ai/sol/token/abc123_${M}?tab=activity`), M);
});

test("Terminal and Fomo coin pages (owner, 17 Oct)", () => {
  assert.strictEqual(extractMint(`https://trade.padre.gg/trade/solana/${M}`), M);
  assert.strictEqual(extractMint(`https://trade.padre.gg/trade/solana/${M}?rk=abc`), M);   // a referral tag
  assert.strictEqual(extractMint(`https://fomo.family/tokens/solana/${M}`), M);
  assert.strictEqual(extractMint(`https://www.fomo.family/tokens/solana/${M}#chart`), M);
  assert.strictEqual(extractMint(`https://fomo.family/token/solana/${M}`), M);
  // their other pages, and a signed-out Terminal's sign-in page (the coin is only in the query string)
  assert.strictEqual(extractMint(`https://trade.padre.gg/sign-in?backToUrl=%2Ftrade%2Fsolana%2F${M}`), null);
  assert.strictEqual(extractMint(`https://trade.padre.gg/trade/base/0x55d398326f99059fF775485246999027B3197955`), null);
  assert.strictEqual(extractMint(`https://fomo.family/tokens/base/${M}`), null);
  assert.strictEqual(extractMint("https://fomo.family/"), null);
  assert.strictEqual(extractMint(`https://padre.gg.evil.com/trade/solana/${M}`), null);
  assert.strictEqual(extractMint(`https://fomo.family.evil.com/tokens/solana/${M}`), null);
});

test("not a Solana coin page -> null", () => {
  assert.strictEqual(extractMint("https://pump.fun/board"), null);
  assert.strictEqual(extractMint(`https://gmgn.ai/bsc/token/0x55d398326f99059fF775485246999027B3197955`), null);
  assert.strictEqual(extractMint(`https://gmgn.ai/sol/address/${M}`), null);
  assert.strictEqual(extractMint("not a url"), null);
});

test("look-alike hosts -> null", () => {
  assert.strictEqual(extractMint(`https://evil.com/coin/${M}`), null);
  assert.strictEqual(extractMint(`https://pump.fun.evil.com/coin/${M}`), null);
  assert.strictEqual(extractMint(`http://pump.fun/coin/${M}`), null);   // https only
});

test("bad addresses -> null", () => {
  assert.strictEqual(extractMint(`https://pump.fun/coin/${M.slice(0, 31)}`), null);   // too short
  assert.strictEqual(extractMint(`https://pump.fun/coin/0${M.slice(1)}`), null);      // 0 isn't base58
  assert.strictEqual(extractMint(`https://pump.fun/coin/${M}x/extra`), null);
});
