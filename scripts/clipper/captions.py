"""Build an .ass subtitle file per clip from word timestamps."""
from __future__ import annotations

import re
from pathlib import Path

W, H = 1080, 1920

# Bold inherits the shipped defaults, including the existing lite profile.
CAPTION_PRESETS = {
    "bold": {},
    "minimal": {"font": "Arial", "font_size": 56, "bold": False, "uppercase": False,
                "color": "#FFFFFF", "highlight_color": "#FFFFFF", "outline_color": "#000000",
                "outline": 2, "shadow": 0, "words_per_line": 5, "karaoke": False},
    "boxed": {"font": "Arial", "font_size": 64, "bold": True, "uppercase": False,
              "color": "#FFFFFF", "highlight_color": "#FFE600", "outline_color": "#000000",
              "outline": 10, "shadow": 0, "words_per_line": 4, "box": True},
}


def _ass_color(hex_rgb: str, alpha: int = 0) -> str:
    h = (hex_rgb or "#FFFFFF").lstrip("#")
    if len(h) != 6:
        h = "FFFFFF"
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def _ts(t: float) -> str:
    t = max(0.0, t)
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _clean(word: str, upper: bool) -> str:
    w = word.replace("\\", "").replace("{", "(").replace("}", ")").strip()
    w = re.sub(r"\s+", " ", w)
    return w.upper() if upper else w


def _is_number(tok: str) -> bool:
    """A token that reads as a number: 100, 1,000, 3.5, $50, 20%."""
    t = tok.strip().lstrip("$€£").rstrip("%,.")
    t = t.replace(",", "")
    if not t or not any(ch.isdigit() for ch in t):
        return False
    try:
        float(t)
    except ValueError:
        return False
    return True


def _keyword_color_and_words(style: dict) -> tuple[str | None, set[str]]:
    """(ASS color, lowercase keywords) for keyword highlighting.

    Returns (None, set()) when `keyword_color` is unset or empty, so the
    default look is unchanged unless the user opts in.
    """
    raw = (style or {}).get("keyword_color") or ""
    if not str(raw).strip():
        return None, set()
    words = {str(w).strip().lower() for w in (style.get("keywords") or []) if str(w).strip()}
    return _ass_color(str(raw)), words


def _is_keyword(tok: str, keywords: set[str]) -> bool:
    """A number, or a whole-word, case-insensitive match against `keywords`
    (punctuation around the word is ignored: "money," matches "money")."""
    stripped = re.sub(r"^[^\w]+|[^\w]+$", "", tok.lower())
    return bool(stripped) and (stripped in keywords or _is_number(tok))


def _color_keywords(toks: list[str], kw_c: str | None, base_c: str, keywords: set[str]) -> str:
    """Join tokens, wrapping numbers and keyword words in the keyword color."""
    if kw_c is None:
        return " ".join(toks)
    parts = []
    for tok in toks:
        if _is_keyword(tok, keywords):
            parts.append(r"{\c" + kw_c + "}" + tok + r"{\c" + base_c + "}")
        else:
            parts.append(tok)
    return " ".join(parts)


def group_lines(words: list[dict], per_line: int, pause: float) -> list[list[dict]]:
    lines, cur = [], []
    for w in words:
        if cur and (len(cur) >= per_line or w["start"] - cur[-1]["end"] > pause
                    or re.search(r"[.!?]$", cur[-1]["word"])):
            lines.append(cur)
            cur = []
        cur.append(w)
    if cur:
        lines.append(cur)
    return lines


def wrap_headline(text: str, max_chars: int) -> list[str]:
    """Split a headline into at most 2 lines of about max_chars each, as even as possible.
    A headline too long for 2 lines loses words from the end (and gets "…"). A single word
    is never broken."""
    words = (text or "").split()
    limit = max(6, int(max_chars))
    cut = False
    while words:
        if len(" ".join(words)) <= limit:
            lines = [" ".join(words)]
            break
        pairs = [[" ".join(words[:i]), " ".join(words[i:])] for i in range(1, len(words))]
        best = min(pairs, key=lambda ls: max(len(x) for x in ls), default=None)
        room = limit - (1 if cut else 0)  # leave space for the "…"
        if best and max(len(x) for x in best) <= room:
            lines = best
            break
        if len(words) <= 2:
            lines = best or [words[0]]
            break
        words = words[:-1]
        cut = True
    else:
        return []
    if cut:
        lines[-1] = lines[-1].rstrip(",;:-–—") + "…"
    return lines


def headline_ass(text: str, seconds: float, dur: float, hst: dict, font_size: float | None = None,
                 position_y: float | None = None) -> tuple[str, str]:
    """(style line, dialogue line) for a headline shown at the top from 0 to `seconds`:
    text on a solid box (BorderStyle 3), at most 2 lines, fading out at the end."""
    upper = bool(hst.get("uppercase", False))
    lines = [_clean(x, upper) for x in wrap_headline(text, int(hst.get("max_chars_per_line", 22)))]
    size = int(round(font_size or hst.get("font_size", 66)))
    pos_y = float(position_y if position_y is not None else hst.get("position_y", 0.12))
    margin_v = int(round(max(0.0, min(0.9, pos_y)) * H))
    txt_c = _ass_color(hst.get("text_color", "#FFFFFF"))
    box_c = _ass_color(hst.get("box_color", "#E11D48"))
    bold = -1 if hst.get("bold", True) else 0
    style = (f"Style: Headline,{hst.get('font', 'Arial')},{size},{txt_c},{txt_c},{box_c},{box_c},{bold},0,0,0,"
             f"100,100,0,0,3,{int(hst.get('box_padding', 18))},0,8,80,80,{margin_v},1\n")
    end = min(float(seconds), dur)
    if not lines or end <= 0.05:
        return style, ""
    fade = int(round(max(0.0, min(float(hst.get("fade_out", 0.3)), end)) * 1000))
    event = f"Dialogue: 1,{_ts(0)},{_ts(end)},Headline,,0,0,0,,{{\\fad(0,{fade})}}" + r"\N".join(lines) + "\n"
    return style, event


def build_ass(words: list[dict], clip_start: float, clip_end: float, style: dict,
              font_size: float | None = None, position_y: float | None = None,
              headline: tuple[str, str] | None = None) -> str:
    """words: absolute-time words; output events are relative to clip_start.
    headline: (style line, dialogue line) from headline_ass, added as a second style."""
    st = style or {}
    size = int(round(font_size or st.get("font_size", 82)))
    pos_y = float(position_y if position_y is not None else st.get("position_y", 0.70))
    margin_v = int(round(max(0.03, min(0.95, 1.0 - pos_y)) * H))
    upper = bool(st.get("uppercase", True))
    base_c = _ass_color(st.get("color", "#FFFFFF"))
    hi_c = _ass_color(st.get("highlight_color", "#FFE600"))
    kw_c, keywords = _keyword_color_and_words(st)
    boxed = bool(st.get("box", False))
    border_style = 3 if boxed else 1
    outline_color = st.get("outline_color", "#000000")
    out_c = _ass_color(outline_color, 0x80 if boxed else 0)
    back_c = _ass_color(outline_color if boxed else "#000000", 0x80)
    bold = -1 if st.get("bold", True) else 0
    font = st.get("font", "Arial")
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{font},{size},{base_c},{hi_c},{out_c},{back_c},{bold},0,0,0,100,100,0,0,{border_style},{st.get('outline', 7)},{st.get('shadow', 2)},2,60,60,{margin_v},1
{headline[0] if headline else ""}
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    inside = [w for w in words if w["end"] > clip_start and w["start"] < clip_end]
    lines = group_lines(inside, int(st.get("words_per_line", 3)), float(st.get("pause_break", 0.6)))
    dur = clip_end - clip_start
    events = []
    for li, ln in enumerate(lines):
        a = max(0.0, ln[0]["start"] - clip_start)
        nxt = lines[li + 1][0]["start"] - clip_start if li + 1 < len(lines) else dur
        b = min(dur, ln[-1]["end"] - clip_start)
        if nxt - b < 0.35:  # close small gaps so captions don't flicker
            b = min(nxt, dur)
        else:
            b = min(b + 0.15, nxt, dur)
        if b <= a:
            continue
        toks = [_clean(w["word"], upper) for w in ln]
        if not st.get("karaoke", True):
            events.append((a, b, _color_keywords(toks, kw_c, base_c, keywords)))
            continue
        for wi, w in enumerate(ln):
            wa = a if wi == 0 else max(a, w["start"] - clip_start)
            wb = b if wi == len(ln) - 1 else max(wa, ln[wi + 1]["start"] - clip_start)
            if wb - wa < 0.01:
                continue
            parts = []
            for tj, tok in enumerate(toks):
                if tj == wi:
                    # The word being spoken keeps the karaoke highlight; it is
                    # keyword-colored in every other event, like any other word.
                    parts.append(r"{\c" + hi_c + r"\fscx108\fscy108}" + tok + r"{\c" + base_c + r"\fscx100\fscy100}")
                elif kw_c is not None and _is_keyword(tok, keywords):
                    parts.append(r"{\c" + kw_c + "}" + tok + r"{\c" + base_c + "}")
                else:
                    parts.append(tok)
            events.append((wa, wb, " ".join(parts)))
    body = "".join(f"Dialogue: 0,{_ts(a)},{_ts(b)},Cap,,0,0,0,,{txt}\n" for a, b, txt in events)
    return header + body + (headline[1] if headline else "")


def write_ass(path: Path, *args, **kwargs) -> Path:
    Path(path).write_text(build_ass(*args, **kwargs), encoding="utf-8")
    return Path(path)
