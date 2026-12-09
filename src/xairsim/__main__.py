"""Command line entry point: `xairsim` (or `python -m xairsim`). See `xairsim --help`."""
import argparse
import asyncio
import logging

import yaml

from . import __version__
from .catalog import Catalog
from . import models, persistence
from .meters import DEFAULT_RANGE, Meters
from .server import AUTOSAVE_DEFAULT, serve
from .state import State


def main() -> None:
    ap = argparse.ArgumentParser(prog="xairsim", description="X-Air (XR12, XR16, XR18, X18, MR12, MR18) OSC simulator: connect X-Air Edit or any OSC client to it")
    ap.add_argument("--version", action="version", version=f"xairsim {__version__}")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=10024)
    ap.add_argument("--model", default=models.REFERENCE, type=str.upper, metavar="MODEL",
                    help="console to simulate: %s (default %%(default)s; only the XR18 is measured, the others are derived from it "
                    "by documented assumptions, see docs/MODELS.md)" % ", ".join(models.load_all()))
    ap.add_argument("--list-models", action="store_true", help="print the supported consoles and exit")
    ap.add_argument("--export-catalog", metavar="FILE", help="write the parameter catalog of --model to FILE (YAML) and exit")
    ap.add_argument("--name", help="mixer name shown in X-Air Edit (default: the saved name, else <MODEL>-sim)")
    sg = ap.add_argument_group("state", "the console state (values and snapshots) is loaded at start and written on exit, on /-action/savestate "
                               "and on SIGUSR1. SIGHUP re-reads the file and applies it; SIGINT/SIGTERM write it and exit")
    sg.add_argument("--state", metavar="FILE", help="state file (default: state-<model>.json in %s)" % persistence.default_state_path(models.REFERENCE).parent)
    sg.add_argument("--no-load", action="store_true", help="do not load the state file at start (start from factory defaults); implies --no-save, "
                    "so the saved state is never overwritten (to start afresh and keep the result, delete the state file)")
    sg.add_argument("--no-save", action="store_true", help="never write the state file (exit, /-action/savestate, SIGUSR1 and the options below included)")
    sg.add_argument("--save-after", type=float, metavar="SECONDS", default=AUTOSAVE_DEFAULT,
                    help="write the state SECONDS after the last change; a burst of edits (moving a fader) gives one write "
                    "(default %(default)g, 0 = off)")
    sg.add_argument("--save-every", type=float, metavar="SECONDS", default=AUTOSAVE_DEFAULT,
                    help="write the state every SECONDS while there are unsaved changes (default %(default)g, 0 = off)")
    mg = ap.add_argument_group("meter debugging", "meters idle (silence, 0 dB gain reduction) unless changed here or at run time with "
                               "/-sim/meter/... messages (docs/PROTOCOL.md section 4)")
    mg.add_argument("--meter-random", action="store_true", help="every meter slot idles at its own random level; the table of all slots is printed")
    mg.add_argument("--meter-range", nargs=2, type=float, metavar=("LO", "HI"), default=DEFAULT_RANGE,
                    help="level slots idle between LO and HI dB with --meter-random (default %g %g)" % DEFAULT_RANGE)
    mg.add_argument("--meter-jitter", type=float, metavar="DB",
                    help="add up to +-DB of random noise to every slot of every frame (default 1 with --meter-random, else 0)")
    mg.add_argument("--meter-seed", type=int, metavar="N", help="seed of the random generator (repeatable levels)")
    mg.add_argument("--meter-list", action="store_true", help="print all meter slots and their idle level at start")
    ap.add_argument("-v", "--verbose", action="count", default=0, help="-v info, -vv rw packets, -vvv ro packets")
    a = ap.parse_args()
    if a.no_load:
        a.no_save = True                                        # never overwrite a state that was deliberately not loaded
    if a.list_models:
        for m in models.load_all().values():
            print(f"{m.id:5} {m.label:22} {m.inputs} inputs, {m.preamps} preamps, {m.aux_outputs} aux outputs"
                  + ("" if m.measured else "  (derived)"))
        return
    try:
        catalog = Catalog.load(model=a.model)
    except ValueError as e:
        ap.error(str(e))
    if a.export_catalog:
        with open(a.export_catalog, "w") as f:
            yaml.safe_dump(catalog.export(), f, sort_keys=False, width=200)
        print(f"{catalog.model.id}: {len(catalog.params)} parameters written to {a.export_catalog}")
        return
    logging.basicConfig(level=[logging.ERROR, logging.WARNING, logging.INFO, logging.DEBUG][min(a.verbose, 3)],
                        format="%(asctime)s %(message)s")
    for opt in ("save_after", "save_every"):
        if getattr(a, opt) < 0:
            ap.error("--%s must not be negative (0 = off)" % opt.replace("_", "-"))
    state_file = a.state or str(persistence.default_state_path(catalog.model.id))
    state = State(catalog, a.name)
    load = not a.no_load
    if load:
        try:
            print(f"restored {persistence.load_file(state, state_file)} values from {state_file}")
        except (ValueError, KeyError, TypeError, OSError) as e:
            print(f"cannot read the state file {state_file}: {e}; starting from factory defaults")
            if not a.no_save:
                print(f"the unreadable file was moved to {persistence.quarantine(state_file)}")
        if a.name:
            state.set("/-prefs/name", a.name)                   # an explicit --name beats the saved one
    print(f"state file {state_file}: " + ", ".join([("loaded" if load else "not loaded"), ("not written" if a.no_save else "written on exit" + (f", {a.save_after:g} s after a change" if a.save_after else "") + (f", every {a.save_every:g} s" if a.save_every else ""))]))
    if a.meter_jitter is not None and a.meter_jitter < 0:
        ap.error("--meter-jitter must not be negative")
    meters = Meters.load(seed=a.meter_seed)
    if a.meter_random:
        meters.randomize(*a.meter_range)
    meters.jitter = a.meter_jitter if a.meter_jitter is not None else (1.0 if a.meter_random else 0.0)
    if a.meter_random or a.meter_list:
        print(meters.format_table())
    if meters.jitter:
        print(f"meter jitter: up to +-{meters.jitter:g} dB per slot and frame")
    print(f"{catalog.model.id} simulator '{state.name}' listening on udp {a.host}:{a.port}")
    try:
        asyncio.run(serve(state, a.host, a.port, state_file=state_file, meters=meters, save=not a.no_save,
                         save_after=a.save_after, save_every=a.save_every, handle_signals=True))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
