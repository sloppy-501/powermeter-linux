# SPDX-License-Identifier: GPL-3.0-or-later
"""Energieeinstellungen des Systems, alle mit den normalen Rechten des angemeldeten Benutzers.

Die App fragt nirgends nach einem Passwort: Was das System nur root erlaubt, steht hier nicht.
Energieprofil und Helligkeit kennt Linux nur einmal. Damit sie auf Akku und am Netz verschieden sein koennen,
merkt sich die App beide Werte, und der Messdienst ruft beim Umstecken "settings.py apply bat|ac" auf.
"""
import fcntl
import glob
import json
import os
import re
import socket
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import devices  # noqa: E402
import measure  # noqa: E402
from gi.repository import Gio, GLib  # noqa: E402

BAT, AC = SOURCES = ("bat", "ac")
POWER = "org.cinnamon.settings-daemon.plugins.power"
SESSION = "org.cinnamon.SessionManager"
PROFILES = [(n, "/" + n.replace(".", "/"), n) for n in ("org.freedesktop.UPower.PowerProfiles", "net.hadess.PowerProfiles")]
LOGIND = ("org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager")
UPOWER = ("org.freedesktop.UPower", "/org/freedesktop/UPower", "org.freedesktop.UPower")
NM = devices.NM
NM_LINK = "org.freedesktop.NetworkManager.Settings.Connection"
SYSTEM = Gio.BusType.SYSTEM


def source():
    """BAT, wenn der Laptop gerade vom Akku lebt, sonst AC."""
    # Dieselbe Regel wie im Messdienst
    for d in glob.glob(devices.SYS + "/class/power_supply/*"):
        if devices.text(d + "/type") == "Battery" and devices.text(d + "/scope") != "Device":
            return BAT if devices.text(d + "/status") == "Discharging" else AC
    return AC


# ---------- Werte, die Linux nicht nach Stromquelle trennt ----------
def store_path():
    return os.path.join(measure.folder(), "einstellungen.json")


def valid(data):
    """Prueft die gespeicherten Werte streng: {"bat": {...}, "ac": {...}}"""
    out = {s: {} for s in SOURCES}
    for s in SOURCES:
        d = data.get(s) if isinstance(data, dict) else None
        if isinstance(d, dict):
            if isinstance(d.get("profil"), str) and re.fullmatch(r"[a-z-]{1,40}", d["profil"]):
                out[s]["profil"] = d["profil"]
            v = d.get("helligkeit")
            if isinstance(v, (int, float)) and not isinstance(v, bool) and 0.01 <= v <= 1:
                out[s]["helligkeit"] = float(v)
    return out


def load_store():
    try:
        with open(store_path()) as f:
            return valid(json.loads(f.read(10000)))
    except (OSError, ValueError, RecursionError):
        return valid({})


def save_store(data):
    path = store_path()
    if not any(data.values()):
        if os.path.exists(path):
            os.remove(path)
        return
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    with open(path + ".neu", "w") as f:
        json.dump(data, f)
    os.replace(path + ".neu", path)


class Setting:
    """Eine Einstellung. split: fuer Akku und Netz getrennt. Lesen liefert None, wenn es sie hier nicht gibt."""
    split = False

    def get(self, src=None):
        raise NotImplementedError

    def set(self, value, src=None):
        """Liefert True, wenn das System die Aenderung angenommen hat."""
        raise NotImplementedError

    def reset(self, src=None):
        return self.standard is None or self.set(self.standard, src)

    standard = None

    def state(self):
        """Alles, was "Rueckgaengig" wiederherstellen muss."""
        return [self.get(s) for s in (SOURCES if self.split else (None,))]

    def restore(self, state):
        for s, v in zip(SOURCES if self.split else (None,), state):
            if v is not None and self.get(s) != v:
                self.set(v, s)


class Desktop(Setting):
    """Schluessel in den Einstellungen von Cinnamon, meist je einer fuer Akku und Netz."""

    def __init__(self, schema, keys):
        self.split = isinstance(keys, dict)
        self.keys = keys if self.split else {None: keys}
        found = Gio.SettingsSchemaSource.get_default()
        found = found and found.lookup(schema, True)
        self.conf = Gio.Settings.new(schema) if found and all(found.has_key(k) for k in self.keys.values()) else None

    def get(self, src=None):
        return self.conf.get_value(self.keys[src]).unpack() if self.conf else None

    def set(self, value, src=None):
        key = self.keys[src]
        ok = self.conf.set_value(key, GLib.Variant(self.conf.get_value(key).get_type_string(), value))
        Gio.Settings.sync()
        return ok

    def reset(self, src=None):
        self.conf.reset(self.keys[src])
        return True

    def state(self):
        return [self.conf and self.conf.get_user_value(k) for k in self.keys.values()]

    def restore(self, state):
        for k, v in zip(self.keys.values(), state):
            if v is None:
                self.conf.reset(k)
            else:
                self.conf.set_value(k, v)


class Stored(Setting):
    """Ein Wert, den Linux nur einmal kennt, hier mit je einem Wunsch fuer Akku und Netz."""
    split, key = True, ""

    def live(self):
        raise NotImplementedError

    def apply(self, value):
        raise NotImplementedError

    def get(self, src=None):
        now = self.live()
        return now if now is None or src == source() else load_store()[src].get(self.key, now)

    def set(self, value, src=None):
        data, other, now = load_store(), AC if src == BAT else BAT, self.live()
        if self.key not in data[other]:     # am anderen Ort soll alles so bleiben, wie es ist
            data[other][self.key] = now
        data[src][self.key] = value
        if data[BAT][self.key] == data[AC][self.key]:
            for s in SOURCES:
                data[s].pop(self.key)
        if src == source() and not self.apply(value):
            return False
        try:
            save_store(data)
        except OSError:
            return False
        return True

    def reset(self, src=None):
        if self.standard is not None:
            return self.set(self.standard, src)
        data = load_store()
        for s in SOURCES:
            data[s].pop(self.key, None)
        save_store(data)
        return True

    def state(self):
        return self.live(), {s: v.get(self.key) for s, v in load_store().items()}

    def restore(self, state):
        now, wanted = state
        data = load_store()
        for s in SOURCES:
            data[s].pop(self.key, None)
            if wanted[s] is not None:
                data[s][self.key] = wanted[s]
        save_store(data)
        if now is not None and self.live() != now:
            self.apply(now)


class Profile(Stored):
    """power-profiles-daemon: sparsam, ausgewogen, Leistung."""
    key, standard = "profil", "balanced"

    def __init__(self):
        self.target, self.choices = None, []
        for t in PROFILES:
            found = devices.get_property(SYSTEM, t, "Profiles")
            if found:
                self.target, self.choices = t, [p["Profile"] for p in found if isinstance(p.get("Profile"), str)]
                break

    def live(self):
        return devices.get_property(SYSTEM, self.target, "ActiveProfile") if self.target else None

    def apply(self, value):
        return value in self.choices and devices.set_property(SYSTEM, self.target, "ActiveProfile", GLib.Variant("s", value))


class Brightness(Stored):
    key = "helligkeit"

    def __init__(self):
        self.light = devices.screen()

    def live(self):
        return round(self.light.raw() / self.light.top, 3) if self.light.dir else None

    def apply(self, value):
        return self.light.set_raw(max(1, round(value * self.light.top)))


class KeyboardLight(Setting):
    """Stufen des Tastaturlichts, 0 ist aus."""

    def __init__(self):
        self.light = devices.keyboard()

    def get(self, src=None):
        return self.light.raw() if self.light.dir else None

    def set(self, value, src=None):
        return self.light.set_raw(value)


class Bluetooth(Setting):
    standard = True

    def get(self, src=None):
        return devices.bluetooth_on()

    def set(self, value, src=None):
        return devices.set_bluetooth(value)


class ChargeLimit(Setting):
    """Ladegrenze des Akkus ueber UPower, falls der Laptop sie unterstuetzt."""
    standard = False

    def __init__(self):
        self.target, self.end = None, 80
        r = devices.call(SYSTEM, *UPOWER, "EnumerateDevices", None)
        for path in (r.unpack()[0] if r else []):
            t = (UPOWER[0], path, UPOWER[0] + ".Device")
            if devices.get_property(SYSTEM, t, "Type") == 2 and devices.get_property(SYSTEM, t, "ChargeThresholdSupported"):
                self.target = t
                end = devices.get_property(SYSTEM, t, "ChargeEndThreshold")
                self.end = int(end) if isinstance(end, int) and 20 <= end < 100 else 80
                break

    def get(self, src=None):
        return devices.get_property(SYSTEM, self.target, "ChargeThresholdEnabled") if self.target else None

    def set(self, value, src=None):
        return devices.call(SYSTEM, *self.target, "EnableChargeThreshold", GLib.Variant("(b)", (value,))) is not None


class WifiSaving(Setting):
    """Energiesparen des WLANs, gespeichert in der aktiven Verbindung des NetworkManagers.

    Der NetworkManager uebernimmt es erst beim Verbinden. Deshalb wird die Verbindung dabei neu aufgebaut.
    """
    SECTION, KEY = "802-11-wireless", "powersave"

    def __init__(self):
        self.device = self.link = None
        self.name = devices.wifi_device()
        r = self.name and devices.call(SYSTEM, *NM, "GetDeviceByIpIface", GLib.Variant("(s)", (self.name,)))
        if not r:
            return
        self.device = r.unpack()[0]
        active = devices.get_property(SYSTEM, (NM[0], self.device, NM[0] + ".Device"), "ActiveConnection")
        if active and active != "/":
            self.link = devices.get_property(SYSTEM, (NM[0], active, NM[0] + ".Connection.Active"), "Connection")

    def profile(self):
        """Die Verbindung mit allen Datentypen, wie der NetworkManager sie liefert: {Abschnitt: {Name: Variant}}"""
        r = self.link and devices.call(SYSTEM, NM[0], self.link, NM_LINK, "GetSettings", None)
        if not r:
            return {}
        pairs = lambda v: [(e.get_child_value(0).get_string(), e.get_child_value(1)) for e in (v.get_child_value(i) for i in range(v.n_children()))]
        return {name: {k: x.get_variant() for k, x in pairs(part)} for name, part in pairs(r.get_child_value(0))}

    def driver(self):
        """Was gerade wirklich gilt, direkt vom Treiber (SIOCGIWPOWER)."""
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                r = fcntl.ioctl(s, 0x8B2D, struct.pack("16s16x", self.name.encode()[:15]))
            return not r[21]
        except OSError:
            return True     # so stellt Linux es ohne weitere Angaben ein

    def get(self, src=None):
        if not self.link:
            return None
        part = self.profile().get(self.SECTION)
        if part is None:
            return None
        v = part[self.KEY].unpack() if self.KEY in part else 0
        return {2: False, 3: True}.get(v, self.driver())

    def write(self, value):
        data = self.profile()
        if self.SECTION not in data:
            return False
        if value:
            data[self.SECTION][self.KEY] = GLib.Variant("u", value)
        else:
            data[self.SECTION].pop(self.KEY, None)
        # Das Passwort steht nicht dabei, der NetworkManager behaelt es
        if devices.call(SYSTEM, NM[0], self.link, NM_LINK, "Update", GLib.Variant("(a{sa{sv}})", (data,))) is None:
            return False
        return devices.call(SYSTEM, *NM, "ActivateConnection", GLib.Variant("(ooo)", (self.link, self.device, "/"))) is not None

    def set(self, value, src=None):
        return self.write(3 if value else 2)

    def reset(self, src=None):
        return not self.state()[0] or self.write(0)

    def state(self):
        part = self.profile().get(self.SECTION, {})
        return [part[self.KEY].unpack() if self.KEY in part else 0]

    def restore(self, state):
        if self.state() != state:
            self.write(state[0])


class OldSleepKind(Setting):
    """Aeltere Fassungen von Cinnamon kennen statt "suspend-action" nur diesen Schalter."""

    def __init__(self):
        self.old = Desktop(SESSION, "suspend-then-hibernate")

    def get(self, src=None):
        v = self.old.get()
        return None if v is None else "suspend-then-hibernate" if v else "suspend"

    def set(self, value, src=None):
        return self.old.set(value == "suspend-then-hibernate")

    def reset(self, src=None):
        return self.old.reset()

    def state(self):
        return self.old.state()

    def restore(self, state):
        self.old.restore(state)


def sleep_kind():
    """Wie Cinnamon schlaeft: nur Standby oder nach einer Weile Ruhezustand. Gilt fuer jeden Weg in den Schlaf."""
    new = Desktop(SESSION, "suspend-action")
    return new if new.conf else OldSleepKind()


def can(action):
    """Erlaubt das System diese Art zu schlafen ohne Passwort? action: Suspend, Hibernate, SuspendThenHibernate"""
    r = devices.call(SYSTEM, *LOGIND, "Can" + action, None)
    return bool(r) and r.unpack()[0] == "yes"


def pair(name):
    return Desktop(POWER, {s: name.format(w) for s, w in ((BAT, "battery"), (AC, "ac"))})


MAKERS = {
    "profil": Profile, "wlan": WifiSaving, "tastatur": KeyboardLight, "bluetooth": Bluetooth, "helligkeit": Brightness,
    "abdunkeln": lambda: pair("idle-dim-{}"), "aus": lambda: pair("sleep-display-{}"), "deckel": lambda: pair("lid-close-{}-action"),
    "leerlauf": lambda: pair("sleep-inactive-{}-timeout"), "schlafart": sleep_kind, "grenze": ChargeLimit,
}


def apply(src):
    """Ruft der Messdienst nach dem Umstecken auf."""
    wanted = load_store()[src]
    return all([MAKERS[key]().apply(value) for key, value in wanted.items()])


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "apply" or sys.argv[2] not in SOURCES:
        sys.exit("settings.py apply bat|ac")
    sys.exit(0 if apply(sys.argv[2]) else 1)
