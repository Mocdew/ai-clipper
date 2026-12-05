"""Brand-name glossary: spell names right in the captions.

Two settings (config.default.yaml, clipper.yaml or a campaign file):
  glossary: names to spell exactly       ["Clipsmith", "MrBeast", "Acme Pod"]
  replace:  known mistakes -> right text  {"mister beast": "MrBeast"}

They are used twice:
  * Transcription: the names go to Whisper as a hint (see whisper_prompt), so it hears
    them right more often. The hint is saved in transcript.json and checked by
    transcribe.cache_mismatch.
  * Read time: whenever the transcript is read (transcript, select, render), words that
    are close to a glossary name are fixed, then `replace` runs. transcript.json itself
    is never changed, so a new glossary needs no new transcription. Fixed words keep the
    original text in "orig". The render cache sees the fixes through the .ass captions
    and the filler cuts.
"""
from __future__ import annotations

import copy
import re

from .util import log

# Whisper's prompt holds at most 223 tokens; names split into many tokens, so budget
# about 3 characters per token and stay under ~200 tokens.
PROMPT_MAX_CHARS = 600
FUZZY_MIN_LEN = 6      # only names this long (letters/digits) are fuzzy-matched
MAX_GAP = 1.0          # never join words across a pause longer than this (seconds)
MAX_SPAN = 4           # never join more words than this into one name

# Spoken forms of abbreviations, so "mister beast" matches "MrBeast" exactly.
SPOKEN = {"mister": "mr", "missus": "mrs", "missis": "mrs", "doctor": "dr"}
ABBREVS = {"mr", "mrs", "ms", "dr", "st", "jr", "sr"}

# Everyday English words that a fuzzy match must never change ("strip" is not "Stripe",
# "motion" is not "Notion"). Exact matches still apply: a glossary name always fixes its
# own spelling and casing.
COMMON_WORDS = set("""
about above across actor actually after again against agent ahead allow almost alone along
already also always amazing among amount angry animal another answer anyone anything anyway
apple area around arrive artist asked asking aside attack average avoid away awesome
baby back badly balance ball band bank base basic basically battle beach beast beat beautiful
became because become been before began begin behind being believe below best better between
beyond bigger bill bird birth black blame blind block blood blow blue board boat body bold book
boost born boss both bottle bottom bought bound brain brand bread break bring broke brother
brought brown budget build built bunch burn business busy butter button buyer cable called
calling calls came camera camp cannot card care career careful carry case cash catch caught
cause center certain chain chair chance change channel charge chase cheap check chicken child
choice choose chose church city claim class clean clear client climb clip clips clock close
closer cloud club coach coast code coffee cold collect college color come comes coming comment
common company compare complete content control cook cool copy corner cost could count country
couple course court cover crazy cream create credit crowd culture cup current custom customer
daily damage dance danger dark data date daughter dead deal dealer dear death debt decide deep
defense degree deliver demand design detail device died diet different dinner direct dirty
doctor does doing dollar done door double down dream dress drink drive driver drop during each
early earn earth easily east easy edge effect effort eight either else email empty ending enemy
energy engine enjoy enough enter entire episode equal error even evening event ever every
exactly example except excited expect expert explain extra face fact factor fail fair fall
false family famous fast father fault favorite fear feel feeling feet fell felt female field
fight figure file fill film final finally find fine finger finish fire first fish five flat
floor flow follow food foot force forget form former forward found four free fresh friend
from front full fund funny future gain game garden gave general getting gift girl give given
glass global goal goes going gold gone good great green ground group grow growth guess guest
guys hair half hand handle hang happen happy hard hate have head health hear heard heart heat
heavy held hello help here hero high hill himself hire history hold hole home honest hope
horse host hotel hour house however huge human hundred hungry idea image impact important
inside instead into issue item itself join joke judge jump just keep kept kick kill kind king
kitchen knew know known label land language large last late later laugh launch lawyer layer
lead leader learn least leave left legal less lesson letter level life lift light like limit
line link list listen little live living local long look lose loss lost lots loud love lower
lucky lunch machine made main major make making male manage many market master match matter
maybe mean meant measure media meet meeting member memory mention message metal method middle
might mile milk million mind minute miss mission mister mistake model modern moment money month
more morning most mother motion move movie much music must myself name nation native nature
near nearly need never news next nice night nine nobody none normal north note nothing notice
number object offer office often okay once only open order other others outside over owner
page paid pain paint pair paper parent park part party pass past path pattern pause people
perfect period person phone photo pick picture piece place plan plant play player please plus
pocket point police policy pool poor popular post pound power press pretty price print private
probably problem process produce product profit program project promise proud prove public
pull push quick quickly quiet quite race radio raise ran range rate rather reach read ready
real reality really reason record remember report rest result return rich ride right ring rise
risk river road rock role room round rule safe said sale same save saying scene school score
screen search season seat second secret seen sell send sense series serious serve service
seven several shake shape share sharp shift shirt shoot shop short shot should shoulder show
side sign signal silver simple since single sister site size skill skin sleep slow small smart
smile snow social soft sold some someone something sometimes song soon sorry sort sound source
south space speak special speed spend spent sport spot spring staff stage stand standard star
start state station stay step stick still stock stone stop store story straight strange stream
street stride strike string strip strong student study stuff style subject success such sudden
summer super sure surface switch system table take taken talk talking target task taste team
tell tend test than thank that their them then there these they thing things think third this
those though thought three through throw ticket time tired title today together told tone took
total touch tough toward town track trade train travel treat tree trip trouble truck true
trust truth turn twice type under unit until upon used useful user using usual value very
video view voice wait walk wall want watch water wave ways weak wear weather week weight well
went were west what when where which while white whole wife wild will wind window winner
winter wish with within without witch woman women wonder word work worker world worry worth
would write writer wrong yeah year yellow young your yourself
""".split())

_SPLIT_RE = re.compile(r"^(\W*)(.*?)((?:['’]s)?\W*)$", re.UNICODE | re.DOTALL)


def glossary_cfg(cfg: dict) -> tuple[list[str], dict[str, str]]:
    """(terms, replace) from the settings, cleaned up. Accepts a comma-separated string too."""
    terms = cfg.get("glossary") or []
    if isinstance(terms, str):
        terms = terms.split(",")
    seen, out = set(), []
    for t in terms:
        t = " ".join(str(t or "").split())
        if t and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    rep = cfg.get("replace") or {}
    if not isinstance(rep, dict):
        rep = {}
    rep = {" ".join(str(k).split()): " ".join(str(v).split()) for k, v in rep.items()
           if str(k or "").strip() and v is not None and str(v).strip()}
    return out, rep


def _key(text: str) -> str:
    """Lowercase letters/digits only, spoken abbreviations shortened: 'Mister Beast,' -> 'mrbeast'."""
    toks = [re.sub(r"[\W_]", "", t).lower() for t in text.split()]
    return "".join(SPOKEN.get(t, t) for t in toks)


def _split(word: str) -> tuple[str, str, str]:
    """Leading punctuation, core, trailing 's + punctuation: '"beast's,' -> ('"', 'beast', "'s,")."""
    m = _SPLIT_RE.match(word)
    return (m.group(1), m.group(2), m.group(3)) if m else ("", word, "")


def edit_distance(a: str, b: str, cap: int = 2) -> int:
    """Levenshtein distance, or cap + 1 as soon as it is known to be larger than cap.

    Only cells within `cap` of the diagonal are computed (the rest can't be <= cap)."""
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    big = cap + 1
    prev = [j if j <= cap else big for j in range(len(b) + 1)]
    for i in range(1, len(a) + 1):
        lo, hi = max(1, i - cap), min(len(b), i + cap)
        cur = [big] * (len(b) + 1)
        cur[0] = i if i <= cap else big
        ca = a[i - 1]
        for j in range(lo, hi + 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != b[j - 1]), big)
        if min(cur[lo - 1:hi + 1]) > cap:
            return big
        prev = cur
    return min(prev[-1], big)


def _within_one(a: str, b: str) -> bool:
    """True when a and b differ by at most one insert, delete or change (fast path)."""
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la > lb:
        a, b, la, lb = b, a, lb, la
    i = 0
    while i < la and a[i] == b[i]:
        i += 1
    if la == lb:
        return a[i + 1:] == b[i + 1:]
    return a[i:] == b[i + 1:]


def _fuzzy_ok(span_key: str, term_key: str, n_words: int, dist: int) -> bool:
    """Whether a near miss (distance 1-2) is safe to fix."""
    if len(term_key) < FUZZY_MIN_LEN or len(span_key) < 4:
        return False
    if n_words == 1:
        if span_key in COMMON_WORDS:
            return False
        # Two edits only when the first letter agrees ("Klipsmith" yes, "Glipsmyth" no).
        return dist == 1 or span_key[0] == term_key[0]
    # Joined words: one edit at most ("acne pod" -> "Acme Pod", but not "clip with").
    return dist == 1


class _Matcher:
    def __init__(self, targets: list[tuple[str, str]], fuzzy: bool):
        # targets: (key, replacement). Longest key first so "Acme Pod" beats "Acme".
        self.exact: dict[str, str] = {}
        for k, v in sorted(targets, key=lambda kv: -len(kv[0])):
            if k:
                self.exact.setdefault(k, v)
        self.fuzzy: dict[int, list[tuple[str, str]]] = {}  # by key length
        for k, v in self.exact.items():
            if fuzzy and len(k) >= FUZZY_MIN_LEN:
                self.fuzzy.setdefault(len(k), []).append((k, v))
        self.max_words = MAX_SPAN
        self.max_len = max((len(k) for k in self.exact), default=0) + 2  # longer spans can't match
        self._memo: dict[tuple[str, int], tuple[int, str] | None] = {}

    def score(self, span_key: str, n_words: int) -> tuple[int, str] | None:
        """(distance, replacement) of the best target for this span, or None."""
        if span_key in self.exact:
            return 0, self.exact[span_key]
        memo_key = (span_key, n_words)
        if memo_key in self._memo:
            return self._memo[memo_key]
        best = None
        ln = len(span_key)
        near = [kv for d in (0, -1, 1, -2, 2) for kv in self.fuzzy.get(ln + d, ())] if ln >= 4 else []
        for k, v in near:
            if _within_one(span_key, k):
                d = 1
            elif n_words == 1 and span_key[:1] == k[:1]:  # two edits: one word, same first letter
                d = edit_distance(span_key, k)
            else:
                continue
            if 0 < d <= 2 and (best is None or d < best[0]) and _fuzzy_ok(span_key, k, n_words, d):
                best = (d, v)
        self._memo[memo_key] = best
        return best


def _fix_run(ws: list[dict], m: _Matcher) -> tuple[list[dict], int]:
    """Fix one run of words (no long pauses inside). Returns (words, number of fixes)."""
    parts = [_split(w["word"]) for w in ws]
    keys = [_key(p[1]) for p in parts]
    out, fixes, i = [], 0, 0
    while i < len(ws):
        best = None  # (distance, -n, n, replacement)
        for n in range(1, min(m.max_words, len(ws) - i) + 1):
            if n > 1 and not keys[i + n - 1]:  # a word that is only punctuation
                break
            # Punctuation inside a span ends it ("clip, smith"), except after "Mr." and the like.
            if n > 1 and ((parts[i + n - 2][2] and not (parts[i + n - 2][2] == "." and keys[i + n - 2] in ABBREVS))
                          or parts[i + n - 1][0]):
                break
            span_key = "".join(keys[i:i + n])
            if len(span_key) > m.max_len:
                break
            hit = m.score(span_key, n)
            if hit is None:
                continue
            # A joined span must need all its words: "a clipsmith" is "a" + "Clipsmith".
            if n > 1 and any((sub := m.score("".join(keys[a:b]), b - a)) and sub[1] == hit[1] and sub[0] <= hit[0]
                             for a, b in ((i + 1, i + n), (i, i + n - 1))):
                continue
            cand = (hit[0], -n, n, hit[1])
            if best is None or cand < best:
                best = cand
        if best is None:
            out.append(ws[i])
            i += 1
            continue
        n, text = best[2], best[3]
        new = parts[i][0] + text + parts[i + n - 1][2]
        if new == " ".join(w["word"] for w in ws[i:i + n]):  # already right ("Acme Pod")
            out.extend(ws[i:i + n])
            i += n
            continue
        w = dict(ws[i])  # keeps any extra fields (e.g. speaker) from the first word
        # "orig" is what Whisper wrote, even after two fixes (glossary, then replace).
        w.update(end=ws[i + n - 1]["end"], word=new, orig=" ".join(x.get("orig", x["word"]) for x in ws[i:i + n]))
        if any("p" in x for x in ws[i:i + n]):
            w["p"] = min(float(x.get("p", 1.0)) for x in ws[i:i + n])
        out.append(w)
        fixes += 1
        i += n
    return out, fixes


def _runs(ws: list[dict]) -> list[list[dict]]:
    runs, cur = [], []
    for w in ws:
        if cur and w["start"] - cur[-1]["end"] > MAX_GAP:
            runs.append(cur)
            cur = []
        cur.append(w)
    if cur:
        runs.append(cur)
    return runs


def fix_words(words: list[dict], terms: list[str], replace: dict[str, str] | None = None) -> tuple[list[dict], int]:
    """Glossary fixes, then `replace`. Returns (new word list, number of changes).

    Glossary names are matched case-insensitively, ignoring punctuation and spaces
    ("clip smith" -> "Clipsmith"), and fuzzily for names of 6+ letters (up to 2 edits
    for one word, 1 for joined words, never on everyday words). `replace` keys match the
    same way but only exactly.
    """
    return _fix_all(words, _matchers(terms, replace))


def _matchers(terms: list[str], replace: dict[str, str] | None) -> list[_Matcher]:
    out = []
    if terms:
        out.append(_Matcher([(_key(t), t) for t in terms], fuzzy=True))
    if replace:
        out.append(_Matcher([(_key(k), v) for k, v in replace.items()], fuzzy=False))
    return out


def _fix_all(words: list[dict], matchers: list[_Matcher]) -> tuple[list[dict], int]:
    total = 0
    for m in matchers:
        fixed = []
        for run in _runs(words):
            r, k = _fix_run(run, m)
            fixed += r
            total += k
        words = fixed
    return words, total


def apply_glossary(transcript: dict | None, cfg: dict, quiet: bool = False) -> dict | None:
    """A copy of the transcript with glossary/replace fixes (the same object if there are none)."""
    terms, rep = glossary_cfg(cfg)
    if not transcript or not (terms or rep):
        return transcript
    out = copy.copy(transcript)
    segs, total = [], 0
    matchers = _matchers(terms, rep)  # built once: they remember words already checked
    for seg in transcript.get("segments") or []:
        ws, k = _fix_all(seg.get("words") or [], matchers)
        if k:
            seg = {**seg, "words": ws, "text": " ".join(w["word"] for w in ws)}
            total += k
        segs.append(seg)
    out["segments"] = segs
    out["glossary_fixes"] = total
    if total and not quiet:
        log(f"Glossary: fixed {total} word(s) in the transcript.")
    return out


def whisper_prompt(cfg: dict) -> str | None:
    """The names as a Whisper hint ("Clipsmith, MrBeast, Acme Pod."), or None without a glossary."""
    terms, rep = glossary_cfg(cfg)
    names, seen = [], set()
    for t in terms + list(rep.values()):
        if t.lower() not in seen:
            seen.add(t.lower())
            names.append(t)
    if not names:
        return None
    kept, size = [], 0
    for t in names:
        if size + len(t) + 2 > PROMPT_MAX_CHARS:
            log(f"Glossary: only the first {len(kept)} of {len(names)} names fit in Whisper's hint; "
                "the rest are still fixed after transcription.")
            break
        kept.append(t)
        size += len(t) + 2
    return ", ".join(kept) + "." if kept else None
