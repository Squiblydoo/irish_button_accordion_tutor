# Irish Button Accordion Tutor

A desktop practice tool for the **B/C button accordion** (Irish traditional music).

It reads a tunebook in ABC notation, shows notes scrolling on a treble staff, coaches your bass/chord hand, and scores your MIDI input in real time.

Example of the UI
<img width="1012" height="732" alt="image" src="https://github.com/user-attachments/assets/1d36c516-df4a-41c7-bfad-e817dc120568" />

---

## Features

- **Play Along** — notes scroll on a treble staff; play your accordion over MIDI and the app marks hits and misses
- **Bass Tutor** — cycles through the chord pattern for the key (I–VII–IV for dorian, etc.) and scores your bass-hand presses
- **Guide audio** — plays the melody or chord pattern via FluidSynth so you can hear how it should sound (toggle with `G`)
- **Favorites** — star your preferred setting for any tune; stored in `~/.acc/favorites.json`
- **Import Tunebook** — load your ABC tunebook exported from [TheSession.org](https://thesession.org)

---

## Requirements

| Dependency | Notes |
|---|---|
| Python 3.10+ | |
| [pygame](https://pypi.org/project/pygame/) | `pip install pygame` |
| [python-rtmidi](https://pypi.org/project/python-rtmidi/) | `pip install python-rtmidi` |
| [pyfluidsynth](https://pypi.org/project/pyfluidsynth/) | `pip install pyfluidsynth` |
| FluidSynth (system) | e.g. `sudo apt install fluidsynth` |
| A GM SoundFont | e.g. `sudo apt install fluid-soundfont-gm` |
| tkinter (stdlib) | Usually pre-installed; `sudo apt install python3-tk` if missing |

### SoundFont path

The app looks for the SoundFont at:

```
/usr/share/sounds/sf2/FluidR3_GM.sf2
```

Edit the `SOUNDFONT` constant in `accordion.py` if yours is elsewhere.

### MIDI port

The app connects to the MIDI port named `IX10 MIDI 1` by default.  
Edit the `PORT_NAME` constant in `accordion.py` to match your device.  
The app reconnects automatically if the device is unplugged and reconnected.

---

## Tunebook

The tunebook is an ABC file exported from your TheSession.org account. It lives at `~/.acc/thesession.abc` (outside the repo) and is loaded automatically on startup.

**To get your tunebook:**

1. Log in to [TheSession.org](https://thesession.org)
2. Visit `https://thesession.org/members/<username>/tunebook/abc`
3. Save the file anywhere on your computer
4. Launch the app and click **Import Tunebook** on the main menu
5. Select the saved `.abc` file — the app copies it to `~/.acc/thesession.abc` and loads it immediately

Alternatively, copy the file manually:

```bash
mkdir -p ~/.acc
cp /path/to/your/tunebook.abc ~/.acc/thesession.abc
```

---

## Favorites

Favorites track which setting of each tune you prefer. They are stored in `~/.acc/favorites.json` and created automatically. You do not need to manage this file manually — the app writes it whenever you star a setting.

---

## Running

```bash
cd /path/to/acc
python3 app.py
```

---

## Controls

| Key / Action | Effect |
|---|---|
| `Space` | Start / Stop playback |
| `R` | Reset to beginning |
| `← →` | Decrease / Increase BPM by 5 |
| `G` | Toggle guide audio |
| `[ ]` | Decrease / Increase loop count (Play Along) |
| `▶ +5s` button | Start with a 5-second countdown |
| Click `★` | Toggle favorite on current setting |
| Right-click tune | Open setting selector (to change favorite) |

---

## License

MIT
