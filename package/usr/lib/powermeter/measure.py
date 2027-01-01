# SPDX-License-Identifier: GPL-3.0-or-later
"""Messreihe: Bauteile nacheinander an- und ausschalten und den Unterschied am Akku auswerten.

Diese Datei enthaelt nur Ablauf und Rechnung; geschaltet wird in devices.py.
"""
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from i18n import T, num  # noqa: E402

SETTLE, MEASURE = 10, 20      # Sekunden je Fenster: erst einschwingen lassen, dann messen
LIMITS = {"display_grund": 10, "wlan": 5, "wlan_joule_pro_mb": 5, "bluetooth": 3, "ssd_aktiv": 10, "ssd_tempo": 20000,
          "webcam": 5, "ton": 5, "verlust": 0.6}


def folder(home=None):
    """Ordner im Benutzerverzeichnis. Bis Version 0.3 hiess die App "stromverbrauch"."""
    base = os.path.join(home or os.path.expanduser("~"), ".config")
    new, old = base + "/powermeter", base + "/stromverbrauch"
    return old if not os.path.isdir(new) and os.path.isdir(old) else new


def adopt():
    """Uebernimmt den Benutzerordner der frueheren Versionen."""
    old = folder()
    if old.endswith("/stromverbrauch"):
        try:
            os.rename(old, os.path.dirname(old) + "/powermeter")
        except OSError:
            pass  # folder() liest dann weiter aus dem alten Ordner


def valid(data):
    """Prueft gespeicherte Messwerte streng."""
    out = {}
    if not isinstance(data, dict):
        return out
    number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    for key, top in LIMITS.items():
        v = data.get(key)
        if number(v) and 0 <= v <= top:
            out[key] = float(v)
    for key in ("display", "tastatur"):
        pts = data.get(key)
        if not isinstance(pts, list) or not 1 <= len(pts) <= 20:
            continue
        if not all(isinstance(p, list) and len(p) == 2 and number(p[0]) and number(p[1]) and 0 <= p[0] <= 1 and 0 <= p[1] <= 40 for p in pts):
            continue
        if all(p[0] < q[0] and p[1] <= q[1] for p, q in zip(pts, pts[1:])):
            out[key] = [(float(a), float(b)) for a, b in pts]
    return out


def watt_at(points, level):
    """Zwischen den Messpunkten geradlinig verbunden, ausserhalb der letzte Wert."""
    if level <= points[0][0]:
        return points[0][1]
    for (a, x), (b, y) in zip(points, points[1:]):
        if level <= b:
            return x + (y - x) * (level - a) / (b - a)
    return points[-1][1]


def display_watt(values, cfg, level):
    """Leistung des Bildschirms bei dieser Helligkeit (0 bis 1), eingemessen oder geschaetzt."""
    if "display" in values:
        return values.get("display_grund", cfg["bildschirm_min"]) + watt_at(values["display"], level)
    return cfg["bildschirm_min"] + (cfg["bildschirm_max"] - cfg["bildschirm_min"]) * level


def solve(rows, y):
    """Kleinste Quadrate. Liefert (Koeffizienten, Standardfehler) oder None."""
    n, m = len(rows), len(rows[0])
    a = [[sum(r[i] * r[j] for r in rows) for j in range(m)] + [float(i == j) for j in range(m)] for i in range(m)]
    for i in range(m):
        p = max(range(i, m), key=lambda k: abs(a[k][i]))
        if abs(a[p][i]) < 1e-9:
            return None
        a[i], a[p] = a[p], a[i]
        d = a[i][i]
        a[i] = [v / d for v in a[i]]
        for k in range(m):
            if k != i and a[k][i]:
                f = a[k][i]
                a[k] = [v - f * w for v, w in zip(a[k], a[i])]
    inv = [row[m:] for row in a]
    b = [sum(r[i] * v for r, v in zip(rows, y)) for i in range(m)]
    x = [sum(inv[i][j] * b[j] for j in range(m)) for i in range(m)]
    rest = sum((v - sum(c * r for c, r in zip(x, row))) ** 2 for row, v in zip(rows, y))
    var = rest / max(1, n - m)
    return x, [math.sqrt(max(0, var * inv[i][i])) for i in range(m)]


def effects(windows, y, ref):
    """Mehrverbrauch jedes Zustands gegenueber ref, bereinigt um gleichmaessige Drift: {Zustand: (Watt, Fehler)}."""
    states = sorted({w["state"] for w in windows} - {ref}, key=str)
    mid = sum(w["t"] for w in windows) / len(windows)
    rows = [[1.0, (w["t"] - mid) / 100] + [float(w["state"] == s) for s in states] for w in windows]
    r = solve(rows, y)
    return {s: (r[0][i + 2], r[1][i + 2]) for i, s in enumerate(states)} if r else {}


class Test:
    def __init__(self, key, title, states, ref, apply, counter=None, alive=None, settle=SETTLE, measure=MEASURE, slow=()):
        self.key, self.title, self.states, self.ref, self.apply, self.counter = key, title, states, ref, apply, counter
        self.alive = alive or (lambda state: True)     # laeuft der Zustand am Ende des Fensters noch?
        self.settle, self.measure, self.slow = settle, measure, slow   # slow: Zustaende, die laenger einschwingen
        self.windows, self.failed = [], None

    def length(self, state):
        return self.settle + self.measure + (15 if state in self.slow else 0)

    @property
    def seconds(self):
        return sum(self.length(s) for s in self.states)


class Series:
    """Ablauf in Sekundenschritten: tick() einmal je Sekunde, bis done gesetzt ist.

    battery() -> dict wie collector.Battery.read(), cpu() -> (Zeitpunkt, Joule) des Messdienstes oder None."""

    def __init__(self, tests, battery, cpu, clock):
        self.tests, self.battery, self.cpu, self.clock = tests, battery, cpu, clock
        self.total = sum(t.seconds for t in tests)
        self.past = self.second = self.i = self.w = 0
        self.watts, self.joules, self.start = [], [], None
        self.done, self.error, self.wait = False, None, 0

    @property
    def current(self):
        return self.tests[min(self.i, len(self.tests) - 1)]

    @property
    def elapsed(self):
        return self.past + sum(self.current.length(s) for s in self.current.states[:self.w]) + self.second if self.i < len(self.tests) else self.total

    def tick(self):
        if self.done:
            return
        c = self.cpu()
        if c and (not self.joules or c[0] > self.joules[-1][0]):
            self.joules.append(c)
        if self.i >= len(self.tests):       # noch kurz auf den letzten Zaehlerstand warten
            self.wait += 1
            self.done = self.wait > 4
            return
        b = self.battery()
        if not b or b["status"] != "Discharging":
            return self.stop(T("Das Netzteil wurde angeschlossen. Gemessen werden kann nur im Akkubetrieb."))
        if b["percent"] < 12:
            return self.stop(T("Der Akku ist zu leer für die Messreihe."))
        t = self.current
        state, length = t.states[self.w], t.length(t.states[self.w])
        if self.second == 0 and not t.apply(state):
            t.failed = T("ließ sich nicht schalten")
            return self.next_test()
        begin = length - t.measure
        if self.second == begin:
            self.start = (self.clock(), t.counter() if t.counter else 0)
            self.watts = []
        if self.second > begin:
            self.watts.append(b["watt"])
        self.second += 1
        if self.second >= length:
            if not t.alive(state):
                t.failed = T("hat nicht reagiert")
                return self.next_test()
            now, count = self.clock(), t.counter() if t.counter else 0
            t0, c0 = self.start
            t.windows.append({"state": state, "t": (t0 + now) / 2, "from": t0, "to": now,
                              "watt": sum(self.watts) / len(self.watts), "rate": (count - c0) / (now - t0)})
            self.second, self.w = 0, self.w + 1
            if self.w == len(t.states):
                self.next_test()

    def next_test(self):
        self.past += self.current.seconds
        self.i, self.w, self.second = self.i + 1, 0, 0

    def stop(self, reason):
        self.done, self.error = True, reason

    def cpu_watt(self, a, b):
        """Mittlere Leistung laut Prozessorzaehler zwischen zwei Zeitpunkten."""
        j = self.joules

        def at(t):
            for (t0, e0), (t1, e1) in zip(j, j[1:]):
                if t0 <= t <= t1:
                    return e0 + (e1 - e0) * (t - t0) / (t1 - t0)
            return None
        x, y = at(a), at(b)
        return None if x is None or y is None else (y - x) / (b - a)

    def results(self):
        return evaluate(self.tests, self.cpu_watt)


TITLES = {"tastatur": "Tastaturlicht", "verlust": "Verluste der Stromversorgung", "display": "Bildschirm", "wlan": "WLAN",
          "bluetooth": "Bluetooth", "ssd_aktiv": "SSD", "webcam": "Webcam", "ton": "Lautsprecher"}


def report(raw):
    """Wertet gespeicherte Rohdaten noch einmal aus: (Messwerte, Textzeilen, Einzelwerte, Prozessorspanne).

    Einzelwerte sind (Name, Watt oder None, Unsicherheit, Hinweis)."""
    tests = []
    for r in raw:
        t = Test(r["key"], T(TITLES[r["key"]]), [w["state"] for w in r["windows"]], 0 if r["key"] == "tastatur" else "aus", None)
        t.windows, t.failed = r["windows"], r["failed"]
        tests.append(t)
    known = {(w["from"], w["to"]): w.get("cpu") for t in tests for w in t.windows}
    items = []
    values, lines, _raw = evaluate(tests, lambda a, b: known[(a, b)], items)
    return values, lines, items, calm(tests)


def calm(tests):
    """Wie ruhig war der Rechner? Spanne der Prozessorleistung in den Fenstern ohne eigene Last."""
    v = [w["cpu"] for t in tests if t.key not in ("verlust", "ssd_aktiv") for w in t.windows if w["state"] != "senden" and w["cpu"] is not None]
    return (min(v), max(v)) if v else None


def evaluate(tests, cpu_watt, items=None):
    """Liefert (Messwerte fuer den Messdienst, Textzeilen, Rohdaten)."""
    out, lines, raw = {}, [], []
    items = [] if items is None else items
    have_cpu = True
    for t in tests:
        for w in t.windows:
            w["cpu"] = cpu_watt(w["from"], w["to"])
            have_cpu = have_cpu and w["cpu"] is not None
    loss = 0.0
    full = {t.key: t for t in tests if not t.failed and len(t.windows) == len(t.states)}
    t = full.get("verlust")
    if t and have_cpu:
        mid = sum(w["t"] for w in t.windows) / len(t.windows)
        r = solve([[1.0, (w["t"] - mid) / 100, w["cpu"]] for w in t.windows], [w["watt"] for w in t.windows])
        if r and 0 <= r[0][2] - 1 <= LIMITS["verlust"] and r[1][2] < 0.15:
            loss = out["verlust"] = round(r[0][2] - 1, 3)
            lines.append(t.title + ": " + T("{p} % zusätzlich zu Prozessor, Grafik und Arbeitsspeicher", p=num(loss * 100, 0)))
        else:
            lines.append(t.title + ": " + T("nicht eindeutig messbar"))

    def clean(t):
        return [w["watt"] - (w["cpu"] * (1 + loss) if have_cpu else 0) for w in t.windows]

    def pm(v):         # Unsicherheit: zweifacher Standardfehler
        return f"± {num(max(0.01, 2 * v[1]), 2)}"

    def clear(v):      # deutlich ueber dem Rauschen?
        return v[0] > max(0.05, 2 * v[1])

    def item(name, v, note=""):
        good = clear(v)
        items.append((name, max(0, v[0]) if good else None, 2 * v[1], note if good else T("zu klein zum Messen")))

    for t in tests:
        raw.append({"key": t.key, "failed": t.failed, "windows": t.windows})
        if t.key == "verlust":
            continue
        if t.key not in full:
            lines.append(f"{t.title}: {t.failed or T('nicht fertig gemessen')}")
            items.append((t.title, None, 0, t.failed or T("nicht fertig gemessen")))
            continue
        e = effects(t.windows, clean(t), t.ref)
        if not e:
            continue
        if t.key in ("display", "tastatur"):
            pts, top = [], 0.0
            for lv in sorted(e):
                top = max(top, e[lv][0])
                pts.append([lv, round(top, 3)])
            if t.key == "tastatur":
                item(t.title, e[max(e)], T("volle Helligkeit"))
            else:
                for lv, note in ((min(e), T("ganz dunkel")), (min(e, key=lambda x: abs(x - 0.5)), T("halbe Helligkeit")), (max(e), T("volle Helligkeit"))):
                    item(t.title, e[lv], note)
            if not clear(e[max(e)]):
                lines.append(t.title + ": " + T("zu klein zum Messen"))
                if t.key == "tastatur":
                    out["tastatur"] = [[0, 0.0], [1, 0.0]]
                continue
            if t.key == "display":
                out["display_grund"] = pts[0][1]
                out["display"] = [[a, round(b - pts[0][1], 3)] for a, b in pts]
                lines.append(t.title + ": " + T("{a} W ganz dunkel, {b} W bei halber und {c} W bei voller Helligkeit",
                                                 a=num(pts[0][1]), b=num(watt_at(pts, 0.5)), c=num(top)) + f" ({pm(e[max(e)])})")
            else:
                out["tastatur"] = [[0, 0.0]] + pts
                lines.append(t.title + ": " + T("{w} W bei voller Helligkeit", w=num(top, 2)) + f" ({pm(e[max(e)])})")
        elif t.key == "wlan":
            on, send = e.get("an", (0, 0)), e.get("senden", (0, 0))
            out["wlan"] = round(max(0, on[0]), 3) if clear(on) else 0.0
            item(t.title, on, T("ohne Datenverkehr"))
            text = T("{w} W eingeschaltet", w=num(on[0], 2)) + f" ({pm(on)})" if clear(on) else T("im Leerlauf zu klein zum Messen")
            rates = [w["rate"] / 1e6 for w in t.windows if w["state"] == "senden"]
            idle = [w["rate"] / 1e6 for w in t.windows if w["state"] == "an"]
            mb = sum(rates) / len(rates) - sum(idle) / len(idle) if rates and idle else 0
            more = (send[0] - on[0], math.hypot(send[1], on[1]))
            if mb > 0.3 and clear(more):
                out["wlan_joule_pro_mb"] = round(more[0] / mb, 3)
                item(t.title, more, T("zusätzlich bei {mb} MB/s", mb=num(mb)))
                text += T(", {w} W mehr beim Senden mit {mb} MB/s", w=num(more[0]), mb=num(mb))
            lines.append(f"{t.title}: {text}")
        elif t.key == "ssd_aktiv":
            # Das Lastprogramm liest ohne Pause, also ist das schon die volle Arbeit. Der Auslastungszaehler des
            # Kernels taugt nicht zum Hochrechnen: Bei schnellen SSDs zaehlt er viel zu wenig.
            if clear(e["an"]):
                out["ssd_aktiv"] = round(e["an"][0], 3)
                rates = [w["rate"] / 1e6 for w in t.windows if w["state"] == "an"]
                if min(rates) > 50:     # MB/s, bis Version 0.4.0 stand hier die Auslastung
                    out["ssd_tempo"] = round(sum(rates) / len(rates))
                item(t.title, e["an"], T("zusätzlich bei voller Arbeit"))
                lines.append(t.title + ": " + T("{w} W mehr bei voller Arbeit", w=num(out["ssd_aktiv"])) + f" ({pm(e['an'])})")
            else:
                lines.append(t.title + ": " + T("zu klein zum Messen"))
                items.append((t.title, None, 0, T("zu klein zum Messen")))
        else:
            v = e["an"]
            item(t.title, v, T("eingeschaltet"))
            out[t.key] = round(v[0], 3) if clear(v) else 0.0
            lines.append(f"{t.title}: " + (f"{num(v[0], 2)} W ({pm(v)})" if clear(v) else T("zu klein zum Messen")))
    c = calm(tests)
    if c:
        lines.append(T("Prozessor während der Messung: {a} bis {b} W, herausgerechnet", a=num(c[0]), b=num(c[1])))
    checked = valid(out)
    for key in out:
        if key not in checked:
            lines.append(T("(Wert für {key} verworfen, er liegt außerhalb des plausiblen Bereichs)", key=key))
    return checked, lines, raw


def refresh():
    """Rechnet die Messwerte aus den Rohdaten neu, falls eine neuere Version sie anders auswertet."""
    path = folder()
    try:
        with open(os.path.join(path, "messreihe-rohdaten.json")) as f:
            raw = json.load(f)
        with open(os.path.join(path, "messwerte.json")) as f:
            old = json.load(f)
        values = report(raw)[0]
        if values and values != valid(old):
            save(values, raw)
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        pass


def save(values, raw, path=None):
    path = path or folder()
    os.makedirs(path, exist_ok=True)
    for name, data in (("messwerte.json", values), ("messreihe-rohdaten.json", raw)):
        tmp = os.path.join(path, name + ".neu")
        with open(tmp, "w") as f:
            json.dump(data, f, indent=1)
        os.replace(tmp, os.path.join(path, name))
