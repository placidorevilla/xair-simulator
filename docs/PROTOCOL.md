# XR18 OSC protocol notes

How a Behringer XR18 (firmware 1.26, UDP port 10024) and X-Air Edit talk to each other, as far as it matters for the
simulator. This goes beyond the public X-Air OSC document (see the references in the README): it was observed on a real
console while X-Air Edit was connected, and by reading every known address. Items marked **assumed** were not
observed and are what the simulator does in their place.

For the list of addresses and their types see [CATALOG-FORMAT.md](CATALOG-FORMAT.md).

## 1. Connecting

1. X-Air Edit discovers consoles by sending `/xinfo` (its first datagram is the bare 6-byte address, without NUL padding or
   type tag, so a decoder must accept unpadded strings). Reply: `/xinfo ,ssss <ip> <name> <model> <firmware>`, for example
   `192.168.1.50`, `XR18`, `XR18`, `1.26` (the second string is the console name, the third the model).
2. `/status` is answered with `,sss "active" <ip> <name>`; `/info` with `,ssss "V0.04" <name> <model> <firmware>`.
3. The client then sets some client-local values the console has to tolerate silently (`/-localprefs/...`,
   `/-action/setclock`).
4. It subscribes to meters (section 4) and registers for updates with **`/xremotenfb`** (the "no feedback" variant of
   `/xremote`), repeated every ~2 s for the whole session. The plain `/xremote` is not used by X-Air Edit.
5. It reads the full state with about 775 **node queries** (section 2) within a few seconds. Every query is answered with a
   message with the same address.
6. Replies are plain messages (no bundles); the largest datagram is a few hundred bytes.

## 2. Node queries

A query is a message without arguments. For a leaf (`/ch/01/mix/fader`) the answer carries one value. For a **node** (a
bare group path such as `/ch/01/config`) the answer carries *all* values of the group in one message, in a fixed order, with
mixed `i`, `f` and `s` arguments. X-Air Edit reads almost the whole console this way. The simulator takes the layouts from
`src/xairsim/data/nodes.yaml` (88 groups, 774 addresses). Highlights:

* send nodes `/ch/NN/mix/MM` are `level, grpon, tap` (plus `pan` only for sends 01, 03 and 05);
* `/ch/NN/dyn` has 14 arguments `on, mode, det, env, thr, ratio, knee, mgain, attack, hold, release, mix, keysrc, auto`;
* `/headamp/17..24` exist with one float (gain);
* `/-stat/solosw` has 54 integers; `/bus/N/geq` and `/lr/geq` have 31 floats (channels have no GEQ);
* `/-snap/NN` is `name, scope` (a 59 character string of `+` and `-`); `/-snap` is `name, index` plus three values with no
  leaf address;
* some node arguments have no leaf address of their own (for example the third integer of `/rtn/N/config`); the simulator
  keeps them opaque.

The `conf` field of `nodes.yaml` says how sure the order is: `verified` = proven by comparing against a full dump or by a
write probe (change one leaf, see which argument of the node moved), `prior` = assumed (none left), `partial` = FX parameters, whose types depend on the effect type. The order
is not always the alphabetical or documented one: `/-prefs` is `clockrate, ponmute, usbifcmode, midiconfig, name, playnext,
hardmute, dcamute`.

## 3. Echo and push behaviour

* A client that registered with `/xremotenfb` does **not** get the echo of its own sets (in the observed sessions
  practically never). It does get everything caused by other clients and the side effects of its own actions: a link change makes the
  console push the values it copied, a snapshot load pushes every changed leaf.
* Floats are kept on the console's own grid and the console rounds what it is given to the nearest step: faders 1024 steps
  (`k / 1023`; 0 dB reads back as 0.749756), send levels 161, pan 101, EQ frequency 201, gain 121, Q 72, low cut 101, gate and
  compressor times, thresholds and gain 101..161, and so on (catalog field `steps`). Writing 0.5 to a fader answers 0.500489.
* Plain `/xremote`: the sender is echoed like every other registered client (confirmed). A registration lasts about
  10-12 s without renewal; the X32 allows up to 4 clients.
* A value outside a parameter's limits is clamped to them: a float to 0..1, an enum to its last label (setting the tap of an FX
  send to GRP gives POST, because those sends have no GRP tap). A write of the wrong type is ignored, without an answer.
  A write to a **read-only** leaf (for example `/-stat/networks/01/ssid`) is answered with the written value and a later
  query returns it, but nothing else happens (the console overwrites it when it next changes the leaf; the simulator keeps it
  in memory, never in the state file). Writes to unknown addresses (**assumed**): ignored silently.
* `/-action/initall 1` (reset all parameters) pushes only the leaves whose value actually changes, then answers
  `/-action/initall 0` twice (the same happens when nothing changes), like a snapshot recall.
* **Snapshots.** Load: the console replies `/-snap/load 0`, then pushes each changed parameter to the client. Save: the
  client first sets `/-snap/name` and `/-snap/NN/scope`, then sends `/-snap/save NN`; the console answers with
  `/-snapstore/name`, `/-snapstore/NN/scope` (the saved scope, see below), later `/-snap/save 0`, `/-snap/NN/name`,
  `/-snap/index` and `/-snapstore/index`. Delete: `/-snap/delete 0`, `/-snap/NN/name ""`, `/-snapstore/NN/scope`, and
  `/-snap/NN/scope` back to all `+`.

### Snapshot scope

`/-snap/NN/scope` is a string of 59 characters, `+` (included) or `-`, that selects what the **next** save or load of that
slot handles. The items, in order:

| Items | Count | Content |
| --- | --- | --- |
| 1-21 | 21 | inputs: channels 01-16, aux return, FX returns 1-4 |
| 22-32 | 11 | buses 1-6, FX sends 1-4, main LR |
| 33-40 | 8 | global settings: DCA 1-4, FX slots 1-4 |
| 41-45 | 5 | parameter selection: Source, Input, Config, EQ, Dyn |
| 46-55 | 10 | parameter selection: sends to buses 1-6 and FX 1-4 |
| 56-57 | 2 | parameter selection: Fader/Pan, Mute |
| 58-59 | 2 | global settings: In/Out, Config |

`/-snapstore/NN/scope` is the scope that was **saved** with the snapshot (it is what the client shows), as 15 characters. Each
character is `0x40 + n`, `n` a 4-bit nibble (`@` = 0, `A` = 1, `G` = 7, `O` = 15); bit `k` of the scope (item `k+1`) is bit
`k % 4` of character `k // 4`, least significant first. Fifteen characters hold 60 bits, 59 are used, so a snapshot saved with
everything is `OOOOOOOOOOOOOOG`.

The simulator keeps both strings, stores the scope with the snapshot, and on a load applies only what both the saved scope and
the load scope include. Which parameters belong to each item was measured on a console: a channel, bus, return, send or main item selects the strip
(returns 1-4 are `Fx1`..`Fx4`, the stereo return `Aux`) and a parameter-selection item selects the kind of parameter, and a leaf is
recalled only when **both** are included. Source = input source (`config/insrc`, `config/rtnsrc`); Input = preamp (including
`preamp/rtnsw`), insert on/select and the headamp gain; Config = name, colour, automix, group assignments (`grp/dca`, `grp/mute`);
EQ = EQ and GEQ; Dyn = gate and compressor; Send1-6 / SendFx1-4 = the sends of the strip to that bus; Fader/Pan = `mix/fader`
and `mix/pan`; Mute = `mix/on` and the main assignment `mix/lr`. The aux input gain (`/headamp/17/gain`) follows Source instead
of Input. DCA and effect slot items cover everything of that DCA or slot, In/Out the whole of `/routing`, GlobalConfig the whole
of `/config`. Leaves of `/-prefs`, `/-stat` and `/-snap*` are never recalled. A console did not push the preamp gain of
channels 1-16 after a recall, so whether it recalls it at all is unknown; the simulator recalls it with Ch + Input.

## 4. Meters

`/batchsubscribe ,ssiii <alias> /meters/N a b factor` starts a stream. The console sends an OSC **blob** to the address
`<alias>` (for example `meters/1`, no leading slash) about every 50 ms. `/renew ,s <alias>` keeps it alive (X-Air Edit
sends it every ~2 s), `/unsubscribe ,s <alias>` stops it at once. X-Air Edit sends `b` equal to `a` and `factor` 1; apart from the strip id of meter 0 no effect of these values was seen. The older form
of the protocol description, `/meters ,s[i] /meters/N [strip]`, is accepted too and streams to the address given as
`id`; a subscription ends 5 s after the last `/batchsubscribe` or `/renew` (confirmed on a console for `/batchsubscribe`; the same is used here).

The blob is an `int32` little-endian count followed by `count` little-endian `int16` values in 1/256 dB (-32768 = -128 dB =
silence). A gain-reduction value is 0 when nothing is reduced and negative otherwise. The slots of every stream are listed,
with their status (`confirmed` on a real console, `unused` for what exists without function), in `src/xairsim/data/meters.yaml`:

| Id | Slots | Content |
| --- | --- | --- |
| 0 | 8 | one strip: pre l/r, gate GR, compressor GR, post l/r, gate key, compressor key |
| 1 | 40 | channels 1-16 pre, aux l/r, FX returns 1-4 l/r, buses 1-6, FX sends 1-4, main l/r, monitor l/r |
| 2 | 36 | inputs: 16 mic/line, aux l/r, 18 USB returns |
| 3 | 56 | FX engines, 14 slots each: input l/r, 10 internal (idle 0), output l/r |
| 4 | 100 | RTA bins |
| 5 | 44 | outputs after routing: aux 1-6, main l/r, P16 1-16, USB 1-18, headphones l/r |
| 6 | 39 | gate GR of channels 1-16 (0 to -60 dB), compressor GR of channels 1-16 and buses 1-6, main compressor GR (0 to -18 dB) |
| 7 | 16 | automixer gains, plain 1/256 dB like every other slot (0 to -12 dB, 0 = unity) |
| 8 | 4 | DCA groups |
| 9 | 4 | USB recorder: record l/r, play l/r (leftover: the XR18 has no USB port, the stream stays idle; status `unused`) |

**Meter 0 and the strip id.** The first integer of the subscription (`a`) selects the strip, counted from 0: channel 1 is 0,
channel 8 is 7. The slots of meter 0 then repeat what meters 1 and 6 show for that strip (pre level, gate GR, compressor GR);
this is confirmed for channels 1-16. The ids 16-31 follow the order aux, FX returns 1-4, buses 1-6, FX sends 1-4, main and are
confirmed (meter checks on a console).

**Meter 5 follows the routing.** Its slots measure what is sent to each physical output, so aux output 5 shows the main mix when
`/routing/aux/05/src` is 36 (main L), P16 output 5 shows what `/routing/p16/05/src` selects, and the same for USB. The
headphones show the monitor signal (the same as slots 38-39 of meter 1).

The simulator sends idle frames (silence, 0 dB for gain-reduction slots); `Meters.set` overrides single slots from Python.

### Meter debugging aids (simulator only)

To check that a meter display reads the right slot, every slot can idle at its own random level and move a little on every frame.
Command line (`xairsim --help`): `--meter-random` (random idle levels; level slots between `--meter-range LO HI` dB, default -90 -20; gain
reduction anywhere in its own range (gate 0 to -60 dB, compressor 0 to -18 dB) and automixer gain 0 to -12 dB; all rounded to 0.1 dB), `--meter-jitter DB` (up to +-DB of random noise on every slot of every
frame; default 1 with `--meter-random`, else 0; slots idling at silence stay silent; gain reduction and automixer gain stay inside their range, never above 0 dB),
`--meter-seed N` (repeatable levels), `--meter-list` (print the table without randomizing). The table (meter id, slot, name, idle level) is
printed at start. Meter 0 slots 0-3 are not listed: they repeat the strip chosen by the subscription (meters 1 and 6).

The same can be changed at run time with OSC messages to the simulator (they do not exist on a console). The sender gets the new value
back, a query without arguments returns the current one where there is one, and every change is printed:

| Address | Arguments | Effect |
| --- | --- | --- |
| `/-sim/meter/jitter` | `,f` dB | maximum random deviation per slot and frame, 0 = off |
| `/-sim/meter/randomize` | none, `,i` seed, `,ff` lo hi, or `,ffi` | new random idle level for every slot |
| `/-sim/meter/idle` | `,f` dB | idle level of every slot of every meter |
| `/-sim/meter/idle/<id>` | `,f` dB | ... of every slot of meter `<id>` |
| `/-sim/meter/idle/<id>/<slot>` | `,f` dB | ... of one slot (query: returns it) |
| `/-sim/meter/idle` | `,sf` text, dB | ... of every slot whose name contains `text`, e.g. `channel 03 pre` |
| `/-sim/meter/list` | none | print the table of all slots and their idle level |

Levels are in dB, automixer gain included; gain reduction and automixer gain are clamped to their range (0 down to -60, -18 or -12 dB). Slots set with `Meters.set` are sent exactly, without jitter.
Example: `python xair/tools/xair_cmd.py --host 127.0.0.1 --type f set /-sim/meter/jitter 0.3`.

## 5. Names and addresses that differ from the public document

* **GEQ leaves are named by frequency**, not by index: `20 25 31.5 40 50 63 80 100 125 160 200 250 315 400 500 630 800 1k
  1k25 1k6 2k 2k5 3k15 4k 5k 6k3 8k 10k 12k5 16k 20k` (`/lr/geq/20`, `/bus/N/geq/1k25`). The decimal point of frequencies
  of 1 kHz and above is written `k`; `31.5` keeps its dot.
* The insert slot leaf is `insert/sel` (0..8), not `insert/fxslot`; the node `/ch/NN/insert` is `on, sel`.
  `/lr/insert/sel` is different: it takes stereo effects only, `0` = Off and `1..4` = FX 1..4 (X-Air Edit sends exactly that).
* `/-prefs/rta/peakhold` is a separate write-only leaf; the `/-prefs/rta` node holds only `det, decay`.
* `/routing/usb` has 18 entries, `/headamp` 24 entries (`17..24` have a gain only), `/-stat/solosw` 54.
* `/bus/N/dyn/insert/*` and `/lr/dyn/insert/*` do not exist.
* Enumerations whose labels or order differ from the public document: colours are `OFF RD GN YE BL MG CY WH` and the same eight
  outlined (`OFFi RDi` ... `WHi`; the integer 0..15 is what travels, over OSC and in scene files); gate mode is `EXP2 EXP3 EXP4 GATE DUCK`; IP mode is `STATIC DHCP`; `/-action/updnet` takes 1, 2, 3
  (LAN, infrastructure, access point). Input source `/ch/NN/config/insrc` is 0-15 analog inputs, 16 and 17 aux L/R (`L R`), 18 OFF.
* Output routing sources (`/routing/aux/NN/src`, `/routing/p16/NN/src`, `/routing/usb/NN/src`) share one list of 38: 0-15 channels
  (`Ch01..Ch16`), 16-17 aux L/R (`AuxL AuxR`), 18-25 the four FX engines (`Fx1L Fx1R .. Fx4L Fx4R`), 26-31 buses 1-6, 32-35 the
  four FX sends (`Send1..Send4`), 36-37 main L/R (`L R`). The USB outputs clamp anything above 37 to 37. The aux and P16 outputs go on
  after them with the 18 mono USB returns, 38-55 (`U01..U18`), and clamp anything above 55 to 55 (catalog enum `p16src`). `/routing/main/NN/src` is `LR MON U0102 .. U1718`. `/-stat/rta/source` has 33 sources (channels, aux, FX, 6 buses, sends,
  LR, MON).
* Scales that are not the usual ones: `/-prefs/rta/decay` is 2^(6x-2) seconds (0.25..16 s); `/headamp/01..16/gain` is -12..+60 dB,
  `/headamp/17/gain` -12..+20 dB; the channel low cut is 20..400 Hz; automix weight -12..+12 dB; headphone source trim -18..+18 dB.
  `/-prefs/rta/peakhold` is an enumeration OFF, 1S .. 8S.
* Returns have a USB source of their own, `/rtn/aux/config/rtnsrc` and `/rtn/N/config/rtnsrc` (stereo pairs U0102 .. U1718, 9 values).
* Addresses of other consoles that answer but do nothing on an XR18 (catalog `status: unused`): the USB recorder/player
  (`/-stat/tape/*`, `/-stat/usb*`, `/-prefs/playnext`; the XR12, XR16 and MR12 have a USB host port and use them, see MODELS.md), headamp 18-24 (real line input gains on the XR12, XR16 and MR12, see MODELS.md). There is no EQ on the FX
  sends and no GEQ or TEQ on channels; there are 4 DCA groups and 4 mute groups. `/-action/wlanscan` is accepted but
  `/-stat/networks/*/ssid` is never filled in.
* `/fx/N/par/01..64`: how many exist and their OSC types depend on the effect type (61 types); unused slots read as NaN. A float
  written to a parameter is rounded to the nearest point of the grid of the *selected* effect type (`fx_types[].params[].steps` in the
  catalog, for example 101 for a pre delay, 3000 for a delay time) and that value is answered and pushed. That the console
  quantizes these parameters is confirmed on hardware (spot check); the individual grid sizes come from a third-party parameter
  list of the console that agrees with all the measured defaults.
* **String limits.** A string longer than the limit is cut to it and the cut value is stored, answered and pushed (measured for the strip
  names; assumed for the others): strip, DCA and LR names 16, console name (`/-prefs/name`) 24, snapshot names 31 (`/-snap/name`,
  `/-snap/NN/name`), snapshot scope 59, access point key 13 (a WEP40 key has 5), infrastructure key 64, SSIDs 32,
  `/-action/setclock` 14, recorder file name and USB path 256, USB entry name 128. The limits are the catalog field `maxlen`;
  except the 16 of the strip names they come from a third-party parameter list and were not measured.
* X-Air Edit also "sets" `/-localprefs/*` (window layout, GUI options) on the console address; they are local to the
  client and the simulator ignores them.

## 6. Stereo links

`/config/chlink/N-M` (channels) and `/config/buslink/N-M` (buses) behave the same way. Switching a link **on** makes the
console copy the odd strip onto the even one and push every leaf that changed: `config/color`, `preamp/*`, headamp gain and
phantom, `gate/*`, `dyn/*`, `eq/*`, `mix/on`, `mix/fader`, `mix/lr`, `grp/mute`, `grp/dca` and solo. The pair's pan is reset
(odd to 0.0, even to 1.0, for `mix/pan` and the pan of sends 01, 03, 05). Not copied: names, input sources, insert, automix.
While linked, an edit of one strip is mirrored on the partner and pushed. Switching the link off pushes nothing. The
`/config/linkcfg/*` switches turn the groups preamp, eq, dyn and fader/mute off. Buses have no preamp, gate, sends or insert.
Mirroring of leaves not listed here, and of the bus GEQ, is **assumed**.

**Solo switches** `/-stat/solosw/NN`: 01-16 channels, 17 aux, 18-21 FX returns 1-4, 22-39 USB returns 1-18, 40-45 buses 1-6, 46-49 FX sends 1-4, 50 main LR, 51-54 DCA 1-4. Changing one also pushes `/-stat/solo` (global flag,
USB ones included). The USB solos (22-39) work when set over OSC: they solo the USB return before it is routed to any strip.
X-Air Edit has no control for them and does not show them, but its "Clr Solo" button clears them too. Mute-group and DCA
levels are computed by the client.

## 7. Factory state and FX engine

* Strip faders of channels, LR and aux return are at -inf (0.0) after a reset; buses, FX sends, returns 1-4 and DCAs are at
  unity. FX slots are VRM (7), HALL (0), MODD (26) and DIMC (16). Headamp 17-24 gain is 0.375.
* "Reset all" keeps `/-prefs`, `/-snap*`, `/-stat` and `/-insert`. It does not touch the snapshot library. A hardware reset does not clear
  it either. A factory console has no snapshots (all 64 slots empty, scope all `+`); the simulator starts that way.
* The 61 FX types, their number of used parameters, OSC types and default values are in `catalog/src/fx.yaml`. Selecting
  a type loads that type's defaults and (**assumed**) pushes the changed leaves. Parameter *names* are not available over
  OSC; they are labels of the client.
* Fader law: the X32 law (checked against X-Air Edit's dB display).

## 8. USB stick recorder/player (XR12, XR16, MR12)

Only the consoles with a USB host port have it. **Nothing in this section was measured on a console**: it is what X-Air Edit
expects, and what the simulator does.

| Address | Meaning |
| --- | --- |
| `/-stat/tape/state` | `STOP PPAUSE PLAY RPAUSE REC FF REW` (0..6); written by the client |
| `/-stat/tape/file` | current file; written by the client to choose one |
| `/-stat/tape/etime`, `rtime` | elapsed and remaining seconds; `rtime` is -(dropouts + 1) while recording |
| `/-stat/usb/path` | folder on screen; written by the client to change it |
| `/-stat/usb/count`, `/-stat/usb/NNN/name`, `type` | its entries, `001`..`200`; type 0 file, 1 folder |
| `/-stat/usbmounted` | 1 with a stick in |
| `/-prefs/playnext` | play folder: continue with the next file |

* **Paths.** The top folder is the empty string, a folder is `/Name`, a file at the top is bare (`x.wav`), below it
  `/Name/x.wav`. Entries are listed folders first, then files, each by name.
* **Node queries.** `/-stat/tape` (state, file, etime, rtime), `/-stat/usb` (path, count) and `/-stat/usb/NNN` (type, name: X-Air Edit
  decodes the arguments by position, and shows nameless files if the name comes first).
* **Folder change.** After a write of `/-stat/usb/path` the console pushes `name` and `type` of every entry, then `count`.
  X-Air Edit does not read them again, so it relies on these pushes. Slots above `count` keep old contents.
* **Choosing a file** rewinds: elapsed 0, remaining = its length. **STOP** rewinds too.
* **Record** from stop starts `Take NN.wav` in the folder on screen, with `rtime` -1. After a record pause it continues the
  same take. The take is added to its folder, and the folder listed again, when the recorder goes back to stop.
* Play, pause or wind without an existing file falls back to STOP.
* **Time** runs at 1x in play and record, 10x in FF and -10x in REW (not below 0); stop and pause hold it.
* **End of a file:** with play folder on, the next file of the folder follows in the same state; otherwise, or after the last
  one, stop.
* **Pushes.** What the console changes by itself (`state`, `file`, `etime`, `rtime`, the entries) is pushed to the registered
  clients, the one that caused it included. A client's own write follows the echo rule of section 3.

**The simulator's stick** is a demo held in memory: `Recordings/` (empty), `Walk-in music/` with `Bossa.wav` (214 s),
`Lounge.wav` (187 s) and `Soul.wav` (242 s), and `Click 120 BPM.wav` (90 s), `Intro.wav` (35 s), `Outro.wav` (48 s).
It is put in at start and again by `/-action/initall` (top folder, stopped, no file). Recorded takes are lost when the
simulator ends, and the state file does not restore the recorder. Writing the name of the take being recorded to `file` has
no effect; choosing another file, playing or winding ends the take and stops. Meter stream 9 stays idle like the other
meters.
