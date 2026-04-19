"""
tune_loader.py — Parse TheSession.org ABC tunebook files.

Handles:
  - Multiple tunes per file (X: blocks)
  - Multiple settings per tune (separated by K: lines)
  - Standard ABC note notation with key signatures
  - Modal keys (Ador, Amix, Ddor, etc.)
  - Chord suggestions for each key based on available bass buttons
"""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import List, Dict, Optional
import re


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------

@dataclass
class Note:
    midi: int          # MIDI note number; 0 = rest
    duration: float    # duration in eighth notes
    is_rest: bool = False

    def __repr__(self):
        if self.is_rest:
            return f"Rest({self.duration})"
        return f"Note(midi={self.midi}, dur={self.duration:.2f})"


@dataclass
class TuneSetting:
    contributor: str
    key: str           # as written in ABC, e.g. 'Dmaj', 'Ador', 'Emaj'
    meter: str         # e.g. '6/8', '4/4'
    unit: float        # default note length in eighth notes (1.0 for L:1/8)
    notes: List[Note] = field(default_factory=list)
    abc_raw: str = ''


@dataclass
class Tune:
    x_ref: int
    title: str
    source_url: str
    rhythm: str        # 'jig', 'reel', 'hornpipe', 'slip jig', etc.
    meter: str
    settings: List[TuneSetting] = field(default_factory=list)

    @property
    def default_key(self) -> str:
        return self.settings[0].key if self.settings else 'Cmaj'

    @property
    def display_rhythm(self) -> str:
        return self.rhythm.title() if self.rhythm else 'Unknown'


# ---------------------------------------------------------------------------
# Key signature tables
# ---------------------------------------------------------------------------

_KEY_ACCIDENTALS: Dict[str, Dict[str, int]] = {
    'Cbmaj': {n: -1 for n in 'BEADGCF'},
    'Gbmaj': {n: -1 for n in 'BEADGC'},
    'Dbmaj': {n: -1 for n in 'BEADG'},
    'Abmaj': {n: -1 for n in 'BEAD'},
    'Ebmaj': {n: -1 for n in 'BEA'},
    'Bbmaj': {n: -1 for n in 'BE'},
    'Fmaj':  {'B': -1},
    'Cmaj':  {},
    'Gmaj':  {'F': 1},
    'Dmaj':  {'F': 1, 'C': 1},
    'Amaj':  {'F': 1, 'C': 1, 'G': 1},
    'Emaj':  {'F': 1, 'C': 1, 'G': 1, 'D': 1},
    'Bmaj':  {'F': 1, 'C': 1, 'G': 1, 'D': 1, 'A': 1},
    'F#maj': {'F': 1, 'C': 1, 'G': 1, 'D': 1, 'A': 1, 'E': 1},
    'C#maj': {'F': 1, 'C': 1, 'G': 1, 'D': 1, 'A': 1, 'E': 1, 'B': 1},
}

_SEMITONE_TO_KEY = {
    0: 'Cmaj', 7: 'Gmaj', 2: 'Dmaj', 9: 'Amaj', 4: 'Emaj', 11: 'Bmaj',
    6: 'F#maj', 5: 'Fmaj', 10: 'Bbmaj', 3: 'Ebmaj', 8: 'Abmaj', 1: 'Dbmaj',
}

_NOTE_SEMITONES = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}

_MODE_OFFSETS = {
    'maj': 0, 'ion': 0,
    'dor': -2, 'phr': -4, 'lyd': 5, 'mix': -7,
    'aeo': -9, 'min': -9, 'loc': -11,
}


def parse_key_accidentals(key_str: str) -> Dict[str, int]:
    """Return the key-signature accidental dict for an ABC key string."""
    key_str = key_str.strip()
    m = re.match(r'^([A-G][#b]?)\s*([a-z]{3})?', key_str)
    if not m:
        return {}

    root_str = m.group(1)
    mode_str = (m.group(2) or 'maj').lower()[:3]
    mode_offset = _MODE_OFFSETS.get(mode_str, 0)

    root_semi = _NOTE_SEMITONES.get(root_str[0].upper(), 0)
    if len(root_str) > 1:
        root_semi += 1 if root_str[1] == '#' else -1

    major_semi = (root_semi + mode_offset) % 12
    major_key  = _SEMITONE_TO_KEY.get(major_semi, 'Cmaj')
    return dict(_KEY_ACCIDENTALS.get(major_key, {}))


# ---------------------------------------------------------------------------
# Chord suggestions (based on available bass buttons: C D E F G A major)
# ---------------------------------------------------------------------------

_CHORD_MAP: Dict[str, List[str]] = {
    # Major keys
    'Cmaj': ['C', 'F', 'G'],
    'Dmaj': ['D', 'G', 'A'],
    'Emaj': ['E', 'A', 'D'],   # no B; D as passing chord
    'Fmaj': ['F', 'C'],
    'Gmaj': ['G', 'C', 'D'],
    'Amaj': ['A', 'D', 'E'],
    # Dorian (i VII IV)
    'Ador': ['A', 'G', 'D'],
    'Ddor': ['D', 'C', 'G'],
    'Edor': ['E', 'D', 'A'],
    'Gdor': ['G', 'F', 'C'],
    # Mixolydian (I VII IV)
    'Amix': ['A', 'G', 'D'],
    'Dmix': ['D', 'C', 'G'],
    'Emix': ['E', 'D', 'A'],
    'Gmix': ['G', 'F', 'C'],
}

def get_key_chords(key_str: str) -> List[str]:
    """Return suggested chord names for the given ABC key string."""
    key_str = key_str.strip()

    # Normalise: root letter + first 3 chars of mode
    m = re.match(r'^([A-G][#b]?)\s*([a-z]{3})?', key_str)
    if not m:
        return ['D', 'G', 'A']

    root = m.group(1)[0].upper()
    mode = (m.group(2) or 'maj').lower()[:3]
    lookup = root + mode

    return _CHORD_MAP.get(lookup, _CHORD_MAP.get(root + 'maj', ['D', 'G', 'A']))


# ---------------------------------------------------------------------------
# Beat patterns (indexed by meter string, values in eighth-note slots)
# 'B' = bass press,  'C' = chord press,  '.' = continuation
# ---------------------------------------------------------------------------

BEAT_PATTERNS: Dict[str, List[str]] = {
    '6/8':  ['B', '.', '.', 'C', '.', '.'],
    '9/8':  ['B', '.', '.', 'C', '.', '.', 'C', '.', '.'],
    '12/8': ['B', '.', '.', 'C', '.', '.', 'B', '.', '.', 'C', '.', '.'],
    '4/4':  ['B', '.', 'C', '.', 'B', '.', 'C', '.'],
    '2/4':  ['B', '.', 'C', '.'],
    '3/4':  ['B', '.', '.', 'C', '.', '.'],
    '2/2':  ['B', '.', 'C', '.'],
}

def get_beat_pattern(meter: str) -> List[str]:
    return BEAT_PATTERNS.get(meter, BEAT_PATTERNS['4/4'])


# ---------------------------------------------------------------------------
# ABC note parser
# ---------------------------------------------------------------------------

# MIDI base values for capital letters (C4=60 … B4=71)
_CAP_BASE  = {'C': 60, 'D': 62, 'E': 64, 'F': 65, 'G': 67, 'A': 69, 'B': 71}
# Lowercase letters are one octave higher (C5=72 … B5=83)
_LOW_BASE  = {k.lower(): v + 12 for k, v in _CAP_BASE.items()}


def _parse_unit(l_str: str) -> float:
    """Convert L: field (e.g. '1/8') to number of eighth notes."""
    l_str = l_str.strip()
    if '/' in l_str:
        n, d = l_str.split('/', 1)
        return (int(n.strip()) / int(d.strip())) * 8
    return float(l_str) * 8


def _parse_meter(m_str: str) -> str:
    m_str = m_str.strip()
    if m_str == 'C':  return '4/4'
    if m_str == 'C|': return '2/2'
    return m_str


def _parse_dur_str(dur_str: str, unit: float) -> float:
    if not dur_str:
        return unit
    if dur_str in ('/', '//'):
        return unit / (2 if dur_str == '/' else 4)
    if '/' in dur_str:
        parts = dur_str.split('/', 1)
        n = int(parts[0]) if parts[0] else 1
        d = int(parts[1]) if parts[1] else 2
        return unit * n / d
    return unit * int(dur_str)


def parse_notes(abc_body: str, key_sigs: Dict[str, int], unit: float) -> List[Note]:
    """Parse an ABC note body string into a list of Note objects."""
    # Pre-processing: strip elements we don't need
    body = re.sub(r'"[^"]*"',  '', abc_body)   # chord symbols
    body = re.sub(r'![^!]*!',  '', body)        # inline decorations
    body = re.sub(r'\{[^}]*\}','', body)        # grace notes
    body = re.sub(r'~',        '', body)        # roll decoration

    notes: List[Note] = []
    bar_accs: Dict[tuple, int] = {}   # (UPPER_LETTER, octave_adj) -> semitone shift
    broken_next = 1.0                 # duration multiplier for the next note
    triplet_factor = 1.0
    triplet_remaining = 0

    i, n = 0, len(body)

    while i < n:
        c = body[i]

        # Whitespace
        if c in ' \t\n\r':
            i += 1
            continue

        # Bar line — reset bar accidentals
        if c == '|':
            bar_accs.clear()
            i += 1
            while i < n and body[i] in ':|':
                i += 1
            continue

        # Repeat-end markers, double bars
        if c in ':' and i + 1 < n and body[i+1] == '|':
            bar_accs.clear()
            i += 2
            continue

        # Structural / skippable single chars
        if c in '[]{}()\\':
            # Tuplet opener
            if c == '(':
                tm = re.match(r'\((\d)', body[i:])
                if tm:
                    t = int(tm.group(1))
                    factors = {2: (3, 2), 3: (2, 3), 4: (3, 4), 6: (2, 6)}
                    num, den = factors.get(t, (1, t))
                    triplet_factor = num / den
                    triplet_remaining = t
                    i += len(tm.group(0))
                    continue
            i += 1
            continue

        # Rest
        if c in 'zxZ':
            i += 1
            ds = ''
            while i < n and body[i] in '0123456789/':
                ds += body[i]; i += 1
            dur = _parse_dur_str(ds, unit) * broken_next
            broken_next = 1.0
            if triplet_remaining > 0:
                dur *= triplet_factor
                triplet_remaining -= 1
                if triplet_remaining == 0:
                    triplet_factor = 1.0
            notes.append(Note(midi=0, duration=dur, is_rest=True))
            continue

        # Accidentals
        acc, natural = 0, False
        while i < n and body[i] in '^_=':
            ch = body[i]
            if ch == '^': acc += 1
            elif ch == '_': acc -= 1
            elif ch == '=': natural = True
            i += 1

        # Note letter
        if i < n and body[i].upper() in 'ABCDEFG':
            letter = body[i]
            upper  = letter.upper()
            base   = _LOW_BASE.get(letter) or _CAP_BASE.get(upper, 60)
            i += 1

            # Octave modifiers
            oct_adj = 0
            while i < n and body[i] in "'," :
                oct_adj += 12 if body[i] == "'" else -12
                i += 1

            # Duration digits
            ds = ''
            while i < n and body[i] in '0123456789/':
                ds += body[i]; i += 1

            # Tie (consume but ignore for note-boundary purposes)
            if i < n and body[i] == '-':
                i += 1

            # Resolve accidental
            key = (upper, oct_adj)
            if natural:
                adj = 0
                bar_accs[key] = 0
            elif acc != 0:
                adj = acc
                bar_accs[key] = acc
            elif key in bar_accs:
                adj = bar_accs[key]
            else:
                adj = key_sigs.get(upper, 0)

            midi = base + oct_adj + adj
            dur  = _parse_dur_str(ds, unit) * broken_next
            broken_next = 1.0

            if triplet_remaining > 0:
                dur *= triplet_factor
                triplet_remaining -= 1
                if triplet_remaining == 0:
                    triplet_factor = 1.0

            notes.append(Note(midi=midi, duration=dur))

            # Broken rhythm modifier affects THIS note and the NEXT
            if i < n and body[i] in '><':
                br = body[i]; i += 1
                if br == '>':
                    notes[-1] = Note(notes[-1].midi, notes[-1].duration * 1.5)
                    broken_next = 0.5
                else:
                    notes[-1] = Note(notes[-1].midi, notes[-1].duration * 0.5)
                    broken_next = 1.5
            continue

        # Skip everything else
        i += 1

    return notes


# ---------------------------------------------------------------------------
# Repeat expansion
# ---------------------------------------------------------------------------

def _expand_repeats(body: str) -> str:
    """
    Expand ABC repeat markers into explicit note sequences before parsing.

    Handles:
      |: ... :|          each section played twice
      :|:  or  ::        end-of-one-section + start-of-next (both expanded)
      |: ... |1 ... :|2 ... :|   first / second volta endings
      |: ... [1 ... :| [2 ... :| alternate volta bracket style
    """
    # Normalise end-repeat + start-repeat compound markers
    body = re.sub(r':\|+:', ' :| |: ', body)
    body = re.sub(r'::',    ' :| |: ', body)
    # Normalise final/double bar markers to plain bar line
    body = body.replace('|]', ' |').replace('[|', '| ')

    for _ in range(20):   # safety cap on iterations

        # First/second volta — |1 style:  |: MAIN |1 END1 :|2 END2 :|
        m = re.search(r'\|:(.*?)\|1(.*?):\|2(.*?):\|', body, re.DOTALL)
        if m:
            main, e1, e2 = m.group(1), m.group(2), m.group(3)
            body = body[:m.start()] + main + e1 + ' | ' + main + e2 + body[m.end():]
            continue

        # First/second volta — [1 style:  |: MAIN [1 END1 :| [2 END2 :|
        m = re.search(r'\|:(.*?)\[1(.*?):\|\s*\[2(.*?):\|', body, re.DOTALL)
        if m:
            main, e1, e2 = m.group(1), m.group(2), m.group(3)
            body = body[:m.start()] + main + e1 + ' | ' + main + e2 + body[m.end():]
            continue

        # Simple repeat: |: ... :|  →  section | section
        m = re.search(r'\|:(.*?):\|', body, re.DOTALL)
        if m:
            section = m.group(1)
            body = body[:m.start()] + section + ' | ' + section + body[m.end():]
            continue

        break   # nothing left to expand

    return body


# ---------------------------------------------------------------------------
# Tunebook loader
# ---------------------------------------------------------------------------

def _split_into_tune_blocks(text: str) -> List[str]:
    """Split file text into individual tune blocks, one per X: entry."""
    blocks = re.split(r'(?=^X:\s*\d)', text, flags=re.MULTILINE)
    return [b.strip() for b in blocks if re.match(r'^X:', b.strip())]


def _first_header(block: str, field: str) -> str:
    m = re.search(rf'^{re.escape(field)}:\s*(.+)$', block, re.MULTILINE)
    return m.group(1).strip() if m else ''


def _split_settings(body_lines: List[str], init_key: str,
                    init_meter: str, init_unit_str: str) -> List[dict]:
    """
    Walk body lines and split on K: boundaries into individual settings.
    Returns list of dicts: contributor, key, meter, unit_str, body_lines.
    """
    settings: List[dict] = []
    cur = dict(contributor='', key=init_key,
               meter=init_meter, unit_str=init_unit_str, lines=[])

    for raw in body_lines:
        line = raw.rstrip()
        if not line:
            continue

        km = re.match(r'^K:\s*(.+)$', line)
        if km:
            # A new K: starts a new setting — save the current one first
            if cur['lines']:
                settings.append(cur)
                cur = dict(contributor='', key=km.group(1).strip(),
                           meter=cur['meter'], unit_str=cur['unit_str'], lines=[])
            else:
                cur['key'] = km.group(1).strip()
            continue

        mm = re.match(r'^M:\s*(.+)$', line)
        if mm:
            cur['meter'] = _parse_meter(mm.group(1))
            continue

        lm = re.match(r'^L:\s*(.+)$', line)
        if lm:
            cur['unit_str'] = lm.group(1).strip()
            continue

        # Contributor comment appears before note lines
        cm = re.match(r'^%\s*(.+)$', line)
        if cm and not cur['lines']:
            cur['contributor'] = cm.group(1).strip()
            continue

        # Skip any remaining header-style lines
        if re.match(r'^[A-Za-z]:', line):
            continue

        # Skip pure comment lines mixed into the body
        if line.startswith('%'):
            continue

        cur['lines'].append(line)

    if cur['lines']:
        settings.append(cur)

    return settings


def load_tunebook(filepath: str) -> List[Tune]:
    """Load and parse a TheSession ABC tunebook. Returns list of Tune objects."""
    with open(filepath, encoding='utf-8') as f:
        text = f.read()

    tunes: List[Tune] = []

    for block in _split_into_tune_blocks(text):
        lines = block.splitlines()

        # Parse global headers and find where the body starts
        x_ref = title = source = rhythm = meter = unit_str = init_key = ''
        body_start = len(lines)

        for idx, line in enumerate(lines):
            hm = re.match(r'^([A-Z]):\s*(.*)$', line)
            if not hm:
                continue
            fld, val = hm.group(1), hm.group(2).strip()
            if   fld == 'X' and not x_ref:  x_ref  = val
            elif fld == 'T' and not title:   title  = val
            elif fld == 'S':                 source = val
            elif fld == 'R':                 rhythm = val.lower().strip()
            elif fld == 'M':                 meter  = _parse_meter(val)
            elif fld == 'L':                 unit_str = val
            elif fld == 'K':
                init_key   = val
                body_start = idx + 1
                break          # first K: ends the header section

        if not x_ref or not title or not init_key:
            continue

        try:
            x_ref_int = int(x_ref)
        except ValueError:
            continue

        meter    = meter    or '4/4'
        unit_str = unit_str or '1/8'

        body_lines  = lines[body_start:]
        raw_settings = _split_settings(body_lines, init_key, meter, unit_str)

        tune = Tune(
            x_ref=x_ref_int, title=title, source_url=source,
            rhythm=rhythm, meter=meter,
        )

        for rs in raw_settings:
            key_sigs = parse_key_accidentals(rs['key'])
            unit     = _parse_unit(rs['unit_str'])
            body_txt = _expand_repeats('\n'.join(rs['lines']))
            parsed   = parse_notes(body_txt, key_sigs, unit)

            tune.settings.append(TuneSetting(
                contributor=rs['contributor'],
                key=rs['key'],
                meter=rs['meter'],
                unit=unit,
                notes=parsed,
                abc_raw=body_txt,
            ))

        if tune.settings:
            tunes.append(tune)

    return tunes
