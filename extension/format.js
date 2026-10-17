// Turns the tracker's answers into what the Candle-style card shows (plain data; content.js / popup.js draw it).
// tone: "plain" | "muted" | "good" (teal) | "bad" (pink) | "pending" (orange)
const NOTE = "No predictions yet — the tracker is still collecting data.";

function num(n) {
  return Number(n || 0).toLocaleString("en-US");
}

function age(min) {
  if (min < 60) return `${Math.round(min)} min old`;
  if (min < 48 * 60) return `${(min / 60).toFixed(1)} h old`;
  return `${Math.round(min / 1440)} days old`;
}

function title(c) {
  if (c.symbol) return c.symbol;
  if (c.name) return c.name;
  return c.mint && c.mint.length > 10 ? `${c.mint.slice(0, 4)}…${c.mint.slice(-4)}` : c.mint;
}

function graduated(c) {
  if (!c.graduated_at) return { label: "Graduated", value: "Not yet", tone: "muted" };
  const m = (c.graduated_at - c.created) / 60;
  return { label: "Graduated", value: m < 1 ? "At launch" : `After ${Math.round(m)} min`, tone: "good" };
}

function badge(c) {
  if (c.graded === 2) return { text: "Grade: history incomplete", tone: "muted" };
  if (c.graded === 1) {
    if (!c.grades.length) return { text: "Never traded", tone: "muted" };
    const pre = c.grades.every((g) => g.audit) ? "Spot-check: " : "";
    const ran = c.grades.find((g) => g.runner);
    if (ran) {
      return { text: `${pre}Ran 10x after the ${ran.moment}-min mark (in ${Math.round(ran.mins_to_10x)} min, best ${ran.peak_x}x)`,
        tone: "good" };
    }
    const g = c.grades[0];
    const text = `No 10x (best ${g.peak_x}x after the ${g.moment}-min mark)`;
    return { text: pre ? pre + text.charAt(0).toLowerCase() + text.slice(1) : text, tone: "muted" };
  }
  const left = 25.5 - c.age_min / 60;
  if (left > 1) return { text: `24 h grade in ${Math.floor(left)} h`, tone: "pending" };
  if (left > 0) return { text: "24 h grade within the hour", tone: "pending" };
  // graduated or busy coins are graded (retries run until 80 h); only coins that never did anything are skipped
  return c.graduated_at || c.trades_saved > 0
    ? { text: "24 h grade not done yet", tone: "pending" }
    : { text: "Not graded (it stayed quiet)", tone: "muted" };
}

function boxModel(resp) {
  if (resp && resp.reloaded) return { state: "reloaded", message: "Extension was updated — refresh this page" };
  if (!resp || !resp.ok) return { state: "down", message: "Tracker not running" };
  const c = resp.data;
  if (!c || !c.known) {
    return { state: "unknown",
      message: "Not recorded by the tracker (launched before it started, or not a pump.fun launch).", note: NOTE };
  }
  return {
    state: "ok",
    title: title(c),
    subtitle: c.symbol && c.name ? c.name : null,
    age: age(c.age_min),
    tags: c.instant ? [{ text: "Copycat instant coin", tone: "bad" }] : [],
    tiles: [
      { label: "Busiest 5 min", value: num(c.peak_m5), tone: "plain" },
      { label: "Trades saved", value: num(c.trades_saved), tone: "plain" },
      { label: "Snapshots", value: num(c.snapshots), tone: "plain" },
      graduated(c)],
    badge: badge(c),
    note: NOTE,
  };
}

function statusModel(resp) {
  if (!resp || !resp.ok) return { running: false, hint: "Start it with start_tracker.ps1" };
  const s = resp.data;
  const last = s.last_launch ? `${Math.round((s.now - s.last_launch) / 60)} min ago` : "none yet";
  return { running: true, tiles: [
    { label: "Last hour", value: num(s.coins_last_hour), tone: "plain" },
    { label: "Last 24 h", value: num(s.coins_24h), tone: "plain" },
    { label: "All coins", value: num(s.coins_total), tone: "plain" },
    { label: "Last launch", value: last, tone: "plain" }] };
}

// ---- "Running now" list in the pop-up (owner, 15 Oct): biggest 1-hour rise, already moving -- not a prediction
const RUN_NOTE = "Already moving — not a prediction";
const CA_RE = /^[1-9A-HJ-NP-Za-km-z]{32,44}$/;

function money(v) {
  if (v >= 1e6) return `$${(v / 1e6).toFixed(1)}M`;
  if (v >= 1e3) return `$${(v / 1e3).toFixed(1)}K`;
  return `$${Math.round(v)}`;
}

function m5Part(v) {
  if (v === null || v === undefined || !Number.isFinite(v)) return null;
  const r = Math.round(v);
  if (r === 0) return { text: "5 min: ±0%", tone: "muted" };
  return r > 0 ? { text: `5 min: +${r}%`, tone: "good" } : { text: `5 min: −${Math.abs(r)}%`, tone: "bad" };
}

// the coin's buttons (links.js, loaded first in the pop-up; node tests load it here; the page box doesn't use them)
function runLinks(mint) {
  return (typeof coinLinks === "function" ? coinLinks : require("./links.js").coinLinks)(mint);
}

function runningModel(resp) {
  if (!resp || !resp.ok) return { state: "down" };
  const d = resp.data || {};
  if (d.error) return { state: "error", message: "Prices unavailable right now" };
  const rows = (d.coins || []).filter((c) => CA_RE.test(c.mint || "")).map((c) => ({
    title: c.symbol || c.name || `${c.mint.slice(0, 4)}…${c.mint.slice(-4)}`,
    age: age(c.age_min),
    // DexScreener's 1-hour change covers the coin's whole life when it's younger than an hour
    change: `+${Math.round(c.change_h1).toLocaleString("en-US")}% ${c.age_min < 60 ? "since launch" : "in 1 h"}`,
    sub: `MC ${money(c.mc)}`,
    m5: m5Part(c.change_m5),
    mint: c.mint,
    links: runLinks(c.mint),
  }));
  if (!rows.length) {
    return { state: "empty", message: "None of the 60 busiest coins checked is up 20%+ in the last hour with $10K+ size" };
  }
  const staleNote = d.stale && d.updated && d.now
    ? `Prices from ${Math.round((d.now - d.updated) / 60)} min ago (DexScreener didn't answer)` : null;
  return { state: "ok", staleNote, rows, note: RUN_NOTE };
}

if (typeof module !== "undefined") module.exports = { boxModel, statusModel, runningModel, NOTE, RUN_NOTE };
