"""Per-account versions: one slightly different copy of every clip for each account.

Clippers who post a campaign to several accounts must not upload the same file twice.
With `accounts: [a, b]` (or `render --account a --account b`) every clip is rendered once
per account into clips/<account>/. The variation seed includes the account name, so zoom,
caption size/position, caption variant and hashtag order all differ, plus two extra safe
differences that only account versions get:

- a tiny colour/brightness/saturation shift (variation.color_jitter, default +/-2%);
- the start and the end move by up to variation.trim_jitter seconds (default 0.2), but
  never into a word: the clip still starts and ends in a gap between words.

Nothing is ever mirrored: flipping the picture would mirror the text in the video.
"""
from __future__ import annotations

import random

from .util import ClipperError, slugify


def account_list(cfg: dict) -> list[str]:
    """The configured account names, cleaned and de-duplicated ([] = no per-account versions).

    Accepts a list or a comma-separated string. Raises when two names would share a folder."""
    raw = cfg.get("accounts") or []
    if isinstance(raw, str):
        raw = raw.split(",")
    names, folders = [], {}
    for item in raw:
        for name in str(item).split(","):
            name = name.strip()
            if not name or name in names:
                continue
            d = account_dir(name)
            if d in folders:
                raise ClipperError(f"The accounts '{folders[d]}' and '{name}' would share the folder "
                                   f"clips/{d}/. Give them more different names.")
            folders[d] = name
            names.append(name)
    return names


def account_dir(name: str) -> str:
    """Folder name for an account ("@Clips Daily" -> "clips-daily")."""
    return slugify(name, 40)


def _rng(seed: str, account: str) -> random.Random:
    return random.Random(f"{seed}-account-extra-{account}")


def look_filter(seed: str, account: str, amount: float) -> str | None:
    """ffmpeg filter for a tiny colour/brightness/saturation shift of up to +/-amount
    (0.02 = 2%). Uses `hue` (in every ffmpeg build): b is brightness where 1 = 10%,
    s is saturation, h a hue turn in degrees (up to 100x amount, so 2 degrees at 2%)."""
    amount = max(0.0, min(0.1, float(amount)))
    if amount <= 0:
        return None
    r = _rng(seed, account)
    b = r.uniform(-1, 1) * amount * 10
    s = 1 + r.uniform(-1, 1) * amount
    h = r.uniform(-1, 1) * amount * 100
    return f"hue=h={h:.3f}:s={s:.4f}:b={b:.4f}"


def _word_gap(words: list[dict], t: float) -> tuple[float, float]:
    """The silent stretch (lo, hi) around time t: from the end of the word before t to the
    start of the word after it. Words that overlap t make the gap empty (lo = hi = t)."""
    lo, hi = float("-inf"), float("inf")
    for w in words:
        s, e = float(w["start"]), float(w["end"])
        if s < t < e:
            return t, t
        if e <= t:
            lo = max(lo, e)
        elif s >= t:
            hi = min(hi, s)
    return lo, hi


def trim_spans(spans: list[list[float]], words: list[dict], seed: str, account: str, amount: float,
               window: list[float] | None = None, min_seconds: float | None = None,
               max_seconds: float | None = None) -> list[list[float]]:
    """Move the clip's first start and last end by up to +/-amount seconds, staying in the
    gap between words (0.05 s clear of the word inside the clip, 0.02 s after the word
    before it) and inside the video window. Never pushes the length past min_seconds or
    max_seconds (unless it already was). Middle joins of a multi-part clip are left alone."""
    amount = max(0.0, float(amount))
    spans = [[float(a), float(b)] for a, b in spans]
    if amount <= 0 or not spans:
        return spans
    r = _rng(seed, account)
    d_start, d_end = r.uniform(-amount, amount), r.uniform(-amount, amount)
    w_lo, w_hi = (float(window[0]), float(window[1])) if window else (0.0, float("inf"))
    a, b = spans[0][0], spans[-1][1]

    g_lo, g_hi = _word_gap(words, a)
    lo = max(a - amount, g_lo + 0.02, w_lo, 0.0)
    hi = min(a + amount, g_hi - 0.05, spans[0][1] - 0.5)
    new_a = min(max(a + d_start, min(lo, a)), max(hi, a))

    g_lo, g_hi = _word_gap(words, b)
    lo = max(b - amount, g_lo + 0.05, spans[-1][0] + 0.5)
    hi = min(b + amount, g_hi - 0.02, w_hi)
    new_b = min(max(b + d_end, min(lo, b)), max(hi, b))

    orig = sum(y - x for x, y in spans)
    total = orig + (a - new_a) + (new_b - b)
    over = total - max(float(max_seconds or 0) or total, orig)
    if over > 0:  # too long: give back the extension, end first, then start
        back = min(over, max(0.0, new_b - b))
        new_b -= back
        new_a += min(over - back, max(0.0, a - new_a))
    under = min(float(min_seconds or 0), orig) - total
    if under > 0:  # too short: give back the trim, end first, then start
        back = min(under, max(0.0, b - new_b))
        new_b += back
        new_a -= min(under - back, max(0.0, new_a - a))
    spans[0][0], spans[-1][1] = round(new_a, 3), round(new_b, 3)
    return spans


def account_moment(m: dict, words: list[dict], cfg: dict, seed: str, account: str,
                   window: list[float] | None = None) -> tuple[dict, str | None]:
    """The moment with its ends nudged for this account, and the colour filter to add.
    Unchanged (and no filter) when variation is off; ends kept for loop endings."""
    var = cfg.get("variation") or {}
    if not bool(var.get("enabled", True)):
        return m, None
    spans = m.get("segments") or [[m["start"], m["end"]]]
    # A loop ending's start and end are tuned to replay seamlessly: leave them exactly.
    trim = 0.0 if m.get("loop") else float(var.get("trim_jitter", 0.2))
    new = trim_spans(spans, words, seed, account, trim, window,
                     cfg.get("min_seconds"), cfg.get("max_seconds"))
    out = {**m, "start": new[0][0], "end": new[-1][1]}
    if m.get("segments"):
        out["segments"] = new
    return out, look_filter(seed, account, float(var.get("color_jitter", 0.02)))
