import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import time
from tests._t import run
from discord_bot.addresses import find_addresses, looks_like_coin

PUMP = "E9uTKRzemitCqHivuL4d4MiRtY3hYUMrGTbJpEuXpump"          # a pump.fun coin (44 characters)
WALLET = "9sHpTfmVpCfP2zexRNK6j38NBchMv1RWpdXPK5NEcZan"        # a wallet (44 characters)


def test_finds_solana_addresses():
    assert find_addresses(f"look at {PUMP}, and my wallet is {WALLET}!") == [PUMP, WALLET]
    assert find_addresses(f"{PUMP} {PUMP}") == [PUMP]                      # once each
    assert find_addresses("A" * 20 + "0" + "B" * 19) == []                  # 0 / O / I / l are never in base58
    assert find_addresses("short 9sHpTfmVpCfP2zex") == [] and find_addresses("") == []


def test_caps_and_signatures():
    many = " ".join(PUMP[:-4] + f"{i:02d}".replace("0", "z") + "pq" for i in range(10))
    assert len(find_addresses(many)) == 3                                    # at most 3 per message
    sig = "5yXqciTtkEqHtGEiuzTn8nGqefQfqCWgnjjJ4aWAcpkScay3cZiAPomBHQEtoVaPkuQQXTNkBBnamb5woakr3L9E"
    assert len(sig) == 88 and find_addresses(f"tx {sig}") == []              # a transaction signature is not an address
    assert find_addresses("x" + "A" * 8 + PUMP + "B" * 8 + "x") == []       # inside a longer base58 run
    big = "hello " * 9000 + PUMP                                             # 54,000 characters, address at the end
    t = time.perf_counter()
    assert find_addresses(big) == [] and time.perf_counter() - t < 0.05     # only the first 4,000 characters are read


def test_looks_like_coin():
    assert looks_like_coin(PUMP) and not looks_like_coin(WALLET)


if __name__ == "__main__": run(globals())
