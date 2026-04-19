#!/usr/bin/env python3
"""
Irish Button Accordion MIDI core — B/C tuning system.

Treble: channel 1 (index 0)
Bass:   channel 2 (index 1)  — root note
        channel 3 (index 2)  — chord tone 1
        channel 5 (index 4)  — chord tone 2
        channel 10 (index 9) — bellows percussion, ignored
"""

import rtmidi
import fluidsynth
import time

SOUNDFONT    = '/usr/share/sounds/sf2/FluidR3_GM.sf2'
PORT_NAME    = 'IX10 MIDI 1'

GM_ACCORDION = 21
GM_BASS      = 32
GM_STRINGS   = 48

_NOTE_NAMES = ['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B']

def note_name(midi_num):
    octave = (midi_num // 12) - 1
    return f"{_NOTE_NAMES[midi_num % 12]}{octave}"


# ---------------------------------------------------------------------------
# Treble layout
# ---------------------------------------------------------------------------
TREBLE_NOTES = {
    # --- B row push ---
    47: [('B',  1, 'push')],
    51: [('B',  2, 'push')],
    54: [('B',  3, 'push')],
    59: [('B',  4, 'push'), ('C',  3, 'pull')],
    63: [('B',  5, 'push')],
    66: [('B',  6, 'push')],
    71: [('B',  7, 'push'), ('C',  7, 'pull')],
    75: [('B',  8, 'push')],
    78: [('B',  9, 'push')],
    83: [('B', 10, 'push'), ('C', 11, 'pull')],
    87: [('B', 11, 'push')],
    90: [('B', 12, 'push')],
    # --- B row pull ---
    52: [('B',  1, 'pull'), ('C',  2, 'push')],
    56: [('B',  2, 'pull')],
    58: [('B',  3, 'pull')],
    61: [('B',  4, 'pull')],
    64: [('B',  5, 'pull'), ('C',  5, 'push')],
    68: [('B',  6, 'pull')],
    70: [('B',  7, 'pull')],
    73: [('B',  8, 'pull')],
    76: [('B',  9, 'pull'), ('C',  8, 'push')],
    80: [('B', 10, 'pull')],
    82: [('B', 11, 'pull')],
    85: [('B', 12, 'pull')],
    # --- C row push ---
    48: [('C',  1, 'push')],
    55: [('C',  3, 'push')],
    60: [('C',  4, 'push')],
    67: [('C',  6, 'push')],
    72: [('C',  7, 'push')],
    79: [('C',  9, 'push')],
    84: [('C', 10, 'push')],
    88: [('C', 11, 'push')],
    # --- C row pull ---
    53: [('C',  1, 'pull')],
    57: [('C',  2, 'pull')],
    62: [('C',  4, 'pull')],
    65: [('C',  5, 'pull')],
    69: [('C',  6, 'pull')],
    74: [('C',  8, 'pull')],
    77: [('C',  9, 'pull')],
    81: [('C', 10, 'pull')],
}

# ---------------------------------------------------------------------------
# Bass layout
# ---------------------------------------------------------------------------
BASS_CHORDS = {
    36: {'name': 'C', 'notes': (36, 40, 43)},
    38: {'name': 'D', 'notes': (38, 42, 45)},
    40: {'name': 'E', 'notes': (40, 44, 47)},
    41: {'name': 'F', 'notes': (41, 45, 48)},
    43: {'name': 'G', 'notes': (43, 47, 50)},
    45: {'name': 'A', 'notes': (45, 49, 52)},
}

_BASS_NOTE_TO_ROOT = {
    note: root
    for root, chord in BASS_CHORDS.items()
    for note in chord['notes']
}


# ---------------------------------------------------------------------------
# Audio
# ---------------------------------------------------------------------------
class AudioPlayer:
    CH_TREBLE = 0
    CH_BASS   = 1
    CH_CHORD1 = 2
    CH_CHORD2 = 4
    CH_GUIDE  = 5   # guide melody playback in Play Along mode

    def __init__(self, soundfont=SOUNDFONT):
        self.fs = fluidsynth.Synth()
        self.fs.start(driver='pulseaudio')
        self.sfid = self.fs.sfload(soundfont)
        if self.sfid == -1:
            raise RuntimeError(f"Could not load soundfont: {soundfont}")
        self.fs.program_select(self.CH_TREBLE, self.sfid, 0, GM_ACCORDION)
        self.fs.program_select(self.CH_BASS,   self.sfid, 0, GM_ACCORDION)
        self.fs.program_select(self.CH_CHORD1, self.sfid, 0, GM_ACCORDION)
        self.fs.program_select(self.CH_CHORD2, self.sfid, 0, GM_ACCORDION)
        self.fs.program_select(self.CH_GUIDE,  self.sfid, 0, GM_ACCORDION)

    def noteon(self, channel, note, velocity):
        self.fs.noteon(channel, note, velocity)

    def noteoff(self, channel, note):
        self.fs.noteoff(channel, note)

    def click(self, accent=False):
        """Play a metronome click on the drum channel."""
        note = 76 if accent else 77   # GM: high wood block / low wood block
        self.fs.noteon(9, note, 100 if accent else 70)

    def close(self):
        self.fs.delete()


# ---------------------------------------------------------------------------
# MIDI listener (standalone use or with app event queue)
# ---------------------------------------------------------------------------
class AccordionListener:
    TREBLE_CHANNEL = 0
    IGNORE_CHANNEL = 9

    def __init__(self, port_name=PORT_NAME, audio=None, soundfont=SOUNDFONT, event_queue=None):
        self.midi_in    = rtmidi.MidiIn()
        self._port_name = port_name
        self.audio      = audio if audio is not None else AudioPlayer(soundfont)
        self._queue     = event_queue   # optional queue.Queue for app integration

    def _find_port(self):
        for i, name in enumerate(self.midi_in.get_ports()):
            if self._port_name in name:
                return i
        return None

    def open(self):
        port = self._find_port()
        if port is None:
            raise RuntimeError(
                f"MIDI port '{self._port_name}' not found. "
                f"Available: {self.midi_in.get_ports()}"
            )
        self.midi_in.open_port(port)
        self.midi_in.set_callback(self._on_message)

    def is_port_available(self) -> bool:
        return self._find_port() is not None

    def reconnect(self) -> bool:
        """Close the old port, create a fresh MidiIn, and reopen. Returns True on success."""
        try:
            self.midi_in.close_port()
        except Exception:
            pass
        self.midi_in = rtmidi.MidiIn()
        port = self._find_port()
        if port is None:
            return False
        self.midi_in.open_port(port)
        self.midi_in.set_callback(self._on_message)
        return True

    def close(self):
        self.midi_in.close_port()

    def _on_message(self, message, data=None):
        msg, _ = message
        if len(msg) < 3:
            return

        status_byte = msg[0]
        channel  = status_byte & 0x0F
        msg_type = status_byte & 0xF0
        note     = msg[1]
        velocity = msg[2]

        if channel == self.IGNORE_CHANNEL:
            return

        is_on  = (msg_type == 0x90) and (velocity > 0)
        is_off = (msg_type == 0x80) or (msg_type == 0x90 and velocity == 0)

        if not (is_on or is_off):
            return

        # Audio playback
        if is_on:
            self.audio.noteon(channel, note, velocity)
        else:
            self.audio.noteoff(channel, note)

        # Push event to app queue if set
        if self._queue is not None:
            self._queue.put({
                'channel':  channel,
                'note':     note,
                'velocity': velocity,
                'is_on':    is_on,
            })

    # Standalone use
    def start(self):
        self.open()
        print(f"Listening on '{self._port_name}' — Ctrl+C to stop.\n")
        try:
            while True:
                time.sleep(0.1)
        except KeyboardInterrupt:
            print("\nStopped.")
        finally:
            self.close()


if __name__ == '__main__':
    AccordionListener().start()
