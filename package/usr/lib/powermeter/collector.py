#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Messdienst: liest im Akkubetrieb alle 10 s Akku, Energiezaehler und Prozesse und speichert Joule je App und Bauteil.

Laeuft mit den Rechten des Benutzers. Die Energiezaehler liefert energy.py ueber /run/powermeter/energy.json."""
import collections
import configparser
import glob
import json
import os
import re
import signal
import sqlite3
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import measure  # noqa: E402
import timeline  # noqa: E402
from apps import NO_APP, SYSTEM, AppIndex, read, read_small  # noqa: E402

CPU, GPU, RAM, IO, DISPLAY, REST, DEVICES = range(7)
BUCKET = 300          # Sekunden je Datenbank-Zeile
KEEP_DAYS = 90
IDLE_MAX = {"base_cpu": 1.5, "base_ram": 1.0}   # Watt; mehr gilt nie als Leerlauf
DEFAULTS = {"intervall": 10, "bildschirm_min": 1.5, "bildschirm_max": 7.0,
            "wlan_leerlauf": 0.25, "wlan_joule_pro_mb": 0.15, "ssd_leerlauf": 0.05, "ssd_aktiv": 3.5}

SCHEMA = """
CREATE TABLE IF NOT EXISTS energy(ts INTEGER, app TEXT, hw INTEGER, joule REAL, PRIMARY KEY(ts, app, hw)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS total(ts INTEGER PRIMARY KEY, joule REAL, seconds REAL);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS battery(ts INTEGER PRIMARY KEY, percent REAL, wh REAL, ac INTEGER);
CREATE TABLE IF NOT EXISTS sleep(ts INTEGER PRIMARY KEY, until INTEGER, kind TEXT);
"""


OLD_DB = "/var/lib/powermeter/verbrauch.db"     # bis Version 0.5, damals lief der Messdienst als root


def folders():
    """(Ordner fuer den Verlauf, Ordner fuer den aktuellen Stand) des Benutzers."""
    home = os.path.expanduser("~")
    state = os.environ.get("XDG_STATE_HOME") or home + "/.local/state"
    run = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return state + "/powermeter", run + "/powermeter"


def load_config(path="/etc/powermeter.conf"):
    """Zahlenwerte aus der Konfiguration, bei Fehlern die Standardwerte."""
    cp, cfg = configparser.ConfigParser(), dict(DEFAULTS)
    try:
        cp.read(path)
        for k in DEFAULTS:
            cfg[k] = cp.getfloat("powermeter", k, fallback=DEFAULTS[k])
    except (configparser.Error, ValueError) as e:
        print("Konfiguration unlesbar, nutze Standardwerte:", e, file=sys.stderr)
    return cfg


def num(path, default=None):
    try:
        return float(read(path))
    except ValueError:
        return default


class Battery:
    def __init__(self, root):
        self.dir = next((d for d in sorted(glob.glob(root + "/sys/class/power_supply/*"))
                         if read(d + "/type").strip() == "Battery" and read(d + "/scope").strip() != "Device"), None)

    def read(self):
        if not self.dir:
            return None
        g = lambda n: num(f"{self.dir}/{n}")
        status = read(self.dir + "/status").strip()
        volt = (g("voltage_now") or 0) / 1e6
        nominal = (g("voltage_min_design") or 0) / 1e6 or volt
        watt = g("power_now")
        watt = watt / 1e6 if watt is not None else abs(g("current_now") or 0) / 1e6 * volt
        now, full = g("energy_now"), g("energy_full")
        if now is not None:
            now, full = now / 1e6, (full or 0) / 1e6
        else:
            now, full = (g("charge_now") or 0) / 1e6 * nominal, (g("charge_full") or 0) / 1e6 * nominal
        percent = g("capacity")
        if percent is None:
            percent = now / full * 100 if full else 0
        return {"status": status, "watt": abs(watt), "now": now, "full": full, "percent": percent}


class Energy:
    """Energiezaehler des Prozessors, so wie energy.py sie alle 2 s weitergibt."""

    def __init__(self, root=""):
        self.path, self.last = root + "/run/powermeter/energy.json", None

    def read(self, now=None):
        """(Zeitpunkt, {Name: Joule}) oder None, wenn es keine frischen Werte gibt."""
        try:
            d = json.loads(read(self.path))
            when, joule = float(d["time"]), {k: float(v) for k, v in d["joule"].items()}
        except (ValueError, KeyError, TypeError, AttributeError):
            return None
        return (when, joule) if -1 < (now or time.monotonic()) - when < 10 else None

    def delta(self, now, dt):
        """Joule je Zaehler in den letzten dt Sekunden, umgerechnet auf genau diese Dauer."""
        old, self.last = self.last, self.read(now)
        if not old or not self.last or self.last[0] <= old[0]:
            return {}
        k = dt / (self.last[0] - old[0])
        return {n: (j - old[1][n]) * k for n, j in self.last[1].items() if j >= old[1].get(n, j + 1)}


class Processes:
    def __init__(self, root, index):
        self.root, self.index = root, index
        self.reset()
        self.names = {}

    def reset(self):
        self.cpu, self.io, self.gpu, self.fds, self.busy = {}, {}, {}, {}, None

    def scan(self):
        procs, ticks = {}, {}
        for e in os.listdir(self.root + "/proc"):
            if not e.isdigit():
                continue
            s = read(f"{self.root}/proc/{e}/stat")
            end = s.rfind(")")
            if end < 0:
                continue
            f = s[end + 2:].split()
            pid = int(e)
            procs[pid] = (s[s.find("(") + 1:end], int(f[1]))
            ticks[(pid, f[19])] = int(f[11]) + int(f[12])
        return procs, ticks

    def total_busy(self):
        line = read(self.root + "/proc/stat").split("\n", 1)[0].split()[1:]
        v = [int(x) for x in line[:8]] + [0] * 8
        return v[0] + v[1] + v[2] + v[5] + v[6]

    def app(self, key, procs):
        comm = procs[key[0]][0]
        cached = self.names.get(key)
        if not cached or cached[0] != comm:
            cached = self.names[key] = (comm, self.index.classify(key[0], procs, self.root))
        return cached[1]

    def drm(self, pid, key):
        """GPU-Zeit (ns) je DRM-Client eines Prozesses. Die Dateiliste wird nur jede Minute neu gesucht."""
        now = time.monotonic()
        cached = self.fds.get(key)
        d = f"{self.root}/proc/{pid}"
        if not cached or now - cached[0] > 60:
            found = []
            try:
                for fd in os.listdir(d + "/fd"):
                    try:
                        if os.readlink(f"{d}/fd/{fd}").startswith("/dev/dri/"):
                            found.append(fd)
                    except OSError:
                        pass
            except OSError:
                pass
            cached = self.fds[key] = (now, found)
        out = {}
        for fd in cached[1]:
            t = read(f"{d}/fdinfo/{fd}")
            m = re.search(r"^drm-client-id:\s*(\d+)", t, re.M)
            if m:
                out[m.group(1)] = sum(int(x) for x in re.findall(r"^drm-engine-(?!capacity)[\w-]+:\s*(\d+) ns", t, re.M))
        return out

    def sample(self):
        """Seit der letzten Messung: Anteile je App fuer CPU-Zeit, GPU-Zeit und Laufwerkszugriffe."""
        procs, ticks = self.scan()
        busy = self.total_busy()
        first = self.busy is None
        cpu, gpu, disk, clients = {}, {}, {}, {}
        known = 0
        for key, t in ticks.items():
            d = t - self.cpu.get(key, t if first else 0)
            if d <= 0 and not first:
                continue
            pid = key[0]
            app = self.app(key, procs)
            if d > 0:
                cpu[app] = cpu.get(app, 0) + d
                known += d
            m = re.findall(r"^(?:read|write)_bytes: (\d+)", read(f"{self.root}/proc/{pid}/io"), re.M)
            if m:
                b = sum(map(int, m))
                old = self.io.get(key, b if first else 0)
                if b > old:
                    disk[app] = disk.get(app, 0) + b - old
                self.io[key] = b
            for cid, ns in self.drm(pid, key).items():
                clients[cid] = (app, ns)
        for cid, (app, ns) in clients.items():
            old = self.gpu.get(cid, ns if first else 0)
            if ns > old:
                gpu[app] = gpu.get(app, 0) + ns - old
            self.gpu[cid] = ns
        # Kurzlebige Prozesse, die zwischen zwei Messungen starten und enden
        if not first and busy - self.busy > known:
            cpu[SYSTEM] = cpu.get(SYSTEM, 0) + busy - self.busy - known
        self.cpu, self.busy = ticks, busy
        for cache in (self.io, self.names, self.fds):
            for k in [k for k in cache if k not in ticks]:
                del cache[k]
        return cpu, gpu, disk


class Collector:
    def __init__(self, root="", state=None, run=None, config="/etc/powermeter.conf", index=None, old=OLD_DB):
        self.root = root
        state, self.run_dir = state or folders()[0], run or folders()[1]
        self.cfg = load_config(config)
        self.cfg["intervall"] = max(5, self.cfg["intervall"])      # die Energiezaehler kommen alle 2 s
        self.home, self.fixed_dir, self.last_display = None, None, None
        self.values, self.keys, self.pending = {}, (None, 0.0), {}
        for d in (state, self.run_dir):
            os.makedirs(d, mode=0o700, exist_ok=True)
        self.adopt(old, state + "/verbrauch.db")
        self.db = sqlite3.connect(state + "/verbrauch.db", timeout=20)
        self.db.executescript(SCHEMA)
        with self.db:  # frueher hiess das eigene Fenster "gui", dann "Stromverbrauch"
            self.db.execute("INSERT INTO energy SELECT ts, 'Powermeter', hw, SUM(joule) FROM energy "
                            "WHERE app IN ('gui', 'Stromverbrauch') GROUP BY ts, hw "
                            "ON CONFLICT DO UPDATE SET joule=joule+excluded.joule")
            self.db.execute("DELETE FROM energy WHERE app IN ('gui', 'Stromverbrauch')")
        self.meta = dict(self.db.execute("SELECT key, value FROM meta"))
        self.battery, self.energy = Battery(root), Energy(root)
        self.index = index or AppIndex()
        self.procs = Processes(root, self.index)
        self.base = {k: float(self.meta[k]) for k in ("base_cpu", "base_ram") if k in self.meta}
        self.avg = float(self.meta.get("avg_watt", 0)) or None
        self.prev = None
        self.recent = collections.deque()      # die letzten 5 Minuten in Schritten von etwa 10 s
        self.clock, self.stored = None, (0, 0, None)     # fuer die Zeitleiste: letzte Messung, letzter gespeicherter Akkustand
        self.naps, self.checks = [], []
        self.source, self.tries = self.meta.get("quelle"), 0
        self.journal = (lambda *_: "") if root else timeline.run
        self.clear()

    @staticmethod
    def adopt(old, new):
        """Uebernimmt einmalig den Verlauf, den der Messdienst bis Version 0.5 als root gefuehrt hat."""
        if os.path.exists(new) or not os.access(old, os.R_OK):
            return
        try:
            source, target = sqlite3.connect(f"file:{old}?mode=ro", uri=True), sqlite3.connect(new + ".neu")
            source.backup(target)
            source.close()
            target.close()
            os.replace(new + ".neu", new)
        except (sqlite3.Error, OSError) as e:
            print("Alter Verlauf nicht lesbar:", e, file=sys.stderr)
            if os.path.exists(new + ".neu"):
                os.remove(new + ".neu")

    def clear(self):
        self.measured, self.guessed, self.joule, self.seconds = {}, {}, 0.0, 0.0

    # ---------- Einzelne Bauteile ----------
    def screen_on(self):
        for d in glob.glob(self.root + "/sys/class/drm/card*-eDP-*"):
            if read(d + "/dpms").strip() == "Off" or read(d + "/enabled").strip() == "disabled":
                return False
        return True

    def display_watt(self):
        if not self.screen_on():
            return 0.0
        for d in glob.glob(self.root + "/sys/class/backlight/*"):
            top = num(d + "/max_brightness", 0)
            if top:
                return measure.display_watt(self.values, self.cfg, num(d + "/brightness", top) / top)
        return (self.cfg["bildschirm_min"] + self.cfg["bildschirm_max"]) / 2

    @property
    def user_dir(self):
        return self.fixed_dir or measure.folder(self.home)  # jedes Mal neu, das Fenster zieht den alten Ordner um

    @user_dir.setter
    def user_dir(self, path):
        self.fixed_dir = path

    def load_values(self):
        """Uebernimmt die Ergebnisse der Messreihe, die das Fenster im Benutzerordner ablegt."""
        try:
            self.values = measure.valid(json.loads(read_small(self.user_dir + "/messwerte.json")))
        except (ValueError, RecursionError):
            self.values = {}

    def devices_watt(self):
        """Tastaturlicht, Bluetooth, Webcam und Ton: gemessener Wert, solange das Teil gerade an ist."""
        v, r, watt = self.values, self.root + "/sys", 0.0
        for d in glob.glob(r + "/class/leds/*kbd_backlight*"):
            top = num(d + "/max_brightness", 0)
            if "tastatur" in v and top and self.keyboard_lit(d):
                watt += measure.watt_at(v["tastatur"], num(d + "/brightness", 0) / top)
        if v.get("bluetooth") and any(read(d + "/type").strip() == "bluetooth" and read(d + "/soft").strip() == "0"
                                      and read(d + "/hard").strip() == "0" for d in glob.glob(r + "/class/rfkill/rfkill*")):
            watt += v["bluetooth"]
        if v.get("ton") and any("RUNNING" in read(p) for p in glob.glob(self.root + "/proc/asound/card*/pcm*p/sub*/status")):
            watt += v["ton"]
        if v.get("webcam"):
            for d in glob.glob(r + "/class/video4linux/video*/device"):
                power = os.path.dirname(os.path.realpath(d)) + "/power/"
                if read(power + "control").strip() == "auto" and read(power + "runtime_status").strip() == "active":
                    watt += v["webcam"]
                    break
        return watt

    def keyboard_lit(self, d):
        """Dell schaltet das Licht nach stop_timeout ohne Tastendruck ab, meldet das aber nicht. Tasten zaehlt der Kernel."""
        m = re.match(r"(\d+)([smhd])$", read(d + "/stop_timeout").strip())
        if not m:
            return True
        count = sum(int(x) for line in read(self.root + "/proc/interrupts").splitlines() if "i8042" in line
                    for x in line.split(":", 1)[1].split() if x.isdigit())
        now = time.monotonic()
        if count != self.keys[0]:
            self.keys = (count, now)
        return now - self.keys[1] <= int(m.group(1)) * {"s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]

    def counters(self):
        net = 0
        wifi = False
        for d in glob.glob(self.root + "/sys/class/net/*"):
            if os.path.isdir(d + "/wireless") and read(d + "/operstate").strip() == "up":
                wifi = True
                net += num(d + "/statistics/rx_bytes", 0) + num(d + "/statistics/tx_bytes", 0)
        ms = size = 0
        for d in glob.glob(self.root + "/sys/block/nvme*") + glob.glob(self.root + "/sys/block/sd*"):
            f = read(d + "/stat").split()
            if len(f) > 9 and read(d + "/removable").strip() != "1":
                ms += int(f[9])
                size += (int(f[2]) + int(f[6])) * 512
        return wifi, net, ms, size

    def nvidia(self):
        for d in glob.glob(self.root + "/sys/bus/pci/devices/*"):
            if read(d + "/vendor").strip() == "0x10de" and read(d + "/class").startswith("0x03"):
                return read(d + "/power/runtime_status").strip() or "unbekannt"
        return None

    def floor(self, name, watt, dt):
        """Gelernter Leerlaufwert: kleinster bisheriger Wert, der sehr langsam wieder steigen darf."""
        old = self.base.get(name)
        old = IDLE_MAX[name] if old is None else old * (1 + 0.02 * dt / 3600)
        self.base[name] = min(old, watt, IDLE_MAX[name])
        return self.base[name]

    @staticmethod
    def spread(target, hw, joule, shares):
        s = sum(shares.values())
        if joule <= 0:
            return
        for app, v in (shares.items() if s else [(NO_APP, 1)]):
            target[(app, hw)] = target.get((app, hw), 0) + joule * v / (s or 1)

    # ---------- Ablauf ----------
    def step(self, clock=None, wall=None):
        """Eine Messung. Liefert True im Akkubetrieb."""
        mono, boot = clock or (time.monotonic(), time.clock_gettime(time.CLOCK_BOOTTIME))
        wall = wall or time.time()
        self.load_values()
        bat = self.battery.read()
        on_battery = bool(bat) and bat["status"] == "Discharging"
        if on_battery:
            dt = mono - self.prev["mono"] if self.prev else 0
            rapl, extra, shares = self.energy.delta(mono, dt), self.counters(), self.procs.sample()
            if self.prev:
                slept = (boot - self.prev["boot"]) - dt > 2
                if 0 < dt < 120 and not slept:
                    self.account(dt, bat, rapl, shares, extra, mono)
                else:
                    self.procs.reset()
                    self.pending = {}
                    self.procs.sample()
            self.prev = {"mono": mono, "boot": boot, "extra": extra}
        elif self.prev:
            self.flush(wall)
            self.prev, self.energy.last, self.pending = None, None, {}
            self.procs.reset()
        if bat and not on_battery and (bat["status"] in ("Full", "Not charging") or bat["percent"] >= 95):
            self.meta["last_full"] = str(int(wall))
        self.watch(bat, mono, boot, wall)
        self.write_status(bat, on_battery, wall, mono)
        return on_battery

    # ---------- Zeitleiste ----------
    def watch(self, bat, mono, boot, wall):
        """Haelt den Akkustand fest und bemerkt, wenn der Laptop seit der letzten Messung geschlafen hat."""
        if not bat or not bat["full"]:
            return
        old, new = self.clock, (int(wall), min(100, bat["now"] / bat["full"] * 100), bat["now"], int(bat["status"] != "Discharging"))
        self.clock = (mono, boot, new)
        slept = old and (boot - old[1]) - (mono - old[0]) > 5
        if slept or old and old[2][3] != new[3]:
            self.keep(old[2])
            self.keep(new)
        elif new[0] - self.stored[0] >= BUCKET or abs(new[1] - self.stored[1]) >= 0.5:
            self.keep(new)
        if slept:
            self.naps.append((old[2][0], new[0]))
            # UPower schreibt seinen Verlauf erst bis zu 10 Minuten spaeter
            self.checks = [mono, mono + 60, mono + 900]
        if self.checks and mono >= self.checks[0]:
            self.checks.pop(0)
            self.find_sleeps(self.naps[0][0] - 60, final=not self.checks)

    def keep(self, point):
        self.stored = point
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO battery VALUES(?,?,?,?)", point)

    def find_sleeps(self, since, final=False):
        phases = timeline.sleeps(since, self.journal)
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO sleep VALUES(?,?,?)", phases)
            if final:
                for a, b in self.naps:      # ohne Zugriff auf das Systemprotokoll ist nur die Dauer bekannt
                    if not self.db.execute("SELECT 1 FROM sleep WHERE ts<? AND until>?", (b, a)).fetchone():
                        self.db.execute("INSERT OR REPLACE INTO sleep VALUES(?,?,'sleep')", (a, b))
                self.naps = []
                # Wechselt der Laptop vom Standby in den Ruhezustand, wacht er kurz auf. Vielleicht hat UPower dabei gemessen.
                known = timeline.upower(self.root, self.battery.dir)
                for (_a, end, _k), (start, _b, _l) in zip(phases, phases[1:]):
                    if start - end < 30:
                        self.db.executemany("INSERT OR IGNORE INTO battery VALUES(?,?,NULL,?)", [p for p in known if end <= p[0] <= start + 5])

    def backfill(self, wall=None):
        """Beim Start: Schlafphasen nachtragen, die der Messdienst nicht erlebt hat, ebenso den Akkustand aus dieser Zeit."""
        wall = wall or time.time()
        since = max(float(self.meta.get("sleep_seen", 0)) - 86400, wall - KEEP_DAYS * 86400)
        self.find_sleeps(since)
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO sleep VALUES(?,?,?)", [p for p in timeline.offs(self.journal) if p[0] >= since])
            first, last = self.db.execute("SELECT min(ts), max(ts) FROM battery").fetchone()
            self.db.executemany("INSERT OR IGNORE INTO battery VALUES(?,?,NULL,?)",
                                [p for p in timeline.upower(self.root, self.battery.dir) if first is None or not first <= p[0] <= last])
        self.meta["sleep_seen"] = str(int(wall))

    def account(self, dt, bat, rapl, shares, extra, mono):
        """Verbucht eine Messung, einmal fuer die Datenbank und einmal fuer die letzten 5 Minuten."""
        measured, guessed = self.estimate(dt, bat, rapl, shares, extra)
        for total, part in ((self.measured, measured), (self.guessed, guessed)):
            for k, v in part.items():
                total[k] = total.get(k, 0) + v
        self.recent.append((mono, dt, bat["watt"] * dt, measured, guessed))

    def live(self, mono):
        while self.recent and mono - self.recent[0][0] >= 299:
            self.recent.popleft()
        m, g = {}, {}
        for _t, _dt, _j, part_m, part_g in self.recent:
            for total, part in ((m, part_m), (g, part_g)):
                for k, v in part.items():
                    total[k] = total.get(k, 0) + v
        rows = self.balance(m, g, sum(r[2] for r in self.recent))
        listed = lambda parts: [[a, h, round(j, 4)] for (a, h), j in parts.items()]
        return {"rows": listed(rows), "bars": [[round(mono - r[0], 2), r[2], r[1], listed(self.balance(r[3], r[4], r[2]))] for r in self.recent]}

    @staticmethod
    def balance(measured, guessed, total):
        """Gleicht die Summe mit dem Akku ab: erst die geschaetzten Teile kuerzen, der Rest wird "Uebriges"."""
        m, g = sum(measured.values()), sum(guessed.values())
        fm = min(1, total / m) if m else 1
        left = max(0, total - m * fm)
        fg = min(1, left / g) if g else 1
        rows = {k: v * fm for k, v in measured.items()}
        for k, v in guessed.items():
            rows[k] = rows.get(k, 0) + v * fg
        if left - g * fg > 1e-6:
            rows[(NO_APP, REST)] = left - g * fg
        return {k: v for k, v in rows.items() if v > 0}

    def estimate(self, dt, bat, rapl, shares, extra):
        cpu, gpu, disk = shares
        measured, guessed = {}, {}
        self.joule += bat["watt"] * dt
        self.seconds += dt
        a = min(1, dt / 600)
        display = self.display_watt()
        if self.avg is not None and self.last_display is not None:
            # Hellere oder dunklere Anzeige wirkt sofort auf die Restlaufzeit, statt erst nach 10 Minuten
            self.avg = max(0.5, self.avg + display - self.last_display)
        self.last_display = display
        self.avg = bat["watt"] if self.avg is None else self.avg + a * (bat["watt"] - self.avg)
        # Verluste der Spannungswandler: Was der Akku je gezaehltem Joule zusaetzlich liefert
        loss = 1 + self.values.get("verlust", 0)
        if "package-0" in rapl:
            g = rapl.get("uncore", 0)
            c = max(0, rapl["package-0"] - g)
            idle = self.floor("base_cpu", c / dt, dt) * dt
            self.spread(measured, CPU, min(idle, c) * loss, {NO_APP: 1})
            self.spread(measured, CPU, (c - idle) * loss, cpu)
            self.spread(measured, GPU, g * loss, gpu)
        if "dram" in rapl:
            r = rapl["dram"]
            idle = self.floor("base_ram", r / dt, dt) * dt
            self.spread(measured, RAM, min(idle, r) * loss, {NO_APP: 1})
            self.spread(measured, RAM, (r - idle) * loss, cpu)
        wifi, net, ms, size = extra
        _, net0, ms0, size0 = self.prev["extra"]
        c, v = self.cfg, self.values
        fixed = c["ssd_leerlauf"] * dt
        if wifi:
            fixed += v.get("wlan", c["wlan_leerlauf"]) * dt + max(0, net - net0) / 1e6 * v.get("wlan_joule_pro_mb", c["wlan_joule_pro_mb"])
        self.spread(guessed, IO, fixed, {NO_APP: 1})
        # Arbeitszeit der SSD: Der Zaehler des Kernels verpasst kurze Zugriffe, deshalb zaehlt mindestens die Datenmenge
        busy = max(ms - ms0, (size - size0) / 1e3 / max(200, v.get("ssd_tempo", 2000)), 0) / 1000
        self.spread(guessed, IO, min(dt, busy) * v.get("ssd_aktiv", c["ssd_aktiv"]), self.disk_shares(disk, size - size0))
        self.spread(guessed, DEVICES, self.devices_watt() * dt, {NO_APP: 1})
        self.spread(guessed, DISPLAY, display * dt, {NO_APP: 1})
        return measured, guessed

    def disk_shares(self, own, total):
        """Verteilt die Zugriffe der SSD auf die Apps. Was keine eigene App verursacht hat, gehoert zu den Systemdiensten.

        Geschriebenes landet oft erst Sekunden spaeter auf der SSD, deshalb bleibt ein Rest fuer die naechsten Messungen."""
        for app, n in own.items():
            self.pending[app] = self.pending.get(app, 0) + n
        known = sum(self.pending.values())
        k = min(1, max(0, total) / known) if known else 0
        shares = {app: n * k for app, n in self.pending.items()}
        shares[SYSTEM] = shares.get(SYSTEM, 0) + max(0, total - known)
        self.pending = {app: n * (1 - k) * 0.9 for app, n in self.pending.items() if n * (1 - k) > 4096}
        return shares if sum(shares.values()) else {SYSTEM: 1}

    def flush(self, wall=None):
        """Schreibt das Aufgelaufene in die Datenbank."""
        wall = wall or time.time()
        if self.joule > 0:
            t = self.joule
            rows = self.balance(self.measured, self.guessed, t)
            ts = int(wall // BUCKET * BUCKET)
            with self.db:
                self.db.executemany("INSERT INTO energy VALUES(?,?,?,?) ON CONFLICT DO UPDATE SET joule=joule+excluded.joule",
                                    [(ts, a, h, j) for (a, h), j in rows.items()])
                self.db.execute("INSERT INTO total VALUES(?,?,?) ON CONFLICT DO UPDATE SET joule=joule+excluded.joule, seconds=seconds+excluded.seconds",
                                (ts, t, self.seconds))
        self.meta.update({k: str(v) for k, v in self.base.items()})
        if self.avg:
            self.meta["avg_watt"] = str(self.avg)
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO meta VALUES(?,?)", list(self.meta.items()))
        self.clear()

    def prune(self):
        old = int(time.time()) - KEEP_DAYS * 86400
        with self.db:
            self.db.execute("DELETE FROM energy WHERE ts<?", (old,))
            self.db.execute("DELETE FROM total WHERE ts<?", (old,))
            self.db.execute("DELETE FROM battery WHERE ts<?", (old,))
            self.db.execute("DELETE FROM sleep WHERE ts<?", (old,))

    def write_status(self, bat, on_battery, wall, mono):
        s = {"time": wall, "on_battery": on_battery, "battery": bat, "avg_watt": self.avg,
             "last_full": float(self.meta.get("last_full", 0)), "nvidia": self.nvidia(),
             "rapl": sorted(self.energy.last[1]) if self.energy.last else [], "measured": sorted(self.values),
             "live": self.live(mono)}
        tmp = self.run_dir + "/status.json.neu"
        with open(tmp, "w") as f:
            json.dump(s, f)
        os.replace(tmp, self.run_dir + "/status.json")

    # ---------- Einstellungen je Stromquelle ----------
    def wishes(self):
        return os.path.exists(self.user_dir + "/einstellungen.json")

    def follow(self, on, run=subprocess.run):
        """Nach dem Umstecken, auch wenn der Laptop dabei aus war: Energieprofil und Helligkeit wie im Fenster gewaehlt."""
        src = "bat" if on else "ac"
        if src == self.source:
            return
        if self.wishes():
            try:
                done = run([sys.executable, "-I", os.path.join(os.path.dirname(os.path.abspath(__file__)), "settings.py"), "apply", src],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30).returncode == 0
            except (OSError, subprocess.SubprocessError):
                done = False
            self.tries += 1
            if not done and self.tries < 3:     # kurz nach dem Anmelden ist manches noch nicht bereit
                return
        self.source, self.tries = src, 0
        self.meta["quelle"] = src
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO meta VALUES('quelle', ?)", (src,))

    def rest(self, seconds, on):
        """Pause bis zur naechsten Messung. Sind Einstellungen je Stromquelle gespeichert, endet sie beim Umstecken."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            time.sleep(min(3, max(0, end - time.monotonic())) if self.wishes() else max(0, end - time.monotonic()))
            bat = self.battery.read() if self.wishes() else None
            if bat and (bat["status"] == "Discharging") != on:
                return

    def loop(self):
        def stop(*_):
            raise SystemExit

        signal.signal(signal.SIGTERM, stop)
        last_flush = last_day = 0.0
        try:
            self.backfill()
            while True:
                on = self.step()
                now = time.monotonic()
                if not last_flush or now - last_flush >= 60:
                    if on or not last_flush:
                        self.flush()
                    last_flush = now
                if not last_day or now - last_day > 86400:
                    self.prune()
                    last_day = now
                if self.index.refresh():
                    self.procs.names = {}
                self.follow(on)
                self.rest(self.cfg["intervall"] if on else 20, on)
        except (SystemExit, KeyboardInterrupt):
            pass
        finally:
            if self.clock:
                self.keep(self.clock[2])
            self.flush()


if __name__ == "__main__":
    os.umask(0o077)
    Collector().loop()
