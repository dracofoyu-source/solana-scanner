"""Finding Solana addresses in chat messages."""
import re

B58 = "1-9A-HJ-NP-Za-km-z"                     # base58: no 0, O, I or l
ADDRESS = re.compile(f"(?<![{B58}])[{B58}]{{32,44}}(?![{B58}])")
MAX_PER_MESSAGE = 3
READ_CHARS = 4000


def find_addresses(text):
    """Unique addresses in order, at most 3, from the first 4,000 characters. A longer base58 run (a transaction
    signature, or something glued to an address) is not an address."""
    out = []
    for m in ADDRESS.finditer((text or "")[:READ_CHARS]):
        if m.group() not in out:
            out.append(m.group())
            if len(out) == MAX_PER_MESSAGE:
                break
    return out


def looks_like_coin(addr):
    return addr.endswith("pump")
