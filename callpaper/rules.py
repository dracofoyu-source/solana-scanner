"""The sell rules of RULES.md section 3, as pure functions. r = what selling now would give / what the trade cost."""
from callpaper.config import A_MAX_S, ARM_R, B_MAX_S, B_TAKE_R, C_MAX_S, STOP_R, TRAIL


def price_reason(rule, r, best_r):
    """Why `rule` sells at this check, or None."""
    if rule == "A":
        if r <= STOP_R:
            return "stop -30%"
        if best_r >= ARM_R and r <= TRAIL * best_r:
            return "trail 30%"
    elif rule == "B":
        if r >= B_TAKE_R:
            return "take +50%"
        if r <= STOP_R:
            return "stop -30%"
    return None


def time_reason(rule, age_s):
    """Why `rule` sells now that the trade is age_s old, or None."""
    limit, why = {"A": (A_MAX_S, "held 4 h"), "B": (B_MAX_S, "held 60 min"), "C": (C_MAX_S, "held 5 min")}[rule]
    return why if age_s >= limit else None
