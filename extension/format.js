// Turns the tracker's answer about a coin into the lines shown in the box (plain text only).
const LABEL = "No predictions yet -- the tracker is still collecting data.";

function ago(min) {
  if (min < 60) return `${Math.round(min)} min ago`;
  if (min < 48 * 60) return `${(min / 60).toFixed(1)} h ago`;
  return `${Math.round(min / 1440)} days ago`;
}

function gradeLine(c) {
  if (c.graded === 2) return "24 h grade: history incomplete";
  if (c.graded === 1) {
    if (!c.grades.length) return "24 h grade: never traded";
    const what = c.grades.every((g) => g.audit) ? "24 h spot-check grade" : "24 h grade";
    const ran = c.grades.find((g) => g.runner);
    if (ran) {
      return `${what}: ran 10x after the ${ran.moment}-min mark, in ${Math.round(ran.mins_to_10x)} min (best ${ran.peak_x}x)`;
    }
    const g = c.grades[0];
    return `${what}: no 10x (best ${g.peak_x}x after the ${g.moment}-min mark)`;
  }
  if (c.age_min <= 26 * 60) return "24 h grade: comes 25.5 h after launch";
  // graduated or busy coins are graded (retries run until 80 h); only coins that never did anything are skipped
  return c.graduated_at || c.trades_saved > 0 ? "24 h grade: not done yet" : "24 h grade: not graded (it stayed quiet)";
}

function boxLines(resp) {
  if (resp && resp.reloaded) return ["Extension was updated -- refresh this page"];
  if (!resp || !resp.ok) return ["Tracker not running"];
  const c = resp.data;
  if (!c || !c.known) {
    return ["Not recorded by the tracker (launched before it started, or not a pump.fun launch).", LABEL];
  }
  const lines = [];
  const title = [c.symbol, c.name ? `(${c.name})` : ""].filter(Boolean).join(" ");
  if (title) lines.push(title);
  lines.push(`Launched ${ago(c.age_min)}`);
  if (c.instant) lines.push("Copycat instant coin (creator bought the whole curve at launch)");
  if (c.graduated_at) {
    const m = (c.graduated_at - c.created) / 60;
    lines.push(m < 1 ? "Graduated at launch" : `Graduated ${Math.round(m)} min after launch`);
  } else {
    lines.push("Not graduated");
  }
  lines.push(`Busiest 5 min: ${c.peak_m5 ?? 0} trades`);
  lines.push(`Trades saved: ${c.trades_saved}`);
  lines.push(`Snapshots: ${c.snapshots}`);
  lines.push(gradeLine(c));
  lines.push(LABEL);
  return lines;
}

function statusLines(resp) {
  if (!resp || !resp.ok) return ["Tracker not running", "Start it with start_tracker.ps1"];
  const s = resp.data;
  const last = s.last_launch ? `Last launch seen: ${Math.round((s.now - s.last_launch) / 60)} min ago` : "No launches yet";
  return ["Tracker is running", `Coins in the last hour: ${s.coins_last_hour}`, `Coins in the last 24 h: ${s.coins_24h}`,
    `Coins recorded in total: ${s.coins_total}`, last];
}

if (typeof module !== "undefined") module.exports = { boxLines, statusLines, LABEL };
