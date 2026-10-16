"""Rolling knowledge for stage-2 clues that only ever contains the past.

The dataset sweep calls, in launch order: ctx = context.at(coin) (what was known just before the coin launched), then
add_launch(coin), add_trades(mint, trades), and -- when known -- add_graduation / add_runner. Facts become visible only
at the time they could really have been known: a trade once it had happened AND been downloaded, a graduation at its
time, and a runner's early buyers only once its 24 h grade existed (its real grade time when known). at() must be called in non-decreasing launch order;
the sets it returns are live views, valid until the next call.
"""
import bisect
import collections
import heapq
import re

PROVEN_DELAY_S = 25.5 * 3600
BOT_WINDOW_S, BOT_MIN_COINS = 3600, 5


def norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


class Context:
    def __init__(self):
        self.launches = collections.defaultdict(list)       # creator -> launch times (in order)
        self.grads = collections.defaultdict(list)          # creator -> graduation times (sorted)
        self.runners = collections.defaultdict(list)        # creator -> times their runners became known (sorted)
        self.names = collections.defaultdict(list)          # normalised name/ticker -> [(time, mint)]
        self.pending_trades = []                            # heap of (visible_at, ts, wallet, mint) not yet known
        self.window = []                                    # heap of (ts, wallet, mint) known, from the last BOT_WINDOW_S
        self.wallet_coins = collections.defaultdict(collections.Counter)
        self.bots = set()
        self.pending_runners = []                           # heap of (visible_at, seq, wallets)
        self.proven = set()
        self.seq = 0

    # ---------------------------------------------------------------- feeding
    def add_launch(self, coin):
        self.launches[coin.get("creator")].append(coin["created"])
        keys = {norm(coin.get("name")), norm(coin.get("symbol"))} - {""}
        for k in keys:
            self.names[k].append((coin["created"], coin["mint"]))

    def add_graduation(self, creator, ts):
        bisect.insort(self.grads[creator], ts)

    def add_runner(self, created, wallets, creator=None, visible_at=None):
        visible = visible_at if visible_at is not None else created + PROVEN_DELAY_S
        self.seq += 1
        heapq.heappush(self.pending_runners, (visible, self.seq, frozenset(wallets)))
        if creator is not None:
            bisect.insort(self.runners[creator], visible)

    def add_trades(self, mint, trades, seen_at=None):
        """seen_at[i]: when trade i was downloaded (None = never shown); a trade is known at max(ts, seen_at)."""
        for i, x in enumerate(trades or []):
            seen = x[0] if seen_at is None else seen_at[i]
            if seen is not None:
                heapq.heappush(self.pending_trades, (max(x[0], seen), x[0], x[1], mint))

    # ---------------------------------------------------------------- reading
    def _advance(self, now):
        while self.pending_trades and self.pending_trades[0][0] < now:
            _, ts, w, m = heapq.heappop(self.pending_trades)
            heapq.heappush(self.window, (ts, w, m))           # a late download can bring an older trade: keep ts order
            self.wallet_coins[w][m] += 1
            if self.wallet_coins[w][m] == 1 and len(self.wallet_coins[w]) == BOT_MIN_COINS:
                self.bots.add(w)
        while self.window and self.window[0][0] < now - BOT_WINDOW_S:
            ts, w, m = heapq.heappop(self.window)
            c = self.wallet_coins[w]
            c[m] -= 1
            if c[m] == 0:
                del c[m]
                if len(c) == BOT_MIN_COINS - 1:
                    self.bots.discard(w)
                if not c:
                    del self.wallet_coins[w]
        while self.pending_runners and self.pending_runners[0][0] <= now:
            self.proven |= heapq.heappop(self.pending_runners)[2]

    def at(self, coin):
        now = coin["created"]
        self._advance(now)
        creator = coin.get("creator")
        launches = self.launches.get(creator, [])
        same = {"1h": set(), "6h": set()}
        for k in {norm(coin.get("name")), norm(coin.get("symbol"))} - {""}:
            lst = self.names.get(k, [])
            for ts, mint in lst[bisect.bisect_left(lst, (now - 6 * 3600,)):]:   # jump straight to the 6 h window
                if ts >= now:
                    break
                if mint != coin.get("mint"):
                    same["6h"].add(mint)
                    if ts >= now - 3600:
                        same["1h"].add(mint)
        return {"bot_wallets": self.bots, "proven_wallets": self.proven,
                "creator_launches": bisect.bisect_left(launches, now),
                "creator_graduated": bisect.bisect_left(self.grads.get(creator, []), now),
                "creator_runners": bisect.bisect_right(self.runners.get(creator, []), now),
                "same_name_1h": len(same["1h"]), "same_name_6h": len(same["6h"])}
