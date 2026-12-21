# XR18 parameter catalog: format

The catalog is a machine-readable description of every OSC address of a Behringer XR18 (firmware 1.26; the other X-Air consoles are derived from it, see [MODELS.md](MODELS.md)): type, range, scale,
enumerations and factory value. It ships inside the `xair-simulator` package as `xairsim/data/xr18-catalog.yaml`
(`xairsim.data_path()` returns its location, `xairsim.Catalog.load()` parses it) and lives in the repository at
`src/xairsim/data/xr18-catalog.yaml`. It is generated; never edit it by hand (see [Editing the sources](#editing-the-sources)).

How trustworthy each entry is: [CATALOG-VERIFICATION.md](CATALOG-VERIFICATION.md). Behaviour that is not a parameter value
(node queries, pushes, meters): [PROTOCOL.md](PROTOCOL.md).

## Top-level keys

| Key | Content |
| --- | --- |
| `meta` | `model` XR18, `firmware_target` 1.26, `osc_port` 10024, `param_count`; in a derived catalog (`Catalog.export()`) also `reference_model` XR18 and `derived: true` |
| `enums` | name -> list of labels; the OSC int is the index in the list (`offon: [OFF, ON]`). An int outside the list is clamped to the nearest label. The labels are the text that X-Air Edit writes in scene files, except `color`, which scene files carry as the integer 0..15 (its labels are only names). `fxtype` holds the 61 effect codes (`fx_types[].code`) and `p16src` the 56 sources of the P16 outputs |
| `scales` | definition of the `fader` law (piecewise linear segments) |
| `fx_types` | the 61 effect types: `id`, `code`, `title` (X-Air Edit name), `tags` (OSC type of each *used* parameter `/fx/N/par/01..`, one character each; its length is the number of used parameters, 5..64; the remaining slots are unused), `defaults` (one value per used parameter), `params` (one entry per used slot, in order, with `name`, `scale` or `enum`, `steps` (floats: the grid of the parameter, as in a `params` entry), `units`, `notes`, `status: unused` for a slot without function, `verify: true` where the scale or enum is still unknown) |
| `commands` | protocol messages that are not parameters (`/xinfo`, `/xremotenfb`, `/batchsubscribe` ...) |
| `candidates` | addresses the console does not have (probed, or ruled out on a real console); never part of `params` |
| `params` | one entry per OSC address (3620 expanded paths, sorted) |

## A `params` entry

| Field | Meaning |
| --- | --- |
| `path` | full OSC address, fully expanded (`/ch/01/mix/fader`) |
| `type` | OSC type tag: `i` int32, `f` float32, `s` string, `x` untyped |
| `access` | `rw` read/write, `ro` read-only (console-owned), `wo` write-only (actions; a query is never answered) |
| `scale` | floats only: `{kind, min, max}`; the wire value is always 0..1. `lin`: `v = min + f*(max-min)`; `log`: `v = min * (max/min)^f`; `fader`: piecewise dB law of `scales.fader`; f=0 is -inf, f=0.75 is 0 dB, f=1 is +10 dB |
| `steps` | floats only, when known: the console keeps the value on a grid of this many steps, `k / (steps - 1)`, and rounds what it is given to the nearest one (fader 1024, send level 161, EQ frequency 201 ...). Absent = not measured; the value is kept as sent |
| `maxlen` | strings only, when known: the longest value the console keeps; a longer string is truncated to it (strip names 16, console name 24, snapshot name 31 ...) |
| `enum` | ints: name of the label list in `enums` |
| `range` | ints without enum: inclusive `[lo, hi]` |
| `bitmask` | ints that are bitmasks: width in bits |
| `units`, `desc` | engineering unit, human description |
| `default` | factory value (after "Reset all parameters"), when known; absent = unknown. A float NaN marks an unused FX parameter slot |
| `source` | `hw` seen on a real XR18 fw 1.26, `doc` only from the public X-Air OSC document, `inferred` guessed |
| `verify` | `true` = something about the entry (limits, scale endpoints, meaning) is still unconfirmed |
| `status` | `unused` = the address answers but the XR18 has no function behind it (left over from other consoles); absent = a normal parameter |
| `notes` | free text: defects of the public document, assumptions |

An observed value proves existence, OSC type and that the value lies inside the declared limits. It cannot prove scale
endpoints: floats travel normalized, so only the X-Air Edit display (dB, Hz) reveals them.

## Conventions

* Channels `/ch/01..16` are zero padded; buses `/bus/1..6` and returns `/rtn/1..4` are not; the aux return is `/rtn/aux`.
* Sends `/ch/NN/mix/MM`, MM = 01..10 (07-10 are the FX buses); pan exists only on sends 01, 03, 05.
* GEQ leaves (`/lr/geq`, `/bus/N/geq`) are named by frequency (`20`, `31.5`, `1k`, `1k25` ...), not by index.
* `/fx/N/par/01..64`: how many exist and their OSC type depend on the slot's effect type (`fx_types[].tags`); unused
  slots read as NaN floats and writes to them are ignored. The *name* of an FX parameter ("Decay", "Pre-delay") is not
  available over OSC; it is a client-side label, kept in `fx_types[].params` together with the scale (float 0..1 -> value)
  or the enumeration of that slot. Every type has its list; the scales and ranges come from the manufacturer's public effect descriptions and are not all confirmed on
  a console (`verify: true`, see [CATALOG-VERIFICATION.md](CATALOG-VERIFICATION.md)).
* Node queries (a bare group path returns every value of the group in one message) are not in the catalog. Their argument
  layouts are in `src/xairsim/data/nodes.yaml` (see [PROTOCOL.md](PROTOCOL.md)), meter streams in `data/meters.yaml`, and the
  rules that turn the catalog defaults into the factory state in `data/factory.yaml`.

## Files of the repository

| File | Role |
| --- | --- |
| `catalog/src/*.yaml` | hand-written, templated sources (`common`, `strips`, `system`, `fx`) |
| `catalog/src/fx_params.yaml` | FX parameter names, scales, enumerations and units per effect type (becomes `fx_types[].params`) |
| `catalog/defaults.yaml` | factory value of every known parameter (path -> value); identifying data is replaced by neutral values |
| `src/xairsim/data/xr18-catalog.yaml` | the generated catalog (committed and shipped) |
| `tools/build_catalog.py` | sources + defaults -> generated catalog (`--check` fails if it is stale) |
| `tools/verify_catalog.py` | consistency check of the catalog against observed values; writes CATALOG-VERIFICATION.md |

## Editing the sources

Shorthand keys are documented at the top of `catalog/src/common.yaml`: `p` path, `t` type, `s` scale, `e` enum, `r` range,
`b` bitmask, `q` steps, `l` maximum string length, `u` units, `d` description, `a` access, `v` verify, `n` notes, `src`, `st` status. Repeated areas (dyn, eq, sends ...) are
`blocks` applied with `uses` (`at` + `noun` + optional `skip`); one-off parameters go in `params`; `candidates` are
existence probes; `commands` are protocol messages. Anything unconfirmed carries `v: true` and/or `src: inferred`.

After any edit:

```
python tools/build_catalog.py
python tools/verify_catalog.py --markdown > docs/CATALOG-VERIFICATION.md
python -m pytest
```

Captures and dumps taken from a physical console are never committed (see `.gitignore`). `tools/merge_probe.py DUMP
--adopt` turns a dump into a scrubbed `catalog/defaults.yaml`.
