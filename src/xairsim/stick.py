"""USB stick recorder/player of the consoles with a USB host port (XR16, XR12, MR12).

No console with a stick was available: this behaves as X-Air Edit expects a console to (docs/PROTOCOL.md section 8).
The stick is a demo tree held in memory; recorded takes are added to it and are gone when the simulator ends.

The values live in the State. Every method returns the addresses the console changed by itself, in push order.
"""
from __future__ import annotations

import copy
import math

# A file is its length in seconds; a folder holds more of both.
DEMO_STICK = {
    "Recordings": {},
    "Walk-in music": {"Bossa.wav": 214, "Lounge.wav": 187, "Soul.wav": 242},
    "Click 120 BPM.wav": 90,
    "Intro.wav": 35,
    "Outro.wav": 48,
}
MAX_ENTRIES = 200                # /-stat/usb/001 .. 200
WIND = 10                        # seconds of tape wound per second
MAX_TIME = 35999                 # upper limit of etime and rtime
STATES = ("STOP", "PPAUSE", "PLAY", "RPAUSE", "REC", "FF", "REW")     # enum tapestate
SPEED = {"PLAY": 1, "REC": 1, "FF": WIND, "REW": -WIND}               # STOP and the pauses hold

STATE, FILE, ETIME, RTIME = (f"/-stat/tape/{n}" for n in ("state", "file", "etime", "rtime"))
PATH, COUNT, MOUNTED = "/-stat/usb/path", "/-stat/usb/count", "/-stat/usbmounted"


def parent(path: str) -> str:
    return path.rpartition("/")[0]


def base(path: str) -> str:
    return path.rpartition("/")[2]


def join(folder: str, name: str) -> str:
    """Folders are /Name, files at the top of the stick are bare (x.wav), below it /Name/x.wav."""
    return f"{folder}/{name}" if folder else name


class Stick:
    def __init__(self, state, clock, root: dict | None = None):
        self.state, self.clock = state, clock
        self.root = copy.deepcopy(DEMO_STICK if root is None else root)
        self.last = clock()
        self.position = 0.0          # elapsed seconds, with the fraction
        self.take: str | None = None # path of the take being recorded
        self.takes = 0
        self.changed: list[str] = []

    # ---- what happens to it
    def mount(self) -> None:
        """Put the stick in: at start and after /-action/initall. Nothing is returned to push (initall pushes what
        differs by itself); takes recorded earlier stay on the stick."""
        self.take, self.position, self.last = None, 0.0, self.clock()
        for path, value in ((MOUNTED, 1), (PATH, ""), (STATE, 0), (FILE, ""), (ETIME, 0), (RTIME, 0)):
            self.state.values[path] = value
        self._list()
        self.changed = []

    def wrote(self, path: str) -> list[str]:
        """A client wrote `path` (the value is already stored)."""
        if path == PATH:
            self._list()
        elif path == FILE:
            if self.take is None:
                self._rewind()
                if self._state() != "STOP" and self._length(self._text(FILE)) is None:
                    self._set_state("STOP")
            elif self._text(FILE) != self.take:      # writing the take's own name (X-Air Edit does on connect) is harmless
                self._halt()
        elif path == STATE:
            state = self._state()
            if state == "STOP":
                self._rewind()
            elif state == "REC":
                if self.take is None:
                    self._record()
            elif state != "RPAUSE":                  # play, pause or wind
                if self._length(self._text(FILE)) is None:
                    self._halt()
                else:
                    self._put(RTIME, self._remaining())
        return self._drain()

    def tick(self) -> list[str]:
        """Move the tape to the present."""
        now = self.clock()
        passed, self.last = now - self.last, now
        state = self._state()
        if state in SPEED:
            self.position = min(MAX_TIME, max(0.0, self.position + passed * SPEED[state]))
            elapsed = math.floor(self.position + 1e-6)
            if state == "REC":
                if self.take is not None:
                    self._put(ETIME, elapsed)
            else:
                length = self._length(self._text(FILE))
                if length is None:
                    self._halt()
                elif elapsed >= length:
                    self._end()
                else:
                    self._put(ETIME, elapsed)
                    self._put(RTIME, self._remaining())
        return self._drain()

    # ---- tape
    def _record(self) -> None:
        self.takes += 1
        self.take = join(self._text(PATH), f"Take {self.takes:02d}.wav")
        self.position = 0.0
        self._put(FILE, self.take)
        self._put(ETIME, 0)
        self._put(RTIME, -1)                         # recording, no dropouts

    def _rewind(self) -> None:
        """Back to the start of the chosen file; a take being recorded is ended and kept on the stick."""
        take, self.take = self.take, None
        elapsed = self.state.values[ETIME]
        if take is not None and elapsed > 0:
            folder = self._folder(parent(take))
            if folder is not None:
                folder[base(take)] = elapsed
                self._list()
        self.position = 0.0
        self._put(ETIME, 0)
        self._put(RTIME, self._length(self._text(FILE)) or 0)

    def _halt(self) -> None:
        self._set_state("STOP")
        self._rewind()

    def _end(self) -> None:
        """End of the file: with "play folder" on, the next file of the folder follows in the same state."""
        file = self._text(FILE)
        folder = self._folder(parent(file)) or {}
        files = [n for n in self._names(folder) if not isinstance(folder[n], dict)]
        after = files[files.index(base(file)) + 1:]
        if self.state.values["/-prefs/playnext"] and after:
            self.position = 0.0
            self._put(FILE, join(parent(file), after[0]))
            self._put(ETIME, 0)
            self._put(RTIME, self._remaining())
        else:
            self._halt()

    def _remaining(self) -> int:
        length = self._length(self._text(FILE)) or 0
        return max(0, length - math.floor(self.position + 1e-6))

    # ---- files
    def _folder(self, path: str) -> dict | None:
        at = self.root
        for name in filter(None, path.split("/")):
            at = at.get(name)
            if not isinstance(at, dict):
                return None
        return at

    def _length(self, file: str) -> int | None:
        folder = self._folder(parent(file))
        entry = folder.get(base(file)) if folder is not None else None
        return entry if isinstance(entry, int) else None

    @staticmethod
    def _names(folder: dict) -> list[str]:
        """Folders first, then files, each by name."""
        return sorted(folder, key=lambda n: (not isinstance(folder[n], dict), n.casefold()))

    def _list(self) -> None:
        """Fill in the entries of the folder on screen. Every entry is pushed, changed or not (the client may never
        have read the slot), and the count last, so that the names are there when it arrives."""
        folder = self._folder(self._text(PATH)) or {}
        names = self._names(folder)[:MAX_ENTRIES]
        for i, name in enumerate(names, 1):
            self._put(f"/-stat/usb/{i:03d}/name", name, always=True)
            self._put(f"/-stat/usb/{i:03d}/type", int(isinstance(folder[name], dict)), always=True)
        self._put(COUNT, len(names), always=True)

    # ---- values
    def _put(self, path: str, value, always: bool = False) -> None:
        if always or self.state.values[path] != value:
            self.state.values[path] = value
            self.changed.append(path)

    def _drain(self) -> list[str]:
        changed, self.changed = self.changed, []
        return changed

    def _text(self, path: str) -> str:
        return self.state.values[path]

    def _state(self) -> str:
        return STATES[self.state.values[STATE]]

    def _set_state(self, name: str) -> None:
        self._put(STATE, STATES.index(name))
