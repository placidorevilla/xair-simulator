"""Consoles of the X-Air family: how every model is derived from the measured XR18 catalog.

The XR18 is the only console that was measured. All models run the same DSP and expose the same address tree (X-Air
Edit queries, for instance, /ch/13.. on an XR12 and /headamp/09.. on an XR16, and only greys the features out), so
nothing is ever removed. For the others `derive()` applies one kind of rule to the XR18 catalog, driven by the facts in
data/models.yaml (all of it is documented in docs/MODELS.md):

* a function that needs hardware the console lacks (Ultranet, USB audio interface ...) keeps its
  leaves, so the address tree stays the one of the reference, but they are marked `status: unused`;
* the opposite case: the USB stick recorder/player (`/-stat/tape/*`, `/-stat/usb*`, `/-prefs/playnext`) is a leftover on
  the reference but real on the consoles with a USB host port, so there those leaves lose the `unused` mark.

Everything else (enum order, fader law, meter layout, snapshot scope, FX engines, factory values) is the XR18's.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import yaml

from . import _data

REFERENCE = "XR18"
_USB_RETURN = re.compile(r"^/(ch/\d+|rtn/(\d|aux))/(preamp/(rtnsw|rtntrim)|config/rtnsrc)$")
_USB_SOLO = re.compile(r"/-stat/solosw/(2[2-9]|3[0-9])")          # USB returns 1-18
_RECORDER_ROUTE = re.compile(r"/routing/usb/0[12]/(src|pos)")    # what a stick records, left and right
_LINE_GAIN = re.compile(r"/headamp/(1[7-9]|2[0-4])/gain")
_USB_STICK = re.compile(r"^(/-stat/(tape|usb)(/|$)|/-stat/usbmounted$|/-prefs/playnext$)")


@dataclass(frozen=True)
class Model:
    id: str
    label: str
    inputs: int
    preamps: int
    aux_outputs: int
    ultranet: bool
    usb_audio: bool              # USB audio interface; false = USB host port for a stick instead (never both)
    measured: bool

    @property
    def usb_host(self) -> bool:
        """USB host port (stick recorder/player): the opposite of the USB audio interface."""
        return not self.usb_audio

    @property
    def line_gain(self) -> bool:
        """Line inputs with a remote controlled gain (/headamp/17..24): every input that is not a preamp."""
        return self.preamps < self.inputs

    @property
    def name(self) -> str:
        """The model string answered to /xinfo and /info."""
        return self.id

    def unused_reason(self, path: str) -> str:
        """Why the leaf has no function on this console ('' = it has one)."""
        if not self.ultranet and path.startswith("/routing/p16/"):
            return f"the {self.id} has no Ultranet (P16) output"
        if self.usb_host and _RECORDER_ROUTE.fullmatch(path):
            return ""
        if not self.usb_audio and (path.startswith("/routing/usb/") or path == "/-prefs/usbifcmode" or _USB_RETURN.match(path)):
            return f"the {self.id} has no USB audio interface (stereo USB-stick recorder only)"
        if not self.usb_audio and _USB_SOLO.fullmatch(path):
            return f"the {self.id} has no USB audio interface (no USB returns to solo)"
        return ""


def load_all(path=None) -> dict[str, Model]:
    raw = yaml.safe_load(_data.read_text(_data.MODELS, path))
    return {k: Model(id=k, **v) for k, v in raw.items()}


def get(model: str | None = None, path=None) -> Model:
    models = load_all(path)
    key = (model or REFERENCE).upper()
    if key not in models:
        raise ValueError(f"unknown model {model!r}; known: {', '.join(models)}")
    return models[key]


def derive(data: dict, model: Model) -> dict:
    """The catalog of `model` made from the reference catalog `data` (a new dict; `data` is not changed)."""
    out = dict(data)
    params = []
    for p in data["params"]:
        if model.usb_host and p.get("status") == "unused" and _USB_STICK.match(p["path"]):
            p = {k: v for k, v in p.items() if k != "status"}                   # a real function on this console
            p["notes"] = (p["notes"] + " " if p.get("notes") else "") + f"Assumed present: the {model.id} has a USB host port (stick recorder/player)."
        if model.usb_host and _RECORDER_ROUTE.fullmatch(p["path"]):
            side, what = ("left" if "/01/" in p["path"] else "right"), ("source" if p["path"].endswith("src") else "tap")
            p = dict(p, desc=f"USB stick recorder {side} {what}")
            p.pop("notes", None)
        if model.line_gain and (hit := _LINE_GAIN.fullmatch(p["path"])):
            line = model.preamps + int(hit.group(1)) - 16
            p = {k: v for k, v in p.items() if k not in ("status", "notes")}
            p.update(desc=f"Line input {line} gain", steps=65,
                     notes=f"Assumed from what X-Air Edit does with an {model.id}; not measured on a console.")
        why = model.unused_reason(p["path"])
        if why and p.get("status") != "unused":
            p = dict(p, status="unused", notes=(p["notes"] + " " if p.get("notes") else "") + f"Assumed unused: {why}.")
        if "default" in p and isinstance(p["default"], str) and model.id != REFERENCE:
            p = dict(p, default=p["default"].replace(REFERENCE, model.id))      # /-prefs/name, access point SSID
        params.append(p)
    out["params"] = params
    out["meta"] = dict(data["meta"], model=model.id, reference_model=REFERENCE, derived=not model.measured,
                       param_count=len(params))
    return out
