# SPDX-License-Identifier: GPL-3.0-or-later
"""Schaltet Bauteile fuer die Messreihe, alles mit den normalen Rechten des angemeldeten Benutzers.

Als Programm gestartet ist es die Sicherung: Es wartet, bis das Fenster fertig ist (oder abstuerzt),
und stellt dann den urspruenglichen Zustand wieder her.
"""
import glob
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import wave

from gi.repository import Gio, GLib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from i18n import T  # noqa: E402
from measure import Test  # noqa: E402

NM = ("org.freedesktop.NetworkManager", "/org/freedesktop/NetworkManager", "org.freedesktop.NetworkManager")
MUFFIN = ("org.cinnamon.Muffin.DisplayConfig", "/org/cinnamon/Muffin/DisplayConfig", "org.cinnamon.Muffin.DisplayConfig")

SYS = "/sys"        # fuer die Tests austauschbar


def text(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except (OSError, UnicodeDecodeError):
        return ""


def number(path):
    try:
        return int(text(path))
    except ValueError:
        return 0


def call(kind, name, path, iface, method, args):
    try:
        return Gio.bus_get_sync(kind).call_sync(name, path, iface, method, args, None, Gio.DBusCallFlags.NONE, 5000, None)
    except GLib.Error:
        return None


def get_property(kind, target, prop):
    r = call(kind, target[0], target[1], "org.freedesktop.DBus.Properties", "Get", GLib.Variant("(ss)", (target[2], prop)))
    return r.unpack()[0] if r else None


def set_property(kind, target, prop, value):
    return call(kind, target[0], target[1], "org.freedesktop.DBus.Properties", "Set",
                GLib.Variant("(ssv)", (target[2], prop, value))) is not None


class Light:
    """Bildschirm- oder Tastaturbeleuchtung ueber logind."""

    def __init__(self, subsystem, pattern):
        self.subsystem = subsystem
        self.dir = next((d for d in sorted(glob.glob(f"{SYS}/class/{subsystem}/{pattern}")) if number(d + "/max_brightness")), None)
        self.top = number(self.dir + "/max_brightness") if self.dir else 0

    def raw(self):
        return number(self.dir + "/brightness") if self.dir else 0

    def set_raw(self, value):
        return bool(self.dir) and call(
            Gio.BusType.SYSTEM, "org.freedesktop.login1", "/org/freedesktop/login1/session/auto", "org.freedesktop.login1.Session",
            "SetBrightness", GLib.Variant("(ssu)", (self.subsystem, os.path.basename(self.dir), int(value)))) is not None


def screen():
    return Light("backlight", "*")


def keyboard():
    return Light("leds", "*kbd_backlight*")


def screen_power(on):
    return set_property(Gio.BusType.SESSION, MUFFIN, "PowerSaveMode", GLib.Variant("i", 0 if on else 3))


def wifi_enabled():
    return get_property(Gio.BusType.SYSTEM, NM, "WirelessEnabled")


def set_wifi(on):
    return set_property(Gio.BusType.SYSTEM, NM, "WirelessEnabled", GLib.Variant("b", on))


def wifi_device():
    return next((os.path.basename(d) for d in glob.glob(SYS + "/class/net/*") if os.path.isdir(d + "/wireless")), None)


def gateway(dev):
    for line in text("/proc/net/route").splitlines()[1:]:
        f = line.split()
        if f[0] == dev and f[1] == "00000000":
            return socket.inet_ntoa(struct.pack("<I", int(f[2], 16)))
    return None


def bluetooth_on():
    """True/False, None ohne Bluetooth."""
    d = [d for d in glob.glob(SYS + "/class/rfkill/rfkill*") if text(d + "/type") == "bluetooth"]
    return None if not d else all(text(x + "/soft") == "0" and text(x + "/hard") == "0" for x in d)


def set_bluetooth(on):
    try:
        with open("/dev/rfkill", "wb", buffering=0) as f:
            f.write(struct.pack("<IBBBB", 0, 2, 3, 0 if on else 1, 0))   # Typ Bluetooth, alle aendern
    except OSError:
        return False
    time.sleep(0.2)
    return bluetooth_on() is on


def disk_bytes():
    n = 0
    for d in glob.glob("/sys/block/nvme*") + glob.glob("/sys/block/sd*"):
        f = text(d + "/stat").split()
        if len(f) > 9 and text(d + "/removable") != "1":
            n += (int(f[2]) + int(f[6])) * 512
    return n


def keyboard_timeout():
    """Sekunden, nach denen das Tastaturlicht von selbst ausgeht (Dell), None wenn unbekannt."""
    k = keyboard()
    t = text(k.dir + "/stop_timeout") if k.dir else ""
    unit = {"s": 1, "m": 60, "h": 3600, "d": 86400}.get(t[-1:])
    return int(t[:-1]) * unit if unit and t[:-1].isdigit() else None


class Guard:
    """Merkt sich den Zustand und stellt ihn wieder her, auch wenn das Fenster abstuerzt."""

    def __init__(self):
        state = {"screen": screen().raw(), "keyboard": keyboard().raw(), "wifi": wifi_enabled(), "bluetooth": bluetooth_on()}
        self.proc = subprocess.Popen([sys.executable, "-I", os.path.join(HERE, "devices.py"), json.dumps(state)],
                                     stdin=subprocess.PIPE, start_new_session=True)

    def restore(self):
        if self.proc:
            self.proc.stdin.close()
            try:
                self.proc.wait(25)
            except subprocess.TimeoutExpired:
                pass
            self.proc = None


def restore(state):
    screen_power(True)
    if state["screen"]:
        screen().set_raw(state["screen"])
    keyboard().set_raw(state["keyboard"])
    if state["bluetooth"] is not None and bluetooth_on() != state["bluetooth"]:
        set_bluetooth(state["bluetooth"])
    if state["wifi"] is not None and wifi_enabled() != state["wifi"]:
        set_wifi(state["wifi"])


class Rig:
    """Stellt die Tests fuer genau diesen Rechner zusammen."""

    def __init__(self):
        self.child, self.tmp = None, tempfile.mkdtemp(prefix="powermeter-")

    def halt(self):
        if self.child:
            self.child.kill()
            self.child.wait()
            self.child = None

    def close(self):
        self.halt()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def load(self, *args):
        self.halt()
        self.child = subprocess.Popen([sys.executable, "-I", os.path.join(HERE, "loads.py"), args[0], "90", *args[1:]],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(0.4 if args[0] == "webcam" else 0)
        return self.child.poll() is None

    def alive(self, state):
        return state == "aus" or (self.child is not None and self.child.poll() is None)

    def onoff(self, start):
        return lambda state: start() if state == "an" else (self.halt() or True)

    def tone(self):
        self.halt()
        player = shutil.which("pw-play") or shutil.which("paplay")
        if not player:
            return False
        path = self.tmp + "/ton.wav"
        if not os.path.exists(path):
            import math
            with wave.open(path, "wb") as w:
                w.setparams((1, 2, 48000, 0, "NONE", ""))
                second = b"".join(struct.pack("<h", int(120 * math.sin(2 * math.pi * 440 * i / 48000))) for i in range(48000))
                w.writeframes(second * 90)
        self.child = subprocess.Popen([player, path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(0.4)
        return self.child.poll() is None

    def tests(self):
        out, off_on = [], ["aus", "an"] * 2 + ["aus"]
        scr, kbd, dev = screen(), keyboard(), wifi_device()
        # Zuerst das Tastaturlicht: Es geht ohne Tastendruck nach einer Weile von selbst aus
        if kbd.dir:
            levels = [round(i / kbd.top, 3) for i in range(1, kbd.top + 1)] if kbd.top <= 3 else [0.5, 1.0]
            out.append(Test("tastatur", T("Tastaturlicht"), ([0] + levels) * 2 + [0], 0, lambda s: kbd.set_raw(round(s * kbd.top)), settle=6, measure=16))
        out.append(Test("verlust", T("Verluste der Stromversorgung"), off_on, "aus", self.onoff(lambda: self.load("cpu")), alive=self.alive))
        if scr.dir:
            def show(s):
                if s == "aus":
                    return screen_power(False)
                return screen_power(True) and scr.set_raw(max(1, round(s * scr.top)))
            out.append(Test("display", T("Bildschirm"), [0.05, 0.5, 1.0, "aus", 0.75, 0.25, 0.25, 0.75, "aus", 1.0, 0.5, 0.05], "aus", show))
        gate = gateway(dev) if dev else None
        if dev and wifi_enabled():
            def wifi(s):
                self.halt()
                if not set_wifi(s != "aus"):
                    return False
                return self.load("wlan", gate) if s == "senden" else True
            tx = lambda: number(f"/sys/class/net/{dev}/statistics/tx_bytes") + number(f"/sys/class/net/{dev}/statistics/rx_bytes")
            seq = ["an", "senden", "aus", "an", "senden", "aus", "an"] if gate else ["an", "aus", "an", "aus", "an"]
            out.append(Test("wlan", T("WLAN"), seq, "aus", wifi, tx, lambda s: s == "aus" or text(f"/sys/class/net/{dev}/operstate") == "up", slow=("an",)))
        if bluetooth_on() is not None:
            out.append(Test("bluetooth", T("Bluetooth"), ["aus", "an"] * 3 + ["aus"], "aus", lambda s: set_bluetooth(s == "an")))
        out.append(Test("ssd_aktiv", T("SSD"), off_on, "aus", self.onoff(lambda: self.load("ssd")), disk_bytes, self.alive))
        if glob.glob("/dev/video*"):
            out.append(Test("webcam", T("Webcam"), off_on, "aus", self.onoff(lambda: self.load("webcam")), alive=self.alive))
        out.append(Test("ton", T("Lautsprecher"), off_on, "aus", self.onoff(self.tone), alive=self.alive))
        return out


if __name__ == "__main__":
    saved = json.loads(sys.argv[1])
    sys.stdin.buffer.read()      # endet, sobald das Fenster fertig, geschlossen oder abgestuerzt ist
    restore(saved)
