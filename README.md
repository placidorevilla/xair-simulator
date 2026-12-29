# xair-simulator

A simulator of the **Behringer X-Air / Midas MR digital mixers** (XR18, X18, MR18, XR16, XR12, MR12) that speaks the X-Air OSC protocol
over UDP. The XR18 (firmware 1.26) is the reference; the other consoles are derived from it (see below). Point
**X-Air Edit** or any OSC client at it and it behaves like a console: it answers state queries, accepts edits, keeps several
clients in sync, handles links and snapshots, and streams meters. There is no audio and no mixing; only the behaviour a
client can see over the network is simulated.

It is useful to develop and test X-Air / OSC software without a mixer on the desk, and it ships the **parameter catalog** it
is built on: a machine-readable description of all 3620 OSC addresses of the XR18 (type, range, scale, enums, factory
value), and the same catalog derived for each of the other consoles, which you can use on its own.

> **Disclaimer.** All code in this project is LLM generated. It has been verified as functional by a real person,
> but it comes with no warranty, and parts of the protocol are assumptions
> (see [docs/PROTOCOL.md](docs/PROTOCOL.md)). This is an independent, unofficial project: it is not affiliated with or
> endorsed by Behringer or Music Tribe. Do not rely on it for live shows.

## Install

```
pip install xair-simulator
```

Python 3.11 or newer. The only dependency is PyYAML.

## Run the simulator

```
xairsim                 # listens on UDP port 10024, all interfaces
xairsim -v              # log what happens (-vv: read/write packets, -vvv: every packet)
xairsim --name "Stage left" --port 10024
xairsim --model XR12    # simulate another console of the family (default XR18)
xairsim --state mixer.json    # use another state file than the default
xairsim --no-load             # start from factory defaults; the saved state is left untouched (implies --no-save)
```

Then open X-Air Edit, add the machine's IP address in the connection dialog and connect. `xairsim --help` lists all
options. `python -m xairsim` works too.

| Option | Meaning |
| --- | --- |
| `--host`, `--port` | address and UDP port to listen on (defaults `0.0.0.0`, `10024`) |
| `--model` | console to simulate: `XR18` (default), `X18`, `MR18`, `XR16`, `XR12`, `MR12` (see "Supported consoles") |
| `--list-models`, `--export-catalog FILE` | print the consoles / write the parameter catalog of `--model` and exit |
| `--name` | mixer name shown by X-Air Edit (default `<MODEL>-sim`) |
| `--state FILE` | state file (see "Keeping the state"; default `$XDG_STATE_HOME/xairsim/state-<model>.json`) |
| `--no-load` | do not load the state file at start (factory defaults); implies `--no-save` |
| `--no-save` | never write the state file (implied by `--no-load`) |
| `--save-after N` | write the state N seconds after the last change, a burst of edits gives one write (default 5, 0 = off) |
| `--save-every N` | write the state every N seconds while there are unsaved changes (default 5, 0 = off) |
| `--meter-random`, `--meter-range LO HI`, `--meter-jitter DB`, `--meter-seed N`, `--meter-list` | meter debugging: random idle level per slot, noise on every frame, repeatable levels, print the slot table (see "What is simulated") |
| `-v`, `-vv`, `-vvv` | log level: events, read/write packets, every packet |

## Keeping the state

Like the console's flash memory, the simulator loads its state (all parameters and the snapshot library) at start and writes it
again on exit, so what you set in X-Air Edit is still there next time.

| OS | Default file |
| --- | --- |
| Linux, other Unix | `$XDG_STATE_HOME/xairsim/state-<model>.json` (`~/.local/state/xairsim/state-<model>.json` if the variable is unset) |
| macOS | `~/Library/Application Support/xairsim/state-<model>.json` (`$XDG_STATE_HOME` is honoured when set) |
| Windows | `%LOCALAPPDATA%\xairsim\state-<model>.json` |

The file is written when the program exits, on `/-action/savestate` (what X-Air Edit sends), on `SIGUSR1`, and, with the options above,
after changes: by default 5 quiet seconds after the last change (`--save-after`, so moving a fader does not write constantly) and at least every 5 s
while changes are pending (`--save-every`); `0` turns either off. `--no-save` disables every write; an unreadable state file is moved to the same name plus `.corrupt` and the simulator starts from defaults.
An explicit `--name` wins over the saved name. `<model>` is the lower-case model, so the default XR18 uses `state-xr18.json`.
`--no-load` implies `--no-save`; to save a fresh default console, delete the state file and start without `--no-load`.

| Signal | Effect |
| --- | --- |
| `SIGINT` (Ctrl+C), `SIGTERM` | write the state and exit |
| `SIGHUP` | re-read the state file, apply it and push the changes to connected clients |
| `SIGUSR1` | write the state now |

Windows has no `SIGHUP`/`SIGUSR1`; Ctrl+C still saves.

## Talk to it from your own code

The simulator is a normal OSC server: a query is a message without arguments and is answered with the same address; a set
is a message with a value. The package includes a small OSC codec:

```python
import socket
from xairsim import osc

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.settimeout(1)
mixer = ("127.0.0.1", 10024)

def ask(address, *args):
    sock.sendto(osc.encode(address, *args), mixer)
    return osc.decode(sock.recvfrom(65535)[0])[0]

print(ask("/xinfo"))                    # /xinfo ,ssss ['127.0.0.1', 'XR18-sim', 'XR18', '1.26']
print(ask("/ch/01/mix/fader"))          # /ch/01/mix/fader ,f [0.0]
sock.sendto(osc.encode("/xremote"), mixer)        # ask for updates caused by other clients
print(ask("/ch/01/mix/fader", 0.5))     # set; the sender of a plain /xremote gets the echo
print(ask("/ch/01/config"))             # a group path returns all its values at once
```

Floats always travel as 0..1; the catalog tells how to read them as dB, Hz and so on (next section).

### Run the server inside your program or tests

```python
import asyncio
from xairsim import Catalog, State
from xairsim.server import serve

async def main():
    state = State(Catalog.load(), "Test console")
    ready = asyncio.get_running_loop().create_future()
    task = asyncio.create_task(serve(state, "127.0.0.1", 0, ready))   # port 0: pick a free one
    port, protocol = await ready
    print("simulator on port", port)
    state.set("/ch/01/mix/fader", 0.75)       # change the console state from Python
    await asyncio.sleep(60)                   # ... run your client under test here
    task.cancel()

asyncio.run(main())
```

## Supported consoles

| `--model` | Console | Input channels | Mic preamps | Aux outputs |
| --- | --- | --- | --- | --- |
| `XR18` | Behringer X AIR XR18 (reference) | 16 | 16 | 6 |
| `X18` | Behringer X AIR X18 | 16 | 16 | 6 |
| `MR18` | Midas MR18 | 16 | 16 | 6 |
| `XR16` | Behringer X AIR XR16 | 16 | 8 | 4 |
| `XR12` | Behringer X AIR XR12 | 12 | 4 | 2 |
| `MR12` | Midas MR12 | 12 | 4 | 2 |

**Only the XR18 has been checked against a real console.** The others are derived from it using the public specifications plus
assumptions (same engine, address tree and behaviour; strips a console lacks do not exist; features without hardware are marked
unused). Every assumption is listed in [docs/MODELS.md](docs/MODELS.md), with how to check and change it. Each model keeps its own
state file.

## The parameter catalog

The catalog is the machine-readable list of every OSC address of a console. It ships inside the package; you do not need to run
the simulator to use it. The shipped file is the measured XR18; `Catalog.load(model=...)` derives the others from it
(`xairsim --model XR12 --export-catalog xr12.yaml` writes one as a file).

```python
from xairsim import Catalog

catalog = Catalog.load()
fader = catalog.params["/ch/01/mix/fader"]
print(fader.type, fader.access, fader.units, fader.default)   # f rw dB 0.0
print(fader.codec.to_eng(0.75))                               # 0.0 dB; to_float() converts back
print(len(catalog.params))                                    # 3620
print(len(Catalog.load(model="XR12").params))                 # 3198: no channels 13-16, fewer preamps and aux outputs

freq = catalog.params["/ch/01/eq/1/f"]
print(round(freq.codec.to_eng(0.5), 1), freq.units)           # 632.5 Hz
```

Or read the YAML directly in any language: `xairsim.data_path()` returns the file's location
(`xairsim/data/xr18-catalog.yaml`).

The file format and the reliability of each entry are described in
[docs/CATALOG-FORMAT.md](docs/CATALOG-FORMAT.md) and [docs/CATALOG-VERIFICATION.md](docs/CATALOG-VERIFICATION.md).

## What is simulated

* Every address of the catalog: reads, writes with range checks, factory defaults, "Reset all parameters".
* Group (node) queries such as `/ch/01/config`, as X-Air Edit uses them to read the whole console.
* `/xremote` and `/xremotenfb` clients, updates pushed to the other clients, stereo links of channels and buses with their
  side effects, 61 effect types with their parameter tables, snapshot save/load/delete (the whole state is copied; the 59 scope flags
  are stored, pushed in the console's encoding and applied on recall, with an assumed mapping of items to parameters).
* On the XR12, XR16 and MR12: the USB stick recorder/player with a demo stick (browse, play, record; no audio), and the
  gain of the line inputs.
* Meter subscriptions (`/batchsubscribe`, `/renew`, `/unsubscribe`): the stream is real, the levels are idle. For debugging meter displays
  `xairsim --meter-random` gives every slot its own random idle level (printed at start) and `--meter-jitter DB` adds noise to every
  frame; both can be changed while running with `/-sim/meter/...` messages (`docs/PROTOCOL.md`, section 4).

Not simulated: audio, real meter values, effect names, mute-group and DCA levels (computed by the client), the factory
snapshot library, the X32 family, other firmware versions, and any behaviour of the XR12, XR16, X18, MR12 and MR18 that differs from
the XR18's. The protocol details, including what was
observed and what is assumed, are in [docs/PROTOCOL.md](docs/PROTOCOL.md).

## Development

Repository layout, building the catalog from its sources, the tests, the console tools and the release process:
[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md). Other documents: [docs/PROTOCOL.md](docs/PROTOCOL.md) (what the simulator answers and when),
[docs/MODELS.md](docs/MODELS.md) (the other consoles and their assumptions), [docs/CATALOG-FORMAT.md](docs/CATALOG-FORMAT.md) and
[docs/CATALOG-VERIFICATION.md](docs/CATALOG-VERIFICATION.md) (the catalog).

## References

* Behringer / Music Tribe, *X-Air OSC* command reference (public document for X-Air consoles); the XR18 manual and the
  X-Air Edit application.
* Open Sound Control 1.0 specification: <https://opensoundcontrol.stanford.edu/spec-1_0.html>
* Patrick-Gilles Maillot, X32 Open Source tools (X32 commands and simulator, the console family whose OSC protocol X-Air
  is derived from): <https://github.com/pmaillot/X32-Behringer>. No code from it is used here.
* PyYAML: <https://pyyaml.org>

## License

Public domain, under [The Unlicense](LICENSE) (<https://unlicense.org>).
