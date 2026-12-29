"""UDP OSC server speaking the X-Air protocol (what X-Air Edit needs).

Behavior verified against a real XR18 (see docs/PROTOCOL.md):
  * query = message without arguments; the reply has the SAME address. A leaf returns one value, a node
    (a group path such as /ch/01/config, listed in data/nodes.yaml) returns all its values at once.
  * X-Air Edit sends /xremotenfb every 2 s; a client registered that way is NOT sent the echo of its own
    sets, but does receive everything caused by others (and the side effects of its own actions,
    e.g. a snapshot load pushes every changed leaf to all clients, the originator included).
  * meters: /batchsubscribe ,ssiii alias /meters/N a b factor -> one blob per 50 ms to `alias`, kept alive
    with /renew alias every 2 s, stopped by /unsubscribe alias.
  * a write outside a parameter's limits is clamped to them, a write of the wrong type is ignored without an answer.
  * plain /xremote echoes the sender's own sets, /xremotenfb does not; subscriptions (meters) end after 5 s without /renew.
  * /-action/initall pushes only the leaves that change, then `/-action/initall 0` twice.
  * a write to a read-only leaf is answered with the written value and a later query returns it (the console keeps it
    until it overwrites it itself); nothing else happens.
Not verified on a real console: behavior on writes to unknown addresses (silently ignored).
"""
from __future__ import annotations

import asyncio
import logging
import re
import signal
import socket
import time

from . import links, osc, persistence, snapscope
from .meters import DEFAULT_RANGE, Meters
from .nodes import Nodes
from .stick import Stick
from .state import State, same

log = logging.getLogger("xairsim")
CLIENT_TTL = 12.0          # /xremote(nfb) registration lifetime (clients renew every 2 s)
SUB_TTL = 5.0              # meter subscription lifetime without /renew (confirmed on a real console)
METER_PERIOD = 0.05
AUTOSAVE_DEFAULT = 5.0    # seconds: --save-after and --save-every default (0 or None = off)
AUTOSAVE_POLL = 0.25       # how often --save-after / --save-every are checked
CLIENT_LOCAL = "/-localprefs/"   # GUI-only settings X-Air Edit "sets" on the mixer address; never answered
METER_CMD = re.compile(r"/meters/(\d+)")
USB_ENTRY = "/-stat/usb/"    # entry nodes (/-stat/usb/NNN): only answered where there is a stick
SIM_METER = "/-sim/meter"        # simulator-only control of the meter debugging aids (never exists on a console)
SIM_IDLE = re.compile(r"/-sim/meter/idle(?:/(\d+)(?:/(\d+))?)?")


def local_ip_for(addr) -> str:
    """The local address the OS would use to reach `addr` (what we advertise in /xinfo)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(addr)
        return s.getsockname()[0]


class XairServer(asyncio.DatagramProtocol):
    def __init__(self, state: State, model=None, firmware=None, clock=time.monotonic,
                 nodes: Nodes | None = None, meters: Meters | None = None, state_file: str | None = None,
                 save: bool = True, save_after: float | None = None, save_every: float | None = None):
        self.state, self.clock = state, clock
        self.model = model or state.catalog.model.name           # model string answered to /xinfo and /info
        self.firmware = firmware or state.catalog.meta["firmware_target"]
        self.state_file = state_file                      # see persistence.py; None = no persistence
        self.save_enabled = save                          # False (--no-save): the file is never written
        self.save_after = save_after                      # write this many seconds after the LAST change (accumulates edits)
        self.save_every = save_every                      # write at most this often while changes keep coming
        self.dirty = False                                # a client changed something since the last write
        self.last_change = self.last_save = clock()
        self.nodes = nodes or Nodes.load()
        self.meters = meters or Meters.load()
        self.clients: dict[tuple, tuple[float, bool]] = {}    # addr -> (expiry, nfb)
        self.subs: dict[tuple, tuple[int, float, int]] = {}   # (addr, alias) -> (meter id, expiry, strip id)
        self.ro_written: dict[str, tuple] = {}             # read-only leaf -> (value a client wrote, value it replaced)
        self.transport: asyncio.DatagramTransport | None = None
        self.params = state.catalog.params
        self.stick = Stick(state, clock) if state.catalog.model.usb_host else None
        if self.stick:
            self.stick.mount()                             # over whatever the state file said
        self.commands = {
            "/xinfo": self._xinfo, "/status": self._status, "/info": self._info,
            "/xremote": self._xremote, "/xremotenfb": self._xremote,
            "/batchsubscribe": self._subscribe, "/meters": self._meters_cmd, "/renew": self._renew, "/unsubscribe": self._unsubscribe,
        }
        self.actions = {
            "/-snap/save": self._snap_save, "/-snap/load": self._snap_load,
            "/-snap/delete": self._snap_delete, "/-action/initall": self._initall,
            "/-action/savestate": self._savestate,
            "/-action/clearsolo": self._clearsolo,
        }

    # ---- transport
    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        try:
            messages = osc.decode(data)
        except Exception as exc:
            log.error("undecodable packet from %s: %s; %d bytes: %r", addr, exc, len(data), data[:64])
            return
        for m in messages:
            self.handle(m, addr)

    def send(self, addr, path, *args):
        if not (path.startswith('meters')):
          log.debug("-> %s %s %s", addr, path, str(args))
        self.transport.sendto(osc.encode(path, *args), addr)

    def active_clients(self):
        now = self.clock()
        self.clients = {a: v for a, v in self.clients.items() if v[0] > now}
        return self.clients

    def publish(self, path, value, sender=None):
        """A change made by `sender` (a client): echo to the other clients and, unless it registered
        with /xremotenfb, back to the sender too."""
        clients = self.active_clients()
        if sender is not None and not clients.get(sender, (0, False))[1]:
            self.send(sender, path, value)
        for a in clients:
            if a != sender:
                self.send(a, path, value)

    def broadcast(self, path, *args):
        """A change caused by the mixer itself (side effect): every client gets it, the originator too."""
        for a in self.active_clients():
            self.send(a, path, *args)

    def log_message(self, m: osc.Message, addr) -> None:
        noisy_commands = {'/xremote', '/xremotenfb', '/renew', '/batchsubscribe', '/meters'}
        if m.address in self.commands:
            if m.address in noisy_commands:
                log.debug("<- %s %s", addr, m)
            else:
                log.info("<- %s %s", addr, m)
        elif m.address in self.params:
            log.info("<- %s %s", addr, m)
        else:
            log.debug("<- %s %s", addr, m)

    # ---- dispatch
    def handle(self, m: osc.Message, addr) -> None:
        self.log_message(m, addr)
        self.tick_stick()                                 # the tape is where it should be before anything is answered
        if m.address in self.commands:
            self.commands[m.address](m, addr)
        elif m.address in self.params:
            self._param(self.params[m.address], m, addr)
        elif m.address in self.nodes.by_path and (self.stick or not m.address.startswith(USB_ENTRY)):
            self._node(self.nodes.by_path[m.address], m, addr)
        elif m.address.startswith(CLIENT_LOCAL):
            pass                                         # X-Air Edit UI settings; the mixer ignores them
        elif m.address.startswith(SIM_METER):
            self._sim_meter(m, addr)
        else:
            log.warning("unknown address %s from %s", m.address, addr)

    def _node(self, node, m, addr):
        if m.args:
            log.warning("write to node %s ignored (never seen from X-Air Edit)", node.path)
            return
        self.send(addr, node.path, *node.values(self.state))

    def _param(self, p, m, addr):
        if not m.args:                                   # GET
            if p.access != "wo":
                self.send(addr, p.path, self._shown(p.path))
            return
        if p.access == "ro":                             # kept until the mixer changes the leaf itself (never persisted)
            written = p.coerce(m.args[0])
            if written is not None:
                self.ro_written[p.path] = (written, self.state.get(p.path))
                self.publish(p.path, written, sender=addr)
            return
        if p.path in self.actions:                       # write-only triggers
            self._changed()
            self.actions[p.path](p.coerce(m.args[0]), addr)
            return
        if p.access == "wo":
            return
        stored = self.state.set(p.path, m.args[0])       # SET
        if stored is None:
            log.warning("rejected %s %r", p.path, m.args[0])
            return
        self._changed()
        self.publish(p.path, stored, sender=addr)
        self._side_effects(p.path, addr)
        if self.stick:
            self._push_stick(self.stick.wrote(p.path))

    def tick_stick(self):
        if self.stick:
            self._push_stick(self.stick.tick())

    def _push_stick(self, paths):
        for path in paths:
            self.ro_written.pop(path, None)
            self.broadcast(path, self.state.get(path))

    def _shown(self, path):
        """The value a query returns: what a client wrote to a read-only leaf, until the mixer changes the leaf."""
        kept = self.ro_written.get(path)
        if kept is not None:
            if kept[1] == self.state.get(path):
                return kept[0]
            del self.ro_written[path]
        return self.state.get(path)

    def _side_effects(self, path, addr):
        """Changes the mixer itself makes after a client write (see links.py); pushed to every client."""
        m = links.LINK_KEY.fullmatch(path)
        if m and self.state.values[path]:
            link = links.Link("ch" if m.group(1) == "ch" else "bus", int(m.group(2)), path)
            pushes = links.apply_link(self.state.values, link)
        else:
            pushes = links.cascade(self.state.values, path)
            for target, _ in links.mute_group(self.state.values, path):      # mute group on/off: members follow
                pushes += [(target, self.state.values[target])] + links.cascade(self.state.values, target)
        for target, value in pushes:
            self.broadcast(target, value)
        for target in self.state.after_set(path):        # FX type change: new default parameters
            self.broadcast(target, self.state.values[target])
        if path.startswith("/-stat/solosw/"):            # the mixer keeps the global solo flag in step
            v = self.state.values
            anyway = int(any(x for k, x in v.items() if k.startswith("/-stat/solosw/")))
            if v["/-stat/solo"] != anyway:
                v["/-stat/solo"] = anyway
                self.broadcast("/-stat/solo", anyway)

    # ---- protocol commands
    def _xinfo(self, m, addr):
        self.send(addr, "/xinfo", local_ip_for(addr), self.state.name, self.model, self.firmware)

    def _info(self, m, addr):          # constant "V0.04" on a real XR18 fw 1.26
        self.send(addr, "/info", "V0.04", self.state.name, self.model, self.firmware)

    def _status(self, m, addr):
        self.send(addr, "/status", "active", local_ip_for(addr), self.state.name)

    def _xremote(self, m, addr):
        self.clients[addr] = (self.clock() + CLIENT_TTL, m.address == "/xremotenfb")

    # ---- simulator-only meter control (/-sim/meter/...)
    def _sim_meter(self, m, addr):
        """Debugging aids of the meters, changed on demand. The sender gets the new value back (a query without
        arguments returns the current one); changes are printed.

          /-sim/meter/jitter ,f dB            maximum random deviation per slot and frame (0 = off)
          /-sim/meter/randomize [,i seed]     new random idle level for every slot
          /-sim/meter/randomize ,ff lo hi     ... with level slots between lo and hi dB (also ,ffi with a seed)
          /-sim/meter/idle ,f dB              idle level of every slot of every meter
          /-sim/meter/idle/<id> ,f dB         ... of every slot of meter <id>
          /-sim/meter/idle/<id>/<slot> ,f dB  ... of one slot (a query returns it)
          /-sim/meter/idle ,sf text dB        ... of every slot whose label contains `text` (e.g. "channel 03 pre")
          /-sim/meter/list                    print the table of all meters and their idle levels
        """
        meters, args, path = self.meters, m.args, m.address
        nums = [a for a in args if isinstance(a, (int, float)) and not isinstance(a, bool)]
        if path == f"{SIM_METER}/jitter":
            if nums:
                meters.jitter = max(0.0, float(nums[0]))
                print(f"meter jitter: up to +-{meters.jitter:g} dB per slot and frame")
            self.send(addr, path, float(meters.jitter))
        elif path == f"{SIM_METER}/randomize":
            ints = [a for a in args if isinstance(a, int) and not isinstance(a, bool)]
            floats = [a for a in args if isinstance(a, float)]
            lo, hi = floats[:2] if len(floats) >= 2 else DEFAULT_RANGE
            meters.randomize(lo, hi, seed=ints[0] if ints else None)
            print(f"meter idle levels randomized ({lo:g} .. {hi:g} dB):\n{meters.format_table()}")
            self.send(addr, path, 0)
        elif path == f"{SIM_METER}/list":
            print(meters.format_table())
            self.send(addr, path, 0)
        elif hit := SIM_IDLE.fullmatch(path):
            mid = int(hit.group(1)) if hit.group(1) is not None else None
            slot = int(hit.group(2)) if hit.group(2) is not None else None
            if mid is not None and not meters.known(mid) or slot is not None and slot >= len(meters.idle[mid]):
                log.warning("unknown meter slot %s", path)
                return
            if args and isinstance(args[0], str):                       # by label
                if len(nums) < 1:
                    return
                targets = meters.find(args[0])
                if not targets:
                    log.warning("no meter label contains %r", args[0])
                    return
                db = float(nums[0])
            elif nums:
                db = float(nums[0])
                targets = [(i, k) for i in ([mid] if mid is not None else sorted(meters.idle))
                           for k in ([slot] if slot is not None else range(len(meters.idle[i])))]
            elif slot is not None:                                      # query
                self.send(addr, path, meters.idle_db(mid, slot))
                return
            else:
                return
            for i, k in targets:
                meters.set_idle(i, k, db)
            print(f"meter idle level {db:g} dB set on {len(targets)} slot(s):")
            print(meters.format_table(sorted({i for i, _ in targets})) if len(targets) <= 64 else "  (too many to list; /-sim/meter/list)")
            self.send(addr, path, db)
        else:
            log.warning("unknown simulator address %s", path)

    # ---- meter subscriptions
    def _subscribe(self, m, addr):
        """/batchsubscribe ,ssiii alias command start end factor (X-Air Edit only subscribes /meters/N).

        For /meters/0 the first integer (`start`) is the strip id (0-based channel number)."""
        alias, cmd = (m.args + ["", ""])[:2]
        strip = m.args[2] if len(m.args) > 2 and isinstance(m.args[2], int) else 0
        self._add_sub(m, addr, alias, cmd, strip)

    def _meters_cmd(self, m, addr):
        """/meters ,s[i] id [strip]: the plain subscription of the protocol document. The stream goes to the
        address `id` (e.g. "/meters/0") and ends after SUB_TTL unless the message is repeated (5 s on a real
        console, as for /batchsubscribe; the plain form was never seen from X-Air Edit)."""
        cmd = m.args[0] if m.args and isinstance(m.args[0], str) else ""
        strip = m.args[1] if len(m.args) > 1 and isinstance(m.args[1], int) else 0
        self._add_sub(m, addr, cmd, cmd, strip)

    def _add_sub(self, m, addr, alias, cmd, strip):
        hit = METER_CMD.fullmatch(cmd) if isinstance(cmd, str) else None
        if not hit or not self.meters.known(int(hit.group(1))):
            log.warning("unsupported subscription %s", m)
            return
        self.subs[(addr, alias)] = (int(hit.group(1)), self.clock() + SUB_TTL, strip)

    def _renew(self, m, addr):
        key = (addr, m.args[0] if m.args else None)
        if key in self.subs:
            mid, _, strip = self.subs[key]
            self.subs[key] = (mid, self.clock() + SUB_TTL, strip)

    def _unsubscribe(self, m, addr):
        self.subs.pop((addr, m.args[0] if m.args else None), None)

    def push_meters(self) -> int:
        """Send one frame to every live subscription; returns the number of packets sent."""
        now, n = self.clock(), 0
        self.subs = {k: v for k, v in self.subs.items() if v[1] > now}
        for (addr, alias), (mid, _, strip) in self.subs.items():
            self.send(addr, alias, self.meters.blob(mid, strip))
            n += 1
        return n

    # ---- write-only actions (snapshots: sequences observed on hardware)
    def _snap_save(self, n, addr):
        if not n:
            return
        code = self.state.snap_save(n)
        v = self.state.values
        self.broadcast("/-snapstore/name", v["/-snap/name"])
        self.broadcast(f"/-snapstore/{n:02d}/scope", code)
        self.broadcast("/-snap/save", 0)
        self.broadcast(f"/-snap/{n:02d}/name", v[f"/-snap/{n:02d}/name"])
        self.broadcast("/-snap/index", n)
        self.broadcast("/-snapstore/index", n)

    def _snap_load(self, n, addr):
        self.broadcast("/-snap/load", 0)
        for path in self.state.snap_load(n or 0):
            self.broadcast(path, self.state.get(path))
        if n and n in self.state.snapshots:
            self.broadcast("/-snap/index", n)
            self.broadcast("/-snap/name", self.state.get("/-snap/name"))

    def _snap_delete(self, n, addr):
        if not n:
            return
        code = self.state.snap_delete(n)
        self.broadcast("/-snap/delete", 0)
        self.broadcast(f"/-snap/{n:02d}/name", "")
        self.broadcast(f"/-snapstore/{n:02d}/scope", code)
        self.broadcast(f"/-snap/{n:02d}/scope", snapscope.SCOPE_ALL)

    def _initall(self, n, addr):
        """Reset all parameters. Like a snapshot recall (and as seen on a real console) only the leaves whose value
        actually changes are pushed, followed by two `/-action/initall 0` (the second is the end of the sequence)."""
        before = dict(self.state.values)
        self.state.reset()
        if self.stick:
            self.stick.mount()
        self.ro_written.clear()
        targets = set(self.active_clients()) | {addr}
        for path, p in self.params.items():
            if p.access != "wo" and not same(before.get(path), self.state.values[path]):
                for a in targets:
                    self.send(a, path, self.state.get(path))
        for _ in range(2):
            for a in targets:
                self.send(a, "/-action/initall", 0)

    def _savestate(self, n, addr):
        """Persist to the state file (the real mixer writes its flash); no file configured = no-op."""
        self.write_state("/-action/savestate")

    # ---- persistence (file handling in persistence.py)
    def _changed(self) -> None:
        self.dirty = True
        self.last_change = self.clock()

    def write_state(self, why: str) -> bool:
        """Write the state file now. False if there is no file, writing is disabled (--no-save) or it failed."""
        if not self.state_file:
            return False
        if not self.save_enabled:
            log.info("state not written (%s): writing is disabled", why)
            return False
        try:
            persistence.save_file(self.state, self.state_file)
        except OSError as e:
            log.error("cannot write state to %s (%s): %s", self.state_file, why, e)
            return False
        self.dirty, self.last_save = False, self.clock()
        return True

    def autosave_due(self) -> bool:
        if not (self.dirty and self.save_enabled and self.state_file):
            return False
        now = self.clock()
        return bool((self.save_after and now - self.last_change >= self.save_after)
                    or (self.save_every and now - self.last_save >= self.save_every))

    def autosave_tick(self) -> bool:
        return self.autosave_due() and self.write_state("autosave")

    def reload_state(self) -> list[str]:
        """Re-read the state file (SIGHUP), apply it and tell every client what changed. Returns the changed paths."""
        if not self.state_file:
            log.warning("reload requested but there is no state file")
            return []
        try:
            changed = persistence.reload_file(self.state, self.state_file)
        except FileNotFoundError:
            log.warning("reload: state file %s does not exist", self.state_file)
            return []
        except (ValueError, KeyError, TypeError, OSError) as e:
            log.error("reload: cannot read %s: %s (state unchanged)", self.state_file, e)
            return []
        for path in changed:
            if self.params[path].access != "wo":
                self.broadcast(path, self.state.get(path))
        log.info("state reloaded from %s: %d values changed", self.state_file, len(changed))
        return changed

    def _clearsolo(self, n, addr):
        for path in [p for p in self.params if p == "/-stat/solo" or p.startswith("/-stat/solosw/")]:
            if self.state.get(path):
                self.state.set(path, 0)
                self.broadcast(path, 0)


async def _meter_loop(proto: XairServer):
    while True:
        await asyncio.sleep(METER_PERIOD)
        proto.tick_stick()
        proto.push_meters()


async def _autosave_loop(proto: XairServer):
    while True:
        await asyncio.sleep(AUTOSAVE_POLL)
        proto.autosave_tick()


def _install_signals(loop: asyncio.AbstractEventLoop, proto: XairServer, stop: asyncio.Event) -> None:
    """SIGINT/SIGTERM: stop (the state is written on the way out); SIGHUP: reread the state file; SIGUSR1: write it now.
    Where the platform has no such signal (Windows) the handler is skipped; Ctrl+C still ends the program normally."""
    def add(name: str, callback) -> None:
        sig = getattr(signal, name, None)
        if sig is None:
            return
        try:
            loop.add_signal_handler(sig, callback)
        except (NotImplementedError, RuntimeError, ValueError):
            pass

    def stopping(name):
        def cb():
            log.info("%s received: shutting down", name)
            stop.set()
        return cb

    add("SIGINT", stopping("SIGINT"))
    add("SIGTERM", stopping("SIGTERM"))
    add("SIGHUP", lambda: (log.info("SIGHUP received: reloading the state"), proto.reload_state()))
    add("SIGUSR1", lambda: (log.info("SIGUSR1 received: writing the state"), proto.write_state("SIGUSR1")))


async def serve(state: State, host="0.0.0.0", port=10024, ready: asyncio.Future | None = None,
                state_file: str | None = None, meters: Meters | None = None, save: bool = True,
                save_after: float | None = AUTOSAVE_DEFAULT, save_every: float | None = AUTOSAVE_DEFAULT,
                handle_signals: bool = False):
    loop = asyncio.get_running_loop()
    transport, proto = await loop.create_datagram_endpoint(
        lambda: XairServer(state, state_file=state_file, meters=meters, save=save, save_after=save_after,
                           save_every=save_every), local_addr=(host, port), allow_broadcast=True)
    tasks = [loop.create_task(_meter_loop(proto))]
    if state_file and save and (save_after or save_every):
        tasks.append(loop.create_task(_autosave_loop(proto)))
    stop = asyncio.Event()
    if handle_signals:
        _install_signals(loop, proto, stop)
    if ready is not None:
        ready.set_result((transport.get_extra_info("sockname")[1], proto))
    try:
        await stop.wait()
    finally:
        for t in tasks:
            t.cancel()
        transport.close()
        proto.write_state("exit")                         # like the mixer, keep the state over a restart
