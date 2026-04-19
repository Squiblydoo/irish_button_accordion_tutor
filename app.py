#!/usr/bin/env python3
"""
Irish Button Accordion Tutor — main application.
Run from the acc/ directory: python3 app.py
"""

import sys
import json
import queue
import pygame
from pathlib import Path
import subprocess
import threading

# Local imports
sys.path.insert(0, str(Path(__file__).parent))
from accordion import (AccordionListener, AudioPlayer, TREBLE_NOTES, BASS_CHORDS,
                       _BASS_NOTE_TO_ROOT, note_name, PORT_NAME, SOUNDFONT)
from tune_loader import (load_tunebook, get_key_chords, get_beat_pattern,
                         Tune, TuneSetting, Note)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
WIN_W, WIN_H = 1024, 700
FPS          = 60
FAVORITES_DIR  = Path.home() / '.acc'
TUNEBOOK       = FAVORITES_DIR / 'thesession.abc'
FAVORITES_FILE = FAVORITES_DIR / 'favorites.json'

# Colours
BG          = (20,  20,  30)
TEXT        = (230, 230, 230)
DIM         = (110, 110, 130)
ACCENT      = (70,  130, 180)
C_ROW_COL   = (65,  105, 225)
B_ROW_COL   = (46,  139,  87)
CORRECT_COL = (50,  205,  50)
WRONG_COL   = (210,  50,  50)
BASS_COL    = (255, 140,   0)
CHORD_COL   = (255, 215,   0)
BTN_NORMAL  = (40,  40,   65)
BTN_HOVER   = (60,  60,  100)
BTN_ACTIVE  = (80,  80,  130)
WHITE       = (255, 255, 255)
BLACK       = (0,   0,   0)

# Speeds (pixels per eighth-note in play-along highway)
HIGHWAY_SPEED = 40          # px per eighth-note unit at 100 BPM base
NOW_X         = 180         # x position of the "play now" line

DEFAULT_BPM   = 80
MIN_BPM       = 40
MAX_BPM       = 180

HIT_TOLERANCE_MS = 250      # ±ms window counted as "on time"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _font(size: int, bold: bool = False) -> pygame.font.Font:
    return pygame.font.SysFont('dejavusans', size, bold=bold)


def draw_text(surf, text, font, colour, cx, cy, anchor='center'):
    img = font.render(str(text), True, colour)
    r   = img.get_rect()
    if   anchor == 'center': r.center    = (cx, cy)
    elif anchor == 'left':   r.midleft   = (cx, cy)
    elif anchor == 'right':  r.midright  = (cx, cy)
    surf.blit(img, r)
    return r


def draw_button(surf, rect, text, font, hovered=False, active=False):
    col = BTN_ACTIVE if active else (BTN_HOVER if hovered else BTN_NORMAL)
    pygame.draw.rect(surf, col, rect, border_radius=8)
    pygame.draw.rect(surf, ACCENT, rect, 2, border_radius=8)
    draw_text(surf, text, font, TEXT, rect.centerx, rect.centery)


# ---------------------------------------------------------------------------
# Treble staff helpers
# ---------------------------------------------------------------------------
# Chromatic pitch class -> (diatonic name, is_sharp)
_PC_TO_NOTE = {
    0: ('C', False), 1: ('C', True),  2: ('D', False), 3: ('D', True),
    4: ('E', False), 5: ('F', False), 6: ('F', True),  7: ('G', False),
    8: ('G', True),  9: ('A', False), 10: ('A', True), 11: ('B', False),
}
_NOTE_STEP = {'C': 0, 'D': 1, 'E': 2, 'F': 3, 'G': 4, 'A': 5, 'B': 6}

def _midi_to_staff(midi: int) -> tuple[int, bool]:
    """Return (staff_pos, is_sharp).  staff_pos=0 → E4 (bottom treble line)."""
    name, sharp = _PC_TO_NOTE[midi % 12]
    octave = (midi // 12) - 1
    return (octave - 4) * 7 + (_NOTE_STEP[name] - 2), sharp


def _note_appearance(dur: float) -> tuple[bool, int, bool, bool]:
    """Return (filled, n_flags, dotted, no_stem) for a note duration in eighths."""
    # Detect dotted note: dur = base * 3/2  →  base = dur * 2/3
    base = dur * 2 / 3
    if base in (0.5, 1.0, 2.0, 4.0, 8.0):
        dotted, d = True, base
    else:
        dotted, d = False, dur
    if d >= 8:  return False, 0, dotted, True   # whole
    if d >= 4:  return False, 0, dotted, False  # half
    if d >= 2:  return True,  0, dotted, False  # quarter
    if d >= 1:  return True,  1, dotted, False  # eighth
    return          True,  2, dotted, False     # sixteenth


# ---------------------------------------------------------------------------
# Application shell
# ---------------------------------------------------------------------------

class App:
    def __init__(self):
        pygame.init()
        pygame.display.set_caption('Irish Button Accordion Tutor')
        self.screen  = pygame.display.set_mode((WIN_W, WIN_H))
        self.clock   = pygame.time.Clock()
        self._stack: list = []

        # Audio — always created, independent of MIDI connection
        self.audio = AudioPlayer(SOUNDFONT)

        # MIDI event queue shared with AccordionListener
        self.midi_q  = queue.Queue()
        self.listener = None
        self._midi_connected   = False
        self._midi_check_ms    = 0
        self._init_midi()

        # Load tunebook
        self.tunes = self._load_tunebook()

        # favorites: maps x_ref (int) -> setting index (int)
        self.favorites: dict[int, int] = self._load_favorites()

        self.push(MainMenuScreen(self))

    # ------------------------------------------------------------------
    def _load_tunebook(self) -> list:
        FAVORITES_DIR.mkdir(parents=True, exist_ok=True)
        if not TUNEBOOK.exists():
            print("No tunebook found. Use 'Import Tunebook' to load one.")
            return []
        print(f"Loading tunebook from {TUNEBOOK} …")
        tunes = load_tunebook(str(TUNEBOOK))
        print(f"  Loaded {len(tunes)} tunes.")
        return tunes

    def _load_favorites(self) -> dict[int, int]:
        FAVORITES_DIR.mkdir(parents=True, exist_ok=True)
        try:
            data = json.loads(FAVORITES_FILE.read_text())
            return {int(k): int(v) for k, v in data.items()}
        except Exception:
            return {}

    def save_favorites(self):
        FAVORITES_DIR.mkdir(parents=True, exist_ok=True)
        FAVORITES_FILE.write_text(
            json.dumps({str(k): v for k, v in self.favorites.items()}, indent=2)
        )

    # ------------------------------------------------------------------
    def import_tunebook(self):
        """Open a file dialog in a background thread so pygame keeps running."""
        _DIALOG = (
            "import tkinter as tk; from tkinter import filedialog; "
            "root = tk.Tk(); root.withdraw(); root.attributes('-topmost', True); "
            "p = filedialog.askopenfilename("
            "title='Import TheSession Tunebook (ABC)',"
            "filetypes=[('ABC files','*.abc'),('All files','*.*')]); "
            "root.destroy(); print(p)"
        )

        def _run():
            result = subprocess.run(
                [sys.executable, '-c', _DIALOG],
                capture_output=True, text=True,
            )
            path = result.stdout.strip()
            if not path:
                return
            try:
                import shutil
                shutil.copy(path, TUNEBOOK)
                self.tunes = self._load_tunebook()
                print(f"Tunebook imported from {path}")
            except Exception as e:
                print(f"Import failed: {e}")

        threading.Thread(target=_run, daemon=True).start()

    def _init_midi(self):
        try:
            self.listener = AccordionListener(
                port_name=PORT_NAME,
                audio=self.audio,
                event_queue=self.midi_q,
            )
            self.listener.open()
            self._midi_connected = True
            print(f"MIDI: connected to '{PORT_NAME}'")
        except Exception as e:
            print(f"MIDI warning: {e}")
            self.listener = None
            self._midi_connected = False

    @staticmethod
    def _midi_port_available(port_name: str) -> bool:
        """Lightweight check — does not create a full AccordionListener."""
        try:
            import rtmidi
            mi = rtmidi.MidiIn()
            found = any(port_name in p for p in mi.get_ports())
            mi.close_port()
            return found
        except Exception:
            return False

    def _poll_midi(self, dt_ms: int):
        """Check MIDI connection every 2 s; reconnect automatically if port reappears."""
        self._midi_check_ms += dt_ms
        if self._midi_check_ms < 2000:
            return
        self._midi_check_ms = 0

        if self.listener is None:
            # Listener was never created (e.g. ALSA unavailable at startup).
            # Only attempt a full init if the port is now visible.
            if self._midi_port_available(PORT_NAME):
                self._init_midi()
            return

        port_visible = self.listener.is_port_available()
        if self._midi_connected and not port_visible:
            self._midi_connected = False
            print("MIDI: device disconnected")
        elif not self._midi_connected and port_visible:
            if self.listener.reconnect():
                self._midi_connected = True
                print(f"MIDI: reconnected to '{PORT_NAME}'")

    def push(self, screen):
        self._stack.append(screen)

    def pop(self):
        if len(self._stack) > 1:
            self._stack.pop()

    @property
    def current(self):
        return self._stack[-1]

    # ------------------------------------------------------------------
    def _draw_midi_banner(self, surf):
        """Amber banner at top when MIDI device is not connected."""
        banner = pygame.Surface((WIN_W, 36), pygame.SRCALPHA)
        banner.fill((180, 110, 0, 210))
        surf.blit(banner, (0, 0))
        f = _font(17)
        msg = f"MIDI device '{PORT_NAME}' not connected — reconnecting automatically…"
        draw_text(surf, msg, f, (255, 230, 100), WIN_W // 2, 18, 'center')

    def run(self):
        try:
            while True:
                dt = self.clock.tick(FPS)

                self._poll_midi(dt)

                # Drain MIDI queue
                midi_events = []
                while not self.midi_q.empty():
                    midi_events.append(self.midi_q.get_nowait())

                for event in pygame.event.get():
                    if event.type == pygame.QUIT:
                        self._quit()
                    self.current.handle_event(event)

                for me in midi_events:
                    self.current.handle_midi(me)

                self.current.update(dt)
                self.screen.fill(BG)
                self.current.draw(self.screen)
                if not self._midi_connected:
                    self._draw_midi_banner(self.screen)
                pygame.display.flip()
        except SystemExit:
            pass

    def _quit(self):
        if self.listener:
            self.listener.close()
        self.audio.close()
        pygame.quit()
        sys.exit()


# ---------------------------------------------------------------------------
# Base screen
# ---------------------------------------------------------------------------

class Screen:
    def __init__(self, app: App):
        self.app = app

    def handle_event(self, event):   pass
    def handle_midi(self, me: dict): pass
    def update(self, dt_ms: int):    pass
    def draw(self, surf):            pass

    def _back_button(self, surf, font):
        r = pygame.Rect(14, 14, 90, 36)
        mx, my = pygame.mouse.get_pos()
        hov = r.collidepoint(mx, my)
        draw_button(surf, r, '← Back', font, hovered=hov)
        return r

    def _bpm_controls(self, surf, font, bpm, cx, y):
        """Draw BPM label + −/+ buttons. Returns (minus_rect, plus_rect)."""
        lbl = f"BPM: {bpm}"
        draw_text(surf, lbl, font, TEXT, cx, y)
        w = font.size(lbl)[0]
        mr = pygame.Rect(cx - w // 2 - 50, y - 16, 36, 32)
        pr = pygame.Rect(cx + w // 2 + 14, y - 16, 36, 32)
        mx, my = pygame.mouse.get_pos()
        draw_button(surf, mr, '−', font, mr.collidepoint(mx, my))
        draw_button(surf, pr, '+', font, pr.collidepoint(mx, my))
        return mr, pr


# ---------------------------------------------------------------------------
# Main menu
# ---------------------------------------------------------------------------

class MainMenuScreen(Screen):
    def __init__(self, app):
        super().__init__(app)
        self._f_title  = _font(52, bold=True)
        self._f_btn    = _font(28)
        self._f_sub    = _font(18)
        self._btns = [
            ('Play Along',       self._go_play),
            ('Bass Tutor',       self._go_bass),
            ('Combined',         self._go_combined),
            ('Import Tunebook',   app.import_tunebook),
            ('Quit',             app._quit),
        ]

    def _go_play(self):
        self.app.push(TuneSelectScreen(self.app, mode='play'))

    def _go_bass(self):
        self.app.push(TuneSelectScreen(self.app, mode='bass'))

    def _go_combined(self):
        self.app.push(CombinedPlaceholder(self.app))

    def handle_event(self, event):
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            mx, my = event.pos
            for rect, action in self._btn_rects:
                if rect.collidepoint(mx, my):
                    action()

    def draw(self, surf):
        self._btn_rects = []
        draw_text(surf, 'Irish Button Accordion Tutor',
                  self._f_title, ACCENT, WIN_W // 2, 130, 'center')
        draw_text(surf, 'B/C System', self._f_sub, DIM, WIN_W // 2, 185, 'center')

        bw, bh, gap = 320, 60, 20
        total = len(self._btns) * (bh + gap) - gap
        start_y = WIN_H // 2 - total // 2

        mx, my = pygame.mouse.get_pos()
        for i, (label, action) in enumerate(self._btns):
            r = pygame.Rect(WIN_W // 2 - bw // 2,
                            start_y + i * (bh + gap), bw, bh)
            draw_button(surf, r, label, self._f_btn, r.collidepoint(mx, my))
            self._btn_rects.append((r, action))


# ---------------------------------------------------------------------------
# Tune selection
# ---------------------------------------------------------------------------

class TuneSelectScreen(Screen):
    ITEM_H   = 52
    VISIBLE  = 11

    def __init__(self, app, mode: str):
        super().__init__(app)
        self._mode   = mode
        self._tunes  = app.tunes
        self._scroll = 0
        self._query  = ''
        self._f      = _font(22)
        self._f_sm   = _font(17)
        self._f_hd   = _font(28, bold=True)
        self._filtered: list[Tune] = self._tunes[:]
        self._search_active = False

    # -- filtering --
    def _filter(self):
        q = self._query.lower()
        if q:
            self._filtered = [t for t in self._tunes
                              if q in t.title.lower() or q in t.rhythm]
        else:
            self._filtered = self._tunes[:]
        self._scroll = 0

    def handle_event(self, event):
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            mx, my = event.pos
            # Back
            if self._back_rect.collidepoint(mx, my):
                self.app.pop(); return
            # Search box
            if self._search_rect.collidepoint(mx, my):
                self._search_active = True
                return
            else:
                self._search_active = False
            # Tune items (left-click → auto-launch or setting select)
            for rect, tune in self._item_rects:
                if rect.collidepoint(mx, my):
                    self._select(tune); return

        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 3:
            mx, my = event.pos
            # Right-click always opens setting select (to change favourite)
            for rect, tune in self._item_rects:
                if rect.collidepoint(mx, my) and len(tune.settings) > 1:
                    self.app.push(SettingSelectScreen(self.app, tune, self._mode))
                    return

        if event.type == pygame.MOUSEWHEEL:
            self._scroll = max(0, min(
                self._scroll - event.y,
                max(0, len(self._filtered) - self.VISIBLE)
            ))

        if event.type == pygame.KEYDOWN and self._search_active:
            if event.key == pygame.K_BACKSPACE:
                self._query = self._query[:-1]
            elif event.key == pygame.K_ESCAPE:
                self._search_active = False
            elif event.unicode.isprintable():
                self._query += event.unicode
            self._filter()

    def _select(self, tune: Tune):
        fav = self.app.favorites.get(tune.x_ref)
        if len(tune.settings) == 1:
            self._launch(tune, tune.settings[0])
        elif fav is not None and fav < len(tune.settings):
            self._launch(tune, tune.settings[fav])
        else:
            self.app.push(SettingSelectScreen(self.app, tune, self._mode))

    def _launch(self, tune: Tune, setting: TuneSetting):
        if self._mode == 'play':
            self.app.push(PlayAlongScreen(self.app, tune, setting))
        else:
            self.app.push(BassTutorScreen(self.app, tune, setting))

    def draw(self, surf):
        self._item_rects = []
        self._back_rect  = self._back_button(surf, self._f_sm)

        title = 'Select Tune — ' + ('Play Along' if self._mode == 'play' else 'Bass Tutor')
        draw_text(surf, title, self._f_hd, ACCENT, WIN_W // 2, 30, 'center')

        # Search box
        sx = 110; sy = 60; sw = WIN_W - sx - 20; sh = 34
        self._search_rect = pygame.Rect(sx, sy, sw, sh)
        pygame.draw.rect(surf, BTN_NORMAL, self._search_rect, border_radius=6)
        border_col = ACCENT if self._search_active else DIM
        pygame.draw.rect(surf, border_col, self._search_rect, 2, border_radius=6)
        placeholder = self._query or 'Search tunes…'
        col = TEXT if self._query else DIM
        draw_text(surf, placeholder, self._f_sm, col, sx + 8, sy + 17, 'left')

        # Tune list
        list_y0 = 104
        mx, my  = pygame.mouse.get_pos()
        for i in range(self.VISIBLE):
            idx = self._scroll + i
            if idx >= len(self._filtered):
                break
            tune = self._filtered[idx]
            ry   = list_y0 + i * self.ITEM_H
            r    = pygame.Rect(14, ry, WIN_W - 28, self.ITEM_H - 4)
            hov  = r.collidepoint(mx, my)
            col  = BTN_HOVER if hov else BTN_NORMAL
            pygame.draw.rect(surf, col, r, border_radius=6)

            has_fav = tune.x_ref in self.app.favorites
            RIGHT_COL = 130   # px reserved on right for key + settings count

            # Clip title and rhythm to the left portion so they can't bleed right
            surf.set_clip(pygame.Rect(r.x, ry, r.width - RIGHT_COL, self.ITEM_H))
            draw_text(surf, tune.title, self._f, TEXT, r.x + 14, ry + 16, 'left')
            draw_text(surf, tune.display_rhythm, self._f_sm, DIM, r.x + 14, ry + 36, 'left')
            surf.set_clip(None)

            # Right column: key top, settings count bottom
            draw_text(surf, tune.default_key, self._f_sm, ACCENT,
                      r.right - 14, ry + 16, 'right')
            ns = len(tune.settings)
            if ns > 1:
                fav_label = f'★  {ns} settings' if has_fav else f'{ns} settings'
                fav_col   = (255, 215, 0) if has_fav else DIM
                draw_text(surf, fav_label, self._f_sm, fav_col,
                          r.right - 14, ry + 36, 'right')
            self._item_rects.append((r, tune))

        # Scroll / hint
        total = len(self._filtered)
        hint  = 'right-click → settings / change favourite'
        if total > self.VISIBLE:
            draw_text(surf, f"↑↓ scroll  ({self._scroll+1}–"
                      f"{min(self._scroll+self.VISIBLE, total)}/{total})   |   {hint}",
                      self._f_sm, DIM, WIN_W // 2, WIN_H - 18, 'center')
        else:
            draw_text(surf, hint, self._f_sm, DIM, WIN_W // 2, WIN_H - 18, 'center')


# ---------------------------------------------------------------------------
# Setting selection
# ---------------------------------------------------------------------------

class SettingSelectScreen(Screen):
    ITEM_H   = 56
    LIST_Y0  = 96
    LIST_BOT = WIN_H - 30   # leave room for hint line

    @property
    def _visible(self):
        return max(1, (self.LIST_BOT - self.LIST_Y0) // self.ITEM_H)

    def __init__(self, app, tune: Tune, mode: str):
        super().__init__(app)
        self._tune    = tune
        self._mode    = mode
        self._scroll  = 0
        self._f       = _font(22)
        self._f_sm    = _font(17)
        self._f_hd    = _font(28, bold=True)

    def handle_event(self, event):
        n = len(self._tune.settings)
        if event.type == pygame.MOUSEWHEEL:
            self._scroll = max(0, min(self._scroll - event.y, n - self._visible))
            return
        if event.type == pygame.KEYDOWN:
            if event.key in (pygame.K_UP, pygame.K_LEFT):
                self._scroll = max(0, self._scroll - 1); return
            if event.key in (pygame.K_DOWN, pygame.K_RIGHT):
                self._scroll = max(0, min(self._scroll + 1, n - self._visible)); return
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            mx, my = event.pos
            if self._back_rect.collidepoint(mx, my):
                self.app.pop(); return
            for rect, star_rect, i, s in self._item_rects:
                if star_rect.collidepoint(mx, my):
                    self._toggle_fav(i); return
                if rect.collidepoint(mx, my):
                    self._launch(s); return

    def _toggle_fav(self, idx: int):
        xref = self._tune.x_ref
        if self.app.favorites.get(xref) == idx:
            del self.app.favorites[xref]   # un-favourite
        else:
            self.app.favorites[xref] = idx
        self.app.save_favorites()

    def _launch(self, setting: TuneSetting):
        if self._mode == 'play':
            self.app.push(PlayAlongScreen(self.app, self._tune, setting))
        else:
            self.app.push(BassTutorScreen(self.app, self._tune, setting))

    def draw(self, surf):
        self._item_rects = []
        self._back_rect  = self._back_button(surf, self._f_sm)
        draw_text(surf, self._tune.title, self._f_hd, ACCENT,
                  WIN_W // 2, 34, 'center')
        draw_text(surf, 'Choose a setting  (★ to favourite):', self._f_sm, DIM,
                  WIN_W // 2, 66, 'center')

        fav_idx = self.app.favorites.get(self._tune.x_ref)
        mx, my  = pygame.mouse.get_pos()
        f_star  = _font(22)
        n       = len(self._tune.settings)
        vis     = self._visible
        # clamp scroll in case window was resized or settings removed
        self._scroll = max(0, min(self._scroll, max(0, n - vis)))
        for row, idx in enumerate(range(self._scroll, min(self._scroll + vis, n))):
            s   = self._tune.settings[idx]
            ry  = self.LIST_Y0 + row * self.ITEM_H
            r   = pygame.Rect(40, ry, WIN_W - 80, self.ITEM_H - 6)
            hov = r.collidepoint(mx, my)
            pygame.draw.rect(surf, BTN_HOVER if hov else BTN_NORMAL, r, border_radius=6)

            is_fav = (fav_idx == idx)
            star_r = pygame.Rect(r.right - 44, ry + 10, 34, 30)
            star_c = (255, 215, 0) if is_fav else DIM
            draw_text(surf, '★', f_star, star_c, star_r.centerx, star_r.centery)

            lbl = f"Setting {idx+1}"
            if s.contributor:
                lbl += f"  —  {s.contributor}"
            if is_fav:
                lbl += '  ★'
            draw_text(surf, lbl, self._f, TEXT, r.x + 14, ry + 16, 'left')
            draw_text(surf, f"Key: {s.key}  Meter: {s.meter}  "
                      f"Notes: {len(s.notes)}", self._f_sm, DIM,
                      r.x + 14, ry + 36, 'left')
            self._item_rects.append((r, star_r, idx, s))

        # Scroll hint
        if n > vis:
            draw_text(surf, f'↑↓ scroll  ({self._scroll+1}–{min(self._scroll+vis, n)}/{n})',
                      self._f_sm, DIM, WIN_W // 2, WIN_H - 16, 'center')


# ---------------------------------------------------------------------------
# Play Along screen
# ---------------------------------------------------------------------------

class PlayAlongScreen(Screen):
    # Treble staff geometry
    STAFF_E4_Y   = 385   # screen y of E4 (bottom staff line, pos=0)
    STAFF_STEP   = 10    # px per diatonic step upward
    NOTE_RX      = 9     # note-head half-width
    NOTE_RY      = 6     # note-head half-height
    STEM_LEN     = 38    # stem length (px)
    LEDGER_HALF  = 20    # half-width of ledger line
    STAFF_TOP_VIS = 225  # top of now-line (covers F#6 at y≈235)
    STAFF_BOT_VIS = 435  # bottom of now-line (covers B3 at y≈415)
    LOOKAHEAD    = WIN_W - NOW_X

    def __init__(self, app, tune: Tune, setting: TuneSetting):
        super().__init__(app)
        self._tune    = tune
        self._setting = setting
        self._setting_idx = tune.settings.index(setting)
        self._bpm     = DEFAULT_BPM
        self._running = False

        self._f_hd  = _font(26, bold=True)
        self._f     = _font(20)
        self._f_sm  = _font(16)
        self._f_big = _font(36, bold=True)
        self._f_star = _font(22)

        # Build onset list: (onset_in_eighths, Note)
        self._onsets: list[tuple[float, Note]] = []
        t = 0.0
        for note in setting.notes:
            if not note.is_rest:
                self._onsets.append((t, note))
            t += note.duration
        self._total_eighths = t

        # Playback state
        self._pos_eighths = 0.0      # current playback position in eighth notes
        self._eighths_per_ms = 0.0   # updated on BPM change
        self._update_speed()

        self._score_correct = 0
        self._score_wrong   = 0
        self._feedback_col  = None
        self._feedback_timer = 0
        self._expected_midi: set[int] = set()
        self._hit_set:    set[int] = set()   # onset indices correctly played
        self._missed_set: set[int] = set()   # onset indices whose window has passed unhit

        # Guide audio state
        self._guide_enabled   = True
        self._guide_triggered: set[int] = set()   # indices into _onsets already note-on'd
        self._guide_active:   dict[int, float] = {}  # onset_idx -> end_eighths

        # Beat pattern + bar length
        self._pattern = get_beat_pattern(setting.meter)
        try:
            n, d = setting.meter.split('/')
            self._bar_eighths = int(n) * 8 / int(d)
        except Exception:
            self._bar_eighths = 8.0

        self._countdown_ms = 0

        # Loop control
        self._loop_total      = 3
        self._loop_current    = 1

        self._back_rect       = None
        self._start_rect      = None
        self._reset_rect      = None
        self._delay_rect      = None
        self._minus_rect      = None
        self._plus_rect       = None
        self._fav_rect        = None
        self._loop_minus_rect = None
        self._loop_plus_rect  = None

        self._f_countdown  = _font(96, bold=True)

    def _update_speed(self):
        # One eighth note at BPM (quarter = BPM): eighth = BPM/2 per min
        # ms per eighth = 60000 / (BPM * 2)  ... but for compound time (6/8)
        # the BPM usually counts dotted quarters = 3 eighths
        # We'll just treat BPM as "beats per minute where 1 beat = 2 eighth notes"
        # i.e. 1 eighth note = 30000 / BPM ms
        self._eighths_per_ms = self._bpm / 30000.0

    def _reset(self, countdown=0):
        self._stop_guide_audio()
        self._running        = False
        self._countdown_ms   = countdown
        self._pos_eighths    = 0.0
        self._loop_current   = 1
        self._score_correct  = 0
        self._score_wrong    = 0
        self._feedback_col   = None
        self._feedback_timer = 0
        self._expected_midi  = set()
        self._hit_set        = set()
        self._missed_set     = set()

    def _eighths_to_ms(self, eighths):
        if self._eighths_per_ms == 0:
            return 0
        return eighths / self._eighths_per_ms

    def _staff_y(self, pos: int) -> int:
        """Screen y for a diatonic staff position (pos=0 is E4 bottom line)."""
        return self.STAFF_E4_Y - pos * self.STAFF_STEP

    # -- visible notes --
    def _visible_notes(self):
        """Return (x_px, width_px, note, is_past, is_next_loop) for visible notes."""
        px_per_eighth = HIGHWAY_SPEED * (self._bpm / 100)
        result = []
        for onset, note in self._onsets:
            x = NOW_X + (onset - self._pos_eighths) * px_per_eighth
            w = max(8, note.duration * px_per_eighth - 4)
            if x + w >= 0 and x <= WIN_W:
                result.append((x, w, note, onset < self._pos_eighths, False))
        # Show start of next loop in the right-side lookahead
        if self._loop_current < self._loop_total and self._total_eighths > 0:
            for onset, note in self._onsets:
                x = NOW_X + (onset + self._total_eighths - self._pos_eighths) * px_per_eighth
                w = max(8, note.duration * px_per_eighth - 4)
                if x + w >= 0 and x <= WIN_W:
                    result.append((x, w, note, False, True))
        return result

    def _toggle_fav(self):
        xref = self._tune.x_ref
        if self.app.favorites.get(xref) == self._setting_idx:
            del self.app.favorites[xref]
        else:
            self.app.favorites[xref] = self._setting_idx
        self.app.save_favorites()

    def _stop_guide_audio(self):
        """Silence all currently playing guide notes."""
        ch = AudioPlayer.CH_GUIDE
        for i in list(self._guide_active):
            _, note = self._onsets[i]
            self.app.audio.noteoff(ch, note.midi)
        self._guide_active.clear()
        self._guide_triggered.clear()

    def handle_event(self, event):
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            mx, my = event.pos
            if self._back_rect and self._back_rect.collidepoint(mx, my):
                self._reset(); self.app.pop(); return
            if self._fav_rect and self._fav_rect.collidepoint(mx, my):
                self._toggle_fav(); return
            if self._reset_rect and self._reset_rect.collidepoint(mx, my):
                self._reset()
            if self._start_rect and self._start_rect.collidepoint(mx, my):
                if self._countdown_ms > 0:
                    self._countdown_ms = 0          # cancel countdown
                else:
                    self._running = not self._running
                    if not self._running:
                        self._stop_guide_audio()
            if self._delay_rect and self._delay_rect.collidepoint(mx, my):
                self._reset(countdown=5_000)
            if self._minus_rect and self._minus_rect.collidepoint(mx, my):
                self._bpm = max(MIN_BPM, self._bpm - 5); self._update_speed()
            if self._plus_rect and self._plus_rect.collidepoint(mx, my):
                self._bpm = min(MAX_BPM, self._bpm + 5); self._update_speed()
            if self._loop_minus_rect and self._loop_minus_rect.collidepoint(mx, my):
                self._loop_total = max(1, self._loop_total - 1)
            if self._loop_plus_rect and self._loop_plus_rect.collidepoint(mx, my):
                self._loop_total = min(10, self._loop_total + 1)

        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_SPACE:
                if self._countdown_ms > 0:
                    self._countdown_ms = 0
                else:
                    self._running = not self._running
                    if not self._running:
                        self._stop_guide_audio()
            elif event.key == pygame.K_r:
                self._reset()
            elif event.key == pygame.K_LEFT:
                self._bpm = max(MIN_BPM, self._bpm - 5); self._update_speed()
            elif event.key == pygame.K_RIGHT:
                self._bpm = min(MAX_BPM, self._bpm + 5); self._update_speed()
            elif event.key == pygame.K_LEFTBRACKET:
                self._loop_total = max(1, self._loop_total - 1)
            elif event.key == pygame.K_RIGHTBRACKET:
                self._loop_total = min(10, self._loop_total + 1)
            elif event.key == pygame.K_g:
                self._guide_enabled = not self._guide_enabled
                if not self._guide_enabled:
                    self._stop_guide_audio()

    def handle_midi(self, me: dict):
        if not me['is_on'] or me['channel'] != 0:
            return
        note = me['note']
        if note in self._expected_midi:
            self._score_correct += 1
            self._feedback_col   = CORRECT_COL
            # Mark the earliest in-window onset for this midi as hit
            tol = HIT_TOLERANCE_MS * self._eighths_per_ms
            for i, (onset, n) in enumerate(self._onsets):
                if n.midi == note and abs(onset - self._pos_eighths) <= tol:
                    self._hit_set.add(i)
                    self._missed_set.discard(i)
                    break
        else:
            self._score_wrong   += 1
            self._feedback_col   = WRONG_COL
        self._feedback_timer = 400

    def update(self, dt_ms):
        if self._feedback_timer > 0:
            self._feedback_timer -= dt_ms
            if self._feedback_timer <= 0:
                self._feedback_col = None

        if self._countdown_ms > 0:
            self._countdown_ms = max(0, self._countdown_ms - dt_ms)
            if self._countdown_ms == 0:
                self._running = True
            return

        if not self._running:
            return

        self._pos_eighths += dt_ms * self._eighths_per_ms

        # Loop
        if self._total_eighths > 0 and self._pos_eighths > self._total_eighths:
            self._stop_guide_audio()
            if self._loop_current < self._loop_total:
                self._loop_current += 1
                self._pos_eighths -= self._total_eighths   # preserve fractional overflow
                self._hit_set.clear()
                self._missed_set.clear()
            else:
                self._running = False
                self._loop_current = 1
                self._pos_eighths = 0.0
                return   # prevent guide audio re-triggering in this same frame

        # Work out what notes are "at the now line" (within ±tolerance)
        tol = HIT_TOLERANCE_MS * self._eighths_per_ms
        self._expected_midi = set()
        for i, (onset, note) in enumerate(self._onsets):
            if abs(onset - self._pos_eighths) <= tol:
                self._expected_midi.add(note.midi)
            # Mark as missed once the window has fully passed and not yet judged
            elif (onset + tol < self._pos_eighths
                  and i not in self._hit_set
                  and i not in self._missed_set):
                self._missed_set.add(i)

        # Drive guide audio
        if self._guide_enabled:
            audio = self.app.audio
            ch    = AudioPlayer.CH_GUIDE
            # Stop finished notes FIRST so a repeated pitch gets noteoff
            # before the new noteon, allowing it to re-trigger correctly.
            for i in [k for k, end in self._guide_active.items()
                      if self._pos_eighths >= end]:
                _, note = self._onsets[i]
                audio.noteoff(ch, note.midi)
                del self._guide_active[i]
            # Then start notes whose onset has been reached
            for i, (onset, note) in enumerate(self._onsets):
                if i not in self._guide_triggered and onset <= self._pos_eighths:
                    audio.noteon(ch, note.midi, 65)
                    self._guide_triggered.add(i)
                    self._guide_active[i] = onset + note.duration

    def draw(self, surf):
        self._back_rect = self._back_button(surf, self._f_sm)

        # Header
        draw_text(surf, self._tune.title, self._f_hd, ACCENT,
                  WIN_W // 2, 32, 'center')
        draw_text(surf, f"Key: {self._setting.key}  |  {self._tune.display_rhythm}",
                  self._f_sm, DIM, WIN_W // 2, 60, 'center')

        # Favourite star (top-right)
        mx, my = pygame.mouse.get_pos()
        is_fav = self.app.favorites.get(self._tune.x_ref) == self._setting_idx
        self._fav_rect = pygame.Rect(WIN_W - 48, 10, 38, 38)
        star_col = (255, 215, 0) if is_fav else DIM
        draw_text(surf, '★', self._f_star, star_col,
                  self._fav_rect.centerx, self._fav_rect.centery)

        # BPM controls
        self._minus_rect, self._plus_rect = self._bpm_controls(
            surf, self._f_sm, self._bpm, WIN_W // 2, 88)

        # Button row: [Reset]  [Start/Stop]  [▶ +5s]
        mx, my = pygame.mouse.get_pos()
        self._reset_rect = pygame.Rect(WIN_W // 2 - 187, 108, 100, 40)
        self._start_rect = pygame.Rect(WIN_W // 2 -  70, 108, 140, 40)
        self._delay_rect = pygame.Rect(WIN_W // 2 +  82, 108, 120, 40)

        draw_button(surf, self._reset_rect, '↺ Reset', self._f_sm,
                    self._reset_rect.collidepoint(mx, my))
        if self._countdown_ms > 0:
            secs  = (self._countdown_ms + 999) // 1000
            label = f'Cancel ({secs})'
        elif self._running:
            label = '⏹ Stop'
        else:
            label = '▶ Start'
        draw_button(surf, self._start_rect, label, self._f,
                    self._start_rect.collidepoint(mx, my),
                    self._running or self._countdown_ms > 0)
        draw_button(surf, self._delay_rect, '▶ +5s', self._f_sm,
                    self._delay_rect.collidepoint(mx, my))

        # Loop count controls
        loop_cx = WIN_W // 2 + 295
        loop_cy = 128
        self._loop_minus_rect = pygame.Rect(loop_cx - 70, loop_cy - 14, 26, 28)
        self._loop_plus_rect  = pygame.Rect(loop_cx + 44, loop_cy - 14, 26, 28)
        draw_button(surf, self._loop_minus_rect, '−', self._f_sm,
                    self._loop_minus_rect.collidepoint(mx, my))
        draw_button(surf, self._loop_plus_rect, '+', self._f_sm,
                    self._loop_plus_rect.collidepoint(mx, my))
        if self._running:
            loop_lbl = f'Loop {self._loop_current}/{self._loop_total}'
            loop_col = ACCENT
        else:
            loop_lbl = f'Loops: {self._loop_total}'
            loop_col = TEXT
        draw_text(surf, loop_lbl, self._f_sm, loop_col, loop_cx, loop_cy, 'center')

        # Beat ruler
        pattern = self._pattern
        beats   = len(pattern)
        bw      = min(50, (WIN_W - 60) // beats)
        bx0     = WIN_W // 2 - beats * bw // 2
        bar_len = sum(1 for _ in pattern)   # = beats
        cur_beat = (int(self._pos_eighths) % beats) if self._running else -1
        for bi, role in enumerate(pattern):
            bx = bx0 + bi * bw
            by = 168
            col = (BASS_COL if role == 'B' else
                   CHORD_COL if role == 'C' else DIM)
            r = bi == cur_beat
            radius = 12 if role != '.' else 6
            pygame.draw.circle(surf, col if not r else WHITE,
                               (bx + bw // 2, by + 12), radius)
            if role != '.':
                draw_text(surf, role, self._f_sm,
                          BLACK if r else BLACK,
                          bx + bw // 2, by + 12, 'center')

        # ── Treble staff ────────────────────────────────────────────────
        px_per_eighth = HIGHWAY_SPEED * (self._bpm / 100)

        # Five staff lines: E4(0) G4(2) B4(4) D5(6) F5(8)
        line_col = (75, 75, 100)
        for lp in (0, 2, 4, 6, 8):
            sy = self._staff_y(lp)
            pygame.draw.line(surf, line_col, (0, sy), (WIN_W, sy), 1)

        # Bar lines (drawn before notes so notes sit on top)
        # Each bar line is placed so that:
        #   • it sits at least 20 px before the first note of the new bar
        #   • it sits at least 5 px after the right edge of the last note in the
        #     previous bar (note-head half-width ≈ NOTE_RX; dot adds ~7 px more)
        if self._bar_eighths > 0 and self._total_eighths > 0:
            bar_col = (105, 105, 140)
            n_bars = int(self._total_eighths / self._bar_eighths) + 2
            for i in range(1, n_bars):   # skip i=0 (no line before bar 1)
                bar_onset   = i * self._bar_eighths
                prev_onset  = (i - 1) * self._bar_eighths
                # Constraint 1: 15 px before first note of this bar
                bx_before = int(NOW_X + (bar_onset - self._pos_eighths) * px_per_eighth) - 20
                # Constraint 2: 5 px after last note right-edge in previous bar
                bx_after = 0
                for onset, note in self._onsets:
                    if prev_onset <= onset < bar_onset:
                        nx = int(NOW_X + (onset - self._pos_eighths) * px_per_eighth)
                        _, _, dotted, _ = _note_appearance(note.duration)
                        right_edge = nx + self.NOTE_RX + (7 if dotted else 0)
                        bx_after = max(bx_after, right_edge + 5)
                bx = max(bx_before, bx_after) if bx_after else bx_before
                if 0 <= bx <= WIN_W:
                    pygame.draw.line(surf, bar_col,
                                     (bx, self.STAFF_TOP_VIS),
                                     (bx, self.STAFF_BOT_VIS), 1)

        # Loop seam — amber vertical line where the loop restarts
        if self._total_eighths > 0 and self._loop_current < self._loop_total:
            seam_x = int(NOW_X + (self._total_eighths - self._pos_eighths) * px_per_eighth)
            if 0 <= seam_x <= WIN_W:
                pygame.draw.line(surf, (200, 150, 50),
                                 (seam_x, self.STAFF_TOP_VIS),
                                 (seam_x, self.STAFF_BOT_VIS), 2)
                draw_text(surf, f'↺ {self._loop_current}/{self._loop_total}',
                          self._f_sm, (200, 150, 50), seam_x, self.STAFF_TOP_VIS - 10, 'center')

        # Thin "now" line (drawn after bar lines so it stays visible)
        pygame.draw.line(surf, (90, 90, 90),
                         (NOW_X, self.STAFF_TOP_VIS),
                         (NOW_X, self.STAFF_BOT_VIS), 1)

        # Note heads
        for x, _w, note, past, next_loop in self._visible_notes():
            pos, sharp = _midi_to_staff(note.midi)
            ny = self._staff_y(pos)
            nx = int(x)

            NOTE_COL = B_ROW_COL   # single green for all notes
            if past:
                # Find onset index to check hit/miss state
                onset_idx = next(
                    (i for i, (on, n) in enumerate(self._onsets)
                     if n is note), None)
                if onset_idx is not None and onset_idx in self._missed_set:
                    col = (160, 40, 40)   # red — missed
                else:
                    col = tuple(max(0, c - 70) for c in NOTE_COL)   # dim green — hit/neutral
            elif next_loop:
                col = tuple(max(0, c - 100) for c in NOTE_COL)   # dim green preview
            else:
                col = NOTE_COL

            filled, n_flags, dotted, no_stem = _note_appearance(note.duration)
            stem_up = pos <= 4

            # Ledger lines
            lc = (95, 95, 120)
            if pos > 8:
                for lp in range(10, pos + 1, 2):
                    ly = self._staff_y(lp)
                    pygame.draw.line(surf, lc,
                        (nx - self.LEDGER_HALF, ly), (nx + self.LEDGER_HALF, ly), 1)
            elif pos < 0:
                for lp in range(-2, pos - 1, -2):
                    ly = self._staff_y(lp)
                    pygame.draw.line(surf, lc,
                        (nx - self.LEDGER_HALF, ly), (nx + self.LEDGER_HALF, ly), 1)

            # Sharp sign
            if sharp:
                draw_text(surf, '♯', self._f_sm, col,
                          nx - self.NOTE_RX - 7, ny, 'center')

            # Note head
            # Whole notes are wider; half notes same width as quarter but open
            rx = int(self.NOTE_RX * (1.5 if no_stem else 1.0))
            head_rect = pygame.Rect(nx - rx, ny - self.NOTE_RY, rx * 2, self.NOTE_RY * 2)
            if filled:
                pygame.draw.ellipse(surf, col, head_rect)
            else:
                # Open notehead: flood interior with background so it reads clearly hollow
                pygame.draw.ellipse(surf, BG, head_rect)
                pygame.draw.ellipse(surf, col, head_rect, 3)

            # Augmentation dot (3px radius for open notes to match thicker head)
            if dotted:
                dot_y = ny - self.STAFF_STEP // 2 if pos % 2 == 0 else ny
                dot_r = 3 if not filled else 2
                pygame.draw.circle(surf, col, (nx + rx + 5, dot_y), dot_r)

            if no_stem:
                continue

            # Stem + flags
            if stem_up:
                sx = nx + self.NOTE_RX - 1
                st = ny - self.STEM_LEN
                pygame.draw.line(surf, col, (sx, ny), (sx, st), 1)
                for f in range(n_flags):
                    fy = st + f * 8
                    pygame.draw.line(surf, col, (sx, fy), (sx + 10, fy + 10), 2)
            else:
                sx = nx - self.NOTE_RX + 1
                sb = ny + self.STEM_LEN
                pygame.draw.line(surf, col, (sx, ny), (sx, sb), 1)
                for f in range(n_flags):
                    fy = sb - f * 8
                    pygame.draw.line(surf, col, (sx, fy), (sx + 10, fy - 10), 2)

        # Feedback flash
        if self._feedback_col:
            overlay = pygame.Surface((WIN_W, WIN_H), pygame.SRCALPHA)
            overlay.fill((*self._feedback_col, 40))
            surf.blit(overlay, (0, 0))

        # Countdown overlay
        if self._countdown_ms > 0:
            secs = (self._countdown_ms + 999) // 1000
            overlay = pygame.Surface((WIN_W, WIN_H), pygame.SRCALPHA)
            overlay.fill((0, 0, 0, 140))
            surf.blit(overlay, (0, 0))
            draw_text(surf, str(secs), self._f_countdown, WHITE,
                      WIN_W // 2, WIN_H // 2, 'center')
            draw_text(surf, 'SPACE or click Start to cancel',
                      self._f_sm, DIM, WIN_W // 2, WIN_H // 2 + 80, 'center')

        # Score
        draw_text(surf, f"✓ {self._score_correct}   ✗ {self._score_wrong}",
                  self._f, TEXT, WIN_W // 2, 480, 'center')

        # Current expected note info
        if self._expected_midi:
            midi = next(iter(self._expected_midi))
            positions = TREBLE_NOTES.get(midi)
            if positions:
                row, btn, dirn = positions[0]
                info = f"{note_name(midi)}  —  {row} row  btn {btn}  ({dirn})"
                draw_text(surf, info, self._f_big, ACCENT,
                          WIN_W // 2, 530, 'center')

        # Guide audio toggle indicator
        guide_lbl = 'Guide: ON' if self._guide_enabled else 'Guide: OFF'
        guide_col = CORRECT_COL if self._guide_enabled else DIM
        draw_text(surf, guide_lbl, self._f_sm, guide_col, WIN_W - 14, WIN_H - 18, 'right')

        # Help
        draw_text(surf, 'SPACE = start/stop  |  R = reset  |  ← → = BPM  |  G = guide  |  [ ] = loops',
                  self._f_sm, DIM, WIN_W // 2, WIN_H - 18, 'center')


# ---------------------------------------------------------------------------
# Bass Tutor screen
# ---------------------------------------------------------------------------

class BassTutorScreen(Screen):
    def __init__(self, app, tune: Tune, setting: TuneSetting):
        super().__init__(app)
        self._tune        = tune
        self._setting     = setting
        self._setting_idx = tune.settings.index(setting)
        self._bpm         = DEFAULT_BPM
        self._running     = False

        self._f_hd    = _font(28, bold=True)
        self._f       = _font(22)
        self._f_sm    = _font(17)
        self._f_chord = _font(120, bold=True)
        self._f_chord_sm = _font(48, bold=True)
        self._f_star  = _font(22)

        self._chords  = get_key_chords(setting.key)
        self._pattern = get_beat_pattern(setting.meter)
        self._n_beats = len(self._pattern)

        # Playback state
        self._chord_idx   = 0    # index into self._chords
        self._beat_idx    = 0    # current position in beat pattern
        self._bars_on_chord = 0  # bars spent on current chord
        self._BARS_PER_CHORD = 2

        self._ms_per_eighth = 0.0
        self._eighth_accum  = 0.0
        self._update_speed()

        self._last_chord_pressed: str = ''
        self._feedback_msg:  str  = ''
        self._feedback_col        = TEXT
        self._feedback_timer: int = 0

        self._guide_enabled = True
        # Tracks guide notes currently sounding: midi -> end_time_ms
        self._guide_active: dict[int, float] = {}
        self._guide_elapsed_ms: float = 0.0   # total ms since start (for note-off timing)

        self._countdown_ms = 0

        self._back_rect  = None
        self._start_rect = None
        self._reset_rect = None
        self._delay_rect = None
        self._minus_rect = None
        self._plus_rect  = None
        self._fav_rect   = None

        self._f_countdown = _font(96, bold=True)

    # ------------------------------------------------------------------
    def _update_speed(self):
        self._ms_per_eighth = 30000.0 / self._bpm

    @property
    def _current_chord(self) -> str:
        return self._chords[self._chord_idx % len(self._chords)]

    @property
    def _current_role(self) -> str:
        return self._pattern[self._beat_idx % self._n_beats]

    def _advance_beat(self):
        self._beat_idx += 1
        if self._beat_idx >= self._n_beats:
            self._beat_idx = 0
            self._bars_on_chord += 1
            if self._bars_on_chord >= self._BARS_PER_CHORD:
                self._bars_on_chord = 0
                self._chord_idx = (self._chord_idx + 1) % len(self._chords)
            # Metronome click
            accent = (self._beat_idx == 0)
            self.app.audio.click(accent)
        self._play_guide_beat()

    # ------------------------------------------------------------------
    def handle_event(self, event):
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            mx, my = event.pos
            if self._back_rect and self._back_rect.collidepoint(mx, my):
                self._reset(); self.app.pop(); return
            if self._fav_rect and self._fav_rect.collidepoint(mx, my):
                self._toggle_fav(); return
            if self._reset_rect and self._reset_rect.collidepoint(mx, my):
                self._reset()
            if self._start_rect and self._start_rect.collidepoint(mx, my):
                self._toggle()
            if self._delay_rect and self._delay_rect.collidepoint(mx, my):
                self._reset(countdown=5_000)
            if self._minus_rect and self._minus_rect.collidepoint(mx, my):
                self._bpm = max(MIN_BPM, self._bpm - 5); self._update_speed()
            if self._plus_rect and self._plus_rect.collidepoint(mx, my):
                self._bpm = min(MAX_BPM, self._bpm + 5); self._update_speed()

        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_SPACE:
                self._toggle()
            elif event.key == pygame.K_r:
                self._reset()
            elif event.key == pygame.K_LEFT:
                self._bpm = max(MIN_BPM, self._bpm - 5); self._update_speed()
            elif event.key == pygame.K_RIGHT:
                self._bpm = min(MAX_BPM, self._bpm + 5); self._update_speed()
            elif event.key == pygame.K_g:
                self._guide_enabled = not self._guide_enabled
                if not self._guide_enabled:
                    self._stop_guide_audio()

    def _reset(self, countdown=0):
        self._stop_guide_audio()
        self._running        = False
        self._countdown_ms   = countdown
        self._eighth_accum   = 0.0
        self._beat_idx       = 0
        self._chord_idx      = 0
        self._bars_on_chord  = 0
        self._feedback_msg   = ''
        self._feedback_timer = 0
        self._guide_elapsed_ms = 0.0

    def _stop_guide_audio(self):
        for midi in list(self._guide_active):
            self.app.audio.noteoff(AudioPlayer.CH_GUIDE, midi)
        self._guide_active.clear()

    def _play_guide_beat(self):
        """Sound the guide note(s) for the current beat."""
        if not self._guide_enabled:
            return
        chord_name = self._current_chord
        role       = self._current_role
        # Find the BASS_CHORDS entry whose name matches
        chord_info = next((c for c in BASS_CHORDS.values() if c['name'] == chord_name), None)
        if chord_info is None:
            return
        root, *tones = chord_info['notes']
        note_duration_ms = self._ms_per_eighth * 1.5   # play for 1.5 eighths
        ch = AudioPlayer.CH_GUIDE
        if role == 'B':
            midi_notes = [root]
        else:
            midi_notes = [root] + tones
        # Stop any still-ringing guide notes first
        self._stop_guide_audio()
        for m in midi_notes:
            self.app.audio.noteon(ch, m, 60)
            self._guide_active[m] = self._guide_elapsed_ms + note_duration_ms

    def _toggle_fav(self):
        xref = self._tune.x_ref
        if self.app.favorites.get(xref) == self._setting_idx:
            del self.app.favorites[xref]
        else:
            self.app.favorites[xref] = self._setting_idx
        self.app.save_favorites()

    def _toggle(self):
        if self._countdown_ms > 0:
            self._countdown_ms = 0          # cancel countdown
        else:
            self._running = not self._running
            if self._running:
                self._eighth_accum  = 0.0
                self._beat_idx      = 0
                self._bars_on_chord = 0

    def handle_midi(self, me: dict):
        if not me['is_on']:
            return
        ch = me['channel']
        # Bass root note is on channel index 1 (MIDI ch 2)
        if ch == 1:
            root = _BASS_NOTE_TO_ROOT.get(me['note'])
            chord_info = BASS_CHORDS.get(root) if root is not None else None
            if chord_info:
                pressed = chord_info['name']
                self._last_chord_pressed = pressed
                expected = self._current_chord
                role     = self._current_role
                if pressed == expected:
                    if role == 'B':
                        self._feedback_msg = f'✓  {pressed}  — on time!'
                        self._feedback_col = CORRECT_COL
                    else:
                        self._feedback_msg = f'✓  {pressed}  — correct chord'
                        self._feedback_col = CORRECT_COL
                else:
                    self._feedback_msg = f'✗  {pressed}  — expected {expected}'
                    self._feedback_col = WRONG_COL
                self._feedback_timer = 800

    def update(self, dt_ms):
        if self._feedback_timer > 0:
            self._feedback_timer = max(0, self._feedback_timer - dt_ms)

        if self._countdown_ms > 0:
            self._countdown_ms = max(0, self._countdown_ms - dt_ms)
            if self._countdown_ms == 0:
                self._running      = True
                self._eighth_accum = 0.0
                self._beat_idx     = 0
            return

        if not self._running:
            return

        self._guide_elapsed_ms += dt_ms
        # Stop guide notes whose duration has expired
        for midi in [m for m, end in self._guide_active.items()
                     if self._guide_elapsed_ms >= end]:
            self.app.audio.noteoff(AudioPlayer.CH_GUIDE, midi)
            del self._guide_active[midi]

        self._eighth_accum += dt_ms
        while self._eighth_accum >= self._ms_per_eighth:
            self._eighth_accum -= self._ms_per_eighth
            self._advance_beat()

    # ------------------------------------------------------------------
    def draw(self, surf):
        self._back_rect = self._back_button(surf, self._f_sm)

        # Header
        draw_text(surf, self._tune.title, self._f_hd, ACCENT,
                  WIN_W // 2, 32, 'center')
        draw_text(surf,
                  f"Key: {self._setting.key}  |  {self._tune.display_rhythm}  |  Meter: {self._setting.meter}",
                  self._f_sm, DIM, WIN_W // 2, 60, 'center')

        # Favourite star (top-right)
        mx, my = pygame.mouse.get_pos()
        is_fav = self.app.favorites.get(self._tune.x_ref) == self._setting_idx
        self._fav_rect = pygame.Rect(WIN_W - 48, 10, 38, 38)
        star_col = (255, 215, 0) if is_fav else DIM
        draw_text(surf, '★', self._f_star, star_col,
                  self._fav_rect.centerx, self._fav_rect.centery)

        # BPM
        self._minus_rect, self._plus_rect = self._bpm_controls(
            surf, self._f_sm, self._bpm, WIN_W // 2, 88)

        # Button row: [Reset]  [Start/Stop]  [▶ +5s]
        mx, my = pygame.mouse.get_pos()
        self._reset_rect = pygame.Rect(WIN_W // 2 - 187, 108, 100, 40)
        self._start_rect = pygame.Rect(WIN_W // 2 -  70, 108, 140, 40)
        self._delay_rect = pygame.Rect(WIN_W // 2 +  82, 108, 120, 40)

        draw_button(surf, self._reset_rect, '↺ Reset', self._f_sm,
                    self._reset_rect.collidepoint(mx, my))
        if self._countdown_ms > 0:
            secs  = (self._countdown_ms + 999) // 1000
            label = f'Cancel ({secs})'
        elif self._running:
            label = '⏹ Stop'
        else:
            label = '▶ Start'
        draw_button(surf, self._start_rect, label, self._f,
                    self._start_rect.collidepoint(mx, my),
                    self._running or self._countdown_ms > 0)
        draw_button(surf, self._delay_rect, '▶ +5s', self._f_sm,
                    self._delay_rect.collidepoint(mx, my))

        # Available chords hint
        hint = 'Chords for this key:  ' + '   '.join(self._chords)
        draw_text(surf, hint, self._f_sm, DIM, WIN_W // 2, 162, 'center')

        # ---- Big chord display ----
        chord = self._current_chord
        # Flash white on bass beat
        col = WHITE if (self._running and self._current_role == 'B') else ACCENT
        draw_text(surf, chord, self._f_chord, col, WIN_W // 2, 310, 'center')

        # Role label
        role_lbl = {'B': 'BASS', 'C': 'CHORD', '.': ''}
        role_col  = {'B': BASS_COL, 'C': CHORD_COL, '.': DIM}
        rl = role_lbl.get(self._current_role, '')
        rc = role_col.get(self._current_role, DIM)
        if rl:
            draw_text(surf, rl, self._f, rc, WIN_W // 2, 405, 'center')

        # ---- Beat grid ----
        n  = self._n_beats
        bw = min(60, (WIN_W - 80) // n)
        bx0 = WIN_W // 2 - n * bw // 2
        grid_y = 470

        for bi, role in enumerate(self._pattern):
            bx  = bx0 + bi * bw
            cy  = grid_y + 20
            cur = self._running and (bi == self._beat_idx)

            if role == 'B':
                base_col = BASS_COL
                radius   = 18
            elif role == 'C':
                base_col = CHORD_COL
                radius   = 14
            else:
                base_col = (55, 55, 75)
                radius   = 6

            draw_col = WHITE if cur else base_col
            pygame.draw.circle(surf, draw_col, (bx + bw // 2, cy), radius)
            if role in ('B', 'C') and radius > 8:
                draw_text(surf, role, self._f_sm, BLACK,
                          bx + bw // 2, cy, 'center')

        # Beat labels below
        draw_text(surf, 'B = bass note     C = chord', self._f_sm, DIM,
                  WIN_W // 2, grid_y + 52, 'center')

        # Upcoming chord
        next_idx  = (self._chord_idx + 1) % len(self._chords)
        bars_left = self._BARS_PER_CHORD - self._bars_on_chord
        draw_text(surf,
                  f"Next: {self._chords[next_idx]}  (after {bars_left} bar{'s' if bars_left!=1 else ''})",
                  self._f_sm, DIM, WIN_W // 2, grid_y + 78, 'center')

        # Feedback
        if self._feedback_timer > 0:
            draw_text(surf, self._feedback_msg, self._f, self._feedback_col,
                      WIN_W // 2, WIN_H - 48, 'center')

        # Countdown overlay
        if self._countdown_ms > 0:
            secs = (self._countdown_ms + 999) // 1000
            overlay = pygame.Surface((WIN_W, WIN_H), pygame.SRCALPHA)
            overlay.fill((0, 0, 0, 140))
            surf.blit(overlay, (0, 0))
            draw_text(surf, str(secs), self._f_countdown, WHITE,
                      WIN_W // 2, WIN_H // 2, 'center')
            draw_text(surf, 'SPACE or click Start to cancel',
                      self._f_sm, DIM, WIN_W // 2, WIN_H // 2 + 80, 'center')

        # Guide indicator
        guide_lbl = 'Guide: ON' if self._guide_enabled else 'Guide: OFF'
        guide_col = CORRECT_COL if self._guide_enabled else DIM
        draw_text(surf, guide_lbl, self._f_sm, guide_col, WIN_W - 14, WIN_H - 18, 'right')

        # Help
        draw_text(surf, 'SPACE = start/stop  |  R = reset  |  ← → = BPM  |  G = guide',
                  self._f_sm, DIM, WIN_W // 2, WIN_H - 18, 'center')


# ---------------------------------------------------------------------------
# Combined mode placeholder
# ---------------------------------------------------------------------------

class CombinedPlaceholder(Screen):
    def __init__(self, app):
        super().__init__(app)
        self._f_hd = _font(40, bold=True)
        self._f    = _font(22)
        self._f_sm = _font(17)

    def handle_event(self, event):
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if self._back_rect.collidepoint(event.pos):
                self.app.pop()

    def draw(self, surf):
        self._back_rect = self._back_button(surf, self._f_sm)
        draw_text(surf, 'Combined Mode', self._f_hd, ACCENT,
                  WIN_W // 2, WIN_H // 2 - 60, 'center')
        draw_text(surf,
                  'Coming soon — practice treble and bass together.',
                  self._f, DIM, WIN_W // 2, WIN_H // 2, 'center')
        draw_text(surf,
                  'Master Play Along and Bass Tutor individually first.',
                  self._f, DIM, WIN_W // 2, WIN_H // 2 + 40, 'center')


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == '__main__':
    app = App()
    app.run()
