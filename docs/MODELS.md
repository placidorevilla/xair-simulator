# Consoles of the X-Air family

The simulator speaks for six consoles. Select one with `xairsim --model MODEL` (default `XR18`):

| Model | Console | Input channels | Mic preamps | Aux outputs | Ultranet | USB port |
| --- | --- | --- | --- | --- | --- | --- |
| `XR18` | Behringer X AIR XR18 | 16 | 16 | 6 | yes | 18x18 audio interface |
| `X18` | Behringer X AIR X18 | 16 | 16 | 6 | yes | 18x18 audio interface |
| `MR18` | Midas MR18 | 16 | 16 | 6 | yes | 18x18 audio interface |
| `XR16` | Behringer X AIR XR16 | 16 | 8 | 4 | no | host port (stick recorder/player) |
| `XR12` | Behringer X AIR XR12 | 12 | 4 | 2 | no | host port (stick recorder/player) |
| `MR12` | Midas MR12 | 12 | 4 | 2 | no | host port (stick recorder/player) |

All models have Wi-Fi. The USB port is either an audio interface or a host port for a stick, never both, so the model table
has a single `usb_audio` flag (the host port is its opposite).

`xairsim --list-models` prints the table, `xairsim --model XR12 --export-catalog xr12.yaml` writes the parameter catalog of one
model, and in Python `Catalog.load(model="XR12")` loads it. Each model keeps its own state file (`state-xr18.json`,
`state-xr12.json` and so on), so switching models never mixes states.

## What is measured and what is assumed

**Only the XR18 was measured** (a real console, firmware 1.26). Its catalog, node layouts, factory values, meter layout and
behaviour are the reference. **Every other model is derived from that reference** by the rules below. The inputs of the rules
(counts and hardware features) come from the public product specifications; everything else is an assumption, and no
console other than the XR18 has been checked. If you own one, see "Checking an assumption" at the end.

The six consoles are one product family with one firmware line and one OSC protocol, so the basic assumption is:

> **A1. All models share the engine and the address tree of the XR18.** The processing is the same on every model
> (4 FX returns, the aux return, 6 aux buses, main LR, 4 DCA groups, 4 mute groups, 4 FX engines with the same 61 effect types,
> 64 snapshots, the same 59 snapshot scope items, automix, RTA). Enumeration orders, scales, the fader law, factory values,
> the layout of node queries and of meter blobs are the XR18's.

The derivation only does one thing, and it removes nothing.

### Rule 1: every model answers the whole address tree

> **A1b. Nothing is removed.** The consoles run the same DSP and keep the same state; X-Air Edit only greys out what a model
> lacks. This was observed (XR12/XR16 sessions): the app queries `/ch/13`..`/ch/16` (with all their sub-nodes and the ten sends)
> on an XR12, `/headamp/09`..`/headamp/16` and `/routing/aux/05`, `/routing/aux/06` on an XR16, and so on, so the simulator
> answers every address of the XR18 on every model. Leaves of strips and outputs a console does not physically have are
> **not** marked unused either: they hold state that nothing can hear.

The counts in the table above (input channels, preamps, aux outputs) describe the hardware and are informational (printed by
`--list-models`); they do not change the address tree.

* **A2. Input channels.** The XR12 has 12 input channels (4 mic/line combo inputs, 8 line inputs), the others 16 (the XR16:
  8 mic/line plus 8 line). The aux input (`/rtn/aux`, 17/18 on the XR18) and the four FX returns exist on every model.
* **A3. Preamps.** Only the mic/line inputs have a remote controlled preamp, but `/headamp/01`..`/headamp/24` exist on every model.
  On the XR12, XR16 and MR12 the line inputs have a remote controlled gain (no phantom power) at `/headamp/17`..`/headamp/24`,
  -12..+20 dB: inputs 9-16 of the XR16, inputs 5-12 of the XR12 and MR12. Which headamp a strip uses follows its input source.
  Assumed from what X-Air Edit does; their 0.5 dB grid is that of the XR18's `/headamp/17`. Stereo links and snapshot scope
  still treat these addresses as on the XR18, which may differ on a console.
* **A4. Buses.** All models have the six aux buses of the XR18 (`/bus/1` .. `/bus/6`, bus links 1-2, 3-4, 5-6), although the
  XR12 and XR16 only have 2 and 4 physical aux outputs.
* **A5. Aux outputs.** `/routing/aux/01`..`06` exist on every model.
* **A6. Channel links.** `/config/chlink` has the 8 pairs of the XR18 on every model (and so does its node query).
* **A6b. Input source labels.** On the XR12, XR16 and MR12 (no aux input) X-Air Edit labels the input source entries 16 and 17
  "USB L" and "USB R" (the USB player takes the place of the aux input). Only the label differs; the values do not change.

### Rule 2: features without hardware are marked unused

The leaves stay (so the address tree of the console stays the one of the reference) with `status: unused` and a note in the
catalog, the same marker the XR18 catalog uses for leftovers of the X32.

| Feature | Marked unused on | Leaves |
| --- | --- | --- |
| Ultranet (P16) | `XR12`, `XR16`, `MR12` | `/routing/p16/**` |
| USB audio interface (no host port) | `XR12`, `XR16`, `MR12` | `/routing/usb/**` (except `01` and `02`: the sources of the stick recorder), `/-prefs/usbifcmode`, `rtnsw`, `rtntrim` and `config/rtnsrc` of the channels and the returns, `/-stat/solosw/22..39` (USB return solos) |
| USB stick recorder/player (USB host port) | `XR18`, `X18`, `MR18` | `/-stat/tape/**`, `/-stat/usb/**`, `/-stat/usbmounted`, `/-prefs/playnext` (on the XR12, XR16 and MR12 they are real, see A13) |

Assumptions behind it:

* **A7. Ultranet** is on the XR18, X18 and MR18; the XR12, XR16 and MR12 have no P16 connector.
* **A8. USB.** The X18 and XR18 (and, assumed, the MR18) have an 18x18 USB audio interface; the XR12 and XR16 only record and
  play stereo files on a USB stick (so no USB routing). The MR12 is assumed to be like the XR12.
* **A13. USB host port.** The XR12, XR16 and (assumed, like A8) the MR12 have a USB host port for a stick; the XR18, X18 and MR18
  have none (their USB port is the audio interface). The stick functions of the XR18 catalog (`/-stat/tape/*`, `/-stat/usb*`,
  `/-prefs/playnext`) are leftovers on the models without a host port and stay marked unused there, but they are real on the
  three models with one (not marked). The node queries `/-stat`, `/-stat/tape` and `/-stat/usb` are answered on every model, since a
  real XR18 (no stick) answers them: `/-stat` is `solo, keysolo, autosave, netmode, usbmounted`, `/-stat/tape` is `state, file,
  etime, rtime` and `/-stat/usb` is `path, count`. On the three models with a host port the simulator plays a recorder with a
  demo stick in ([PROTOCOL.md](PROTOCOL.md) section 8) and answers the entry nodes `/-stat/usb/NNN`; `/routing/usb/01` and
  `02` choose what the recorder records. The XR18, X18 and MR18 report STOP, no file and `/-stat/usbmounted` 0, and nothing
  plays or records.
* **A9. Wi-Fi.** Every model has Wi-Fi (the Midas ones included), so the access point and infrastructure leaves are real everywhere.
* **A10. Writes** to an unused leaf are accepted and stored like any other leaf: nothing in the simulator, or on the console as
  far as is known, depends on them.

### Identity

* **A11. Model string.** `/xinfo` and `/info` answer the key of the table (`XR12`, `X18`, `MR18` ...). Only `XR18` was seen on the
  wire. Firmware is `1.26` on every model and `/info` answers `V0.04`, as measured on the XR18.
* **A12. Defaults that carry the model name** follow it: the console name (`/-prefs/name`, factory value `XR12`) and the access
  point SSID (`XR12-00-00-00`); the simulator's own default name is `XR12-sim`.

### Not modelled per model

Meter blobs (same slot layout and length, meters of absent channels idle like any other), the snapshot scope items, the factory
snapshot library (empty), the effects (61 types on every model, XR18 names and defaults), the order of the `/-prefs` node.

## How to change an assumption

All facts are in `src/xairsim/data/models.yaml` (counts and feature flags) and the rules in
`xairsim/models.py` (`Model.unused_reason`). `tests/test_models.py` pins the table above. A new model
(for example a future console with a different strip count) is one new line in `models.yaml`.

## Checking an assumption

With a real console of another model on the network, `tools/probe.py --model XR12 --host <ip> dump` reads every address of the
derived catalog (add `--candidates` to also try the paths known to be absent) and compares nothing itself: the dump shows which
addresses the console really answers. Addresses of the derived catalog that the console does not answer, or answers that
the catalog does not list, are the corrections to make in `models.yaml` or `models.py`. `tools/probe.py --model XR12 nodeorder`
does the same for the node layouts (read-only unless `--write` is given, see its help). A capture of an X-Air Edit session
against the console shows the model string and any node query the simulator lacks.
