# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.1.6]

### Added
- XR12, XR16, MR12: the USB stick recorder/player works, with a demo stick: browsing folders, play, pause, wind, record, play folder, running times. What the console changes by itself is now pushed to the clients. See docs/PROTOCOL.md section 8.
- XR12, XR16, MR12: the entry nodes `/-stat/usb/001..200` (type, name) are answered.
- Added debug logs for simulator responses

### Fixed
- XR12, XR16, MR12: `/headamp/17..24` are the gains of the line inputs and `/routing/usb/01..02` the sources of the recorder; they are no longer marked unused.
- FX enumeration labels as X-Air Edit writes them in its files (indexes unchanged): `ULC`/`ULC2` ratio `ALL` (was `LIMIT`), `CMB`/`CMB2` band solo `OFF Bd1..Bd5` (was `OFF LOW LO-MID MID HI-MID HIGH`), `DES` mode `ST MS` (new enum `des_mode`; was `ST M/S`), `DIMC` mode `M ST` (was `MONO ST`).

## [0.1.5]

### Added
- FX parameters are kept on the grid of the effect type that is selected: a float written to `/fx/N/par/NN` is rounded to the nearest of `steps` points (`k / (steps - 1)`), and the rounded value is answered, echoed and stored. The grid of every float parameter of the 61 effect types is in the catalog as `fx_types[].params[].steps`.
- Strings are cut to the console's maximum length: console name 24, snapshot names 31, snapshot scope 59, access point key 13, infrastructure key 64, SSIDs 32, `/-action/setclock` 14, recorder file name and USB path 256, USB entry name 128 (strip names were already limited to 16). New catalog field `maxlen`. Only the 16 of the strip names was measured; the others come from a third-party parameter list.
- `/-stat/keysolo` has an enumeration (`OFF G01..G16 D01..D16 DB1..DB6 DLR`).

### Fixed
- Gated reverb (`GATE`) decay is a linear scale (140..1000 ms, factory 312 ms), not logarithmic.
- Combinator (`CMB`, `CMB2`) "sbc speed" ranges from 1 to 10 (factory 5), not 0 to 10.
- `/-stat/netmode` is labelled `LAN IS AP` (the network in use); `/-prefs/lan/mode` keeps `STATIC DHCP DHCPS`.
- `/-stat/solosw/22..39` are the solo switches of the USB returns 1-18 (before their routing to any strip) and are no longer marked unused; they are unused on the consoles without a USB audio interface (XR16, XR12, MR12).
- Documentation: `/-stat/solosw/18..21` are the FX returns and `46..49` the FX sends.

## [0.1.4]

### Changed
- Floats are kept on the console's own grid: a write is rounded to the nearest step and the rounded value is answered, echoed and stored (fader 1024 steps, send level 161, EQ frequency 201 / gain 121 / Q 72, graphic EQ bands 61, low cut 101, channel trim and preamp gain 145, aux input gain 65, gate and compressor parameters, automix weight, dim attenuation, headphone level 161 and source trim 73, and RTA decay). The catalog says which: new field `steps` on those parameters.
- Colour labels are now `OFF RD GN YE BL MG CY WH OFFi RDi GNi YEi BLi MGi CYi WHi` (indexes unchanged; was `BK ... GR`).
- Routing source labels are the ones the console writes in scene files: `Fx1L..Fx4R` (was `Fx1RtnL..`), `Send1..Send4` (was `Fx1Send..`), `L R` (was `MainL MainR`); the aux input in `insrc` is `L R`.
- FX enumeration labels follow the scene text: delay mode `ST X M`, DIMC mode `MONO ST`, filter poles `2POL 4POL`, rotary run/stop is `RUN STOP`.
- `/fx/N/type` has an enumeration `fxtype` with the 61 effect codes (limits unchanged, 0..60).

### Fixed
- `/routing/p16/NN/src` and `/routing/aux/NN/src` accept 0..55: after the 38 routing sources they select the mono USB returns `U01..U18` (38..55); higher values are clamped to 55. Catalog enum `p16src`. The USB outputs keep 0..37 (enum `routingsrc`).
- Switching a mute group (`/config/mute/1..4`) with hard mute on (`/-prefs/hardmute`) no longer changes or pushes `mix/on` of the member strips: the console mutes them internally and does not report them (assumption: their `mix/on` stays as it was).

## [0.1.3]

### Fixed
- `/lr/insert/sel` is `0` (Off) or `1..4` (FX 1..4, stereo effects only), not the 0..8 channel/bus insert slot list.
- Switching a bus link (`/config/buslink/N-M`) on copies every existing channel/return send (level, group switch, tap) of the odd bus onto the even bus, and pushes the changes.
- The tap of a channel/return send to a bus of a linked pair is mirrored on the partner bus send, like level and group switch (assumption: not gated by `/config/linkcfg`).

## [0.1.2]

### Added
- `tools/scope_probe.py timing`: recalls a scene over another on a console (or the simulator) and records when each group (channel, aux, LR, bus, ...) and each fader is pushed, to measure how a console paces a snapshot recall.

### Fixed
- `/-stat/solosw/51..54` are the solo switches of DCA 1-4 (they were catalogued as unused).
- Strip names (`.../config/name`) are truncated to 16 characters, and the truncated value is stored and returned, as on a console.
- Switching a mute group (`/config/mute/1..4`) mutes or unmutes every strip assigned to it (`grp/mute` bit) via `mix/on`, and pushes the changes; strips muted by hand keep following only when the group changes.
- A change of the level or group switch of a channel/return send to a bus of a linked pair (`/config/buslink/N-M`) is copied to the partner bus send, together with the channel-link mirroring (assumption: not gated by `/config/linkcfg`).

## [0.1.1]

### Fixed
- `/-action/initall` ("Reset all parameters") no longer clears the snapshot library: the snapshot names, scopes and indexes (`/-snap*`, `/-snapstore*`) are kept, as on a real console.

## [0.1.0]

First public release.

### Added
- Simulator of the X-Air consoles speaking the X-Air OSC protocol over UDP, usable with X-Air Edit: node queries, `/xremote` and
  `/xremotenfb` clients, stereo links of channels and buses, 61 effect types, snapshots with scope, meter streams, "Reset all
  parameters". The XR18 (firmware 1.26) is the measured reference.
- The whole X-Air family: `--model XR18|X18|MR18|XR16|XR12|MR12` (default XR18), `--list-models`, `--export-catalog FILE`,
  `Catalog.load(model=...)`. The other models are derived from the XR18 (they share its whole address tree, as the consoles share one DSP) and every assumption is documented in `docs/MODELS.md`. The XR12, XR16 and MR12 have a
  USB host port, so their USB stick recorder leaves (`/-stat/tape/*`, `/-stat/usb*`) are answered as real. The nodes `/-stat`, `/-stat/tape` and `/-stat/usb` are answered on every model.
- `xairsim` command and `xairsim` Python library (OSC codec, catalog, state, server).
- Parameter catalog of 3620 OSC addresses, shipped inside the package, with the parameter list (name, scale or enumeration,
  units) of all 61 effect types as `fx_types[].params`, every parameter checked on a console.
- Persistent state: loaded at start and written on exit from `$XDG_STATE_HOME/xairsim/state-<model>.json` (one file per model; platform defaults on macOS and
  Windows) and automatically 5 s after changes; `--state`, `--no-load` (implies `--no-save`), `--no-save`, `--save-after N`, `--save-every N`;
  SIGINT/SIGTERM write the state, SIGHUP re-reads and applies it, SIGUSR1 writes it.
- Meter streams with named slots and the idle ranges of gain-reduction meters; debugging aids `--meter-random`, `--meter-range`,
  `--meter-jitter`, `--meter-seed`, `--meter-list` and run-time control with `/-sim/meter/{jitter,randomize,idle,list}`.
- Console tools in `tools/`: `xair_cmd.py` (get/set/watch), `probe.py`, `scope_probe.py`, `fx_defaults.py`, `merge_probe.py`, `meter_watch.py`.
- Snapshot scope: which parameters each of the 59 scope items recalls was measured on a console.
- Documentation: catalog format and reliability, protocol observations and assumptions, supported consoles.
