# SPDX-License-Identifier: GPL-3.0-or-later
"""Liest die gespeicherten Messwerte und bereitet sie fuer die Anzeige auf."""
import bisect
import csv
import json
import math
import os
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from i18n import GERMAN, T, num  # noqa: E402

HW = [("Prozessor", "gemessen"), ("Grafik (Intel)", "gemessen"), ("Arbeitsspeicher", "gemessen"),
      ("WLAN und SSD", "geschätzt"), ("Bildschirm", "geschätzt"), ("Übriges", "berechneter Rest"),
      ("Weitere Geräte", "Tastaturlicht, Funk, Ton")]
ORDER = [0, 1, 2, 3, 6, 4, 5]     # Reihenfolge in der Anzeige; die Nummern stehen so in der Datenbank
NO_APP, SYSTEM, MORE = "Ohne App", "Systemdienste", "Weitere Apps"
MAX_APPS = 6
BUCKET = 300
LIVE, STEP = 30, 10        # Balken und Sekunden je Balken fuer die letzten 5 Minuten
PERIODS = [("live", "Letzte 5 Minuten"), ("stunde", "Letzte Stunde"), ("voll", "Seit Vollladung"), ("woche", "7 Tage")]


def span(seconds):
    if 0 < seconds < 55:
        return f"{seconds:.0f} s"
    m = int(round(seconds / 60))
    if m < 60:
        return f"{m} min"
    h, m = divmod(m, 60)
    return f"{h} h {m} min" if m else f"{h} h"


def days(seconds):
    """Wie span, aber lange Zeiten in Tagen."""
    if seconds < 172800:
        return span(seconds)
    d, h = divmod(round(seconds / 3600), 24)
    return T("{n} Tage", n=d) + (f" {h} h" if h and d < 10 else "")


def load_status(path):
    try:
        with open(path) as f:
            s = json.load(f)
    except (OSError, ValueError):
        return None
    s["fresh"] = time.time() - s["time"] < 90
    return s


def runtime(status):
    """(Restlaufzeit, Laufzeit mit voller Ladung) in Sekunden, None wenn unbekannt."""
    b, avg = (status or {}).get("battery"), (status or {}).get("avg_watt")
    if not b or not avg or avg < 0.5:
        return None, None
    return b["now"] / avg * 3600, (b["full"] / avg * 3600 if b["full"] else None)


def day_starts(now, n):
    t = time.localtime(now)
    return [int(time.mktime((t.tm_year, t.tm_mon, t.tm_mday - i, 0, 0, 0, 0, 0, -1))) for i in range(n - 1, -1, -1)]


def query(path, start, end):
    """Energie je App und Bauteil sowie die Summen je 5 Minuten im Zeitraum [start, end)."""
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    try:
        rows = db.execute("SELECT app, hw, sum(joule) FROM energy WHERE ts>=? AND ts<? GROUP BY app, hw", (start, end)).fetchall()
        return rows, db.execute("SELECT ts, joule, seconds FROM total WHERE ts>=? AND ts<? ORDER BY ts", (start, end)).fetchall()
    finally:
        db.close()


def days_with_data(path):
    """Alle Tage mit gespeicherten Werten als (Jahr, Monat, Tag)."""
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    try:
        return sorted({time.localtime(t)[:3] for (t,) in db.execute("SELECT ts FROM total")})
    finally:
        db.close()


def midnight(day, plus=0):
    return int(time.mktime((day[0], day[1], day[2] + plus, 0, 0, 0, 0, 0, -1)))


def day_name(t):
    return time.strftime("%d.%m." if GERMAN else "%b %d", time.localtime(t))


def load(period, status=None, path=None, now=None, days=None):
    """days: (erster, letzter) Tag als (Jahr, Monat, Tag), nur fuer period "bereich"."""
    now = now or time.time()
    if period == "live":
        return live(status, now)
    end = int(now) + BUCKET
    if period == "woche":
        starts = day_starts(now, 7)
        return daily(period, path, starts, end)
    if period == "bereich":
        starts = [midnight(days[0])]
        while starts[-1] < midnight(days[1]):
            starts.append(midnight(time.localtime(starts[-1])[:3], 1))
        end = midnight(days[1], 1)
        if len(starts) > 2:
            return daily(period, path, starts, end)
        start, size, last = starts[0], 3600, end
        n = -(-(end - start) // size)
    elif period == "stunde":
        start, size, n, last = int((now - 3600) // BUCKET * BUCKET) + BUCKET, BUCKET, 12, now
    else:
        start = int((status or {}).get("last_full") or 0) // BUCKET * BUCKET
        totals = query(path, start, end)[1]
        start, last = (totals[0][0] if totals else int(now) // BUCKET * BUCKET), now
        length = max(now - start, BUCKET)
        size = next((m * 60 for m in (5, 10, 15, 30, 60, 120, 240) if length / (m * 60) <= 24), 86400)
        n = int(length // size) + 1
    rows, totals = query(path, start, end)
    out = summary(period, rows, totals, start)
    joule, secs = [0.0] * n, [0.0] * n
    for ts, j, s in totals:
        i = min(n - 1, max(0, int((ts - start) // size)))
        joule[i] += j
        secs[i] += s
    at = lambda t: (day_name(t) + " " if last - start > 86400 else "") + time.strftime("%H:%M", time.localtime(t))
    m = size // 60
    step = T("{n} Minuten", n=m) if m < 60 else T("Stunde") if m == 60 else T("{n} Stunden", n=m // 60) if m < 1440 else T("Tag")
    ranges = [(start + i * size, start + (i + 1) * size) for i in range(n)]
    out.update(unit="W", title=T("Leistung in Watt, je {step}", step=step), bars=[j / s if s else 0 for j, s in zip(joule, secs)],
               ranges=ranges, bar_names=[f"{at(a)} – {time.strftime('%H:%M', time.localtime(b))}" for a, b in ranges],
               ticks=[at(start), at(start + (last - start) / 2), at(last)])
    return out


KINDS = {"suspend": "Standby", "hibernate": "Ruhezustand", "sleep": "Schlafmodus", "off": "Ausgeschaltet"}


def window(period, status, now, days=None):
    """Zeitraum der Zeitleiste: wie oben gewaehlt, aber mindestens 24 Stunden, sonst waere meist keine Schlafphase zu sehen."""
    if period == "bereich":
        return midnight(days[0]), min(now, midnight(days[1], 1)) if midnight(days[0]) < now else midnight(days[1], 1), None
    if period == "woche":
        return day_starts(now, 7)[0], now, T("7 Tage")
    full = float((status or {}).get("last_full") or 0)
    if period == "voll" and 0 < full < now - 86400:
        return full, now, T("Seit Vollladung")
    return now - 86400, now, T("Letzte 24 Stunden")


def timeline(period, status, path, now=None, days=None):
    """Akkustand und Schlafphasen mit ihrem Verlust."""
    now = now or time.time()
    start, end, name = window(period, status, now, days)
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    try:
        # Etwas mehr als sichtbar, damit die Linie und angeschnittene Phasen am Rand stimmen
        points = db.execute("SELECT ts, percent, wh, ac FROM battery WHERE ts>=? AND ts<=? ORDER BY ts", (start - 14 * 86400, end + 86400)).fetchall()
        phases = db.execute("SELECT ts, until, kind FROM sleep WHERE until>? AND ts<? ORDER BY ts", (start, end)).fetchall()
    finally:
        db.close()
    groups = []
    for a, b, kind in phases:
        last = groups[-1][-1] if groups else None
        if last and a < last["end"]:        # doppelt gemeldet
            continue
        if last and a - last["end"] < 30 and "off" not in (kind, last["kind"]):
            if kind == last["kind"]:        # systemd wacht zwischendurch kurz auf, um den Akku zu pruefen
                last["end"] = b
            else:
                groups[-1].append({"start": a, "end": b, "kind": kind})
        else:
            groups.append([{"start": a, "end": b, "kind": kind}])
    full = ((status or {}).get("battery") or {}).get("full") or 0
    times = [p[0] for p in points]
    for g in groups:
        measure_loss(g, points, times, full)
    split(groups)
    ac = []
    for p, q in zip(points, points[1:] + [(end, 0, 0, 0)]):
        if p[3] and q[0] > start and p[0] < end:
            if ac and ac[-1][1] == p[0]:
                ac[-1][1] = q[0]
            else:
                ac.append([p[0], q[0]])
    lo, hi = max(0, bisect.bisect_left(times, start) - 1), bisect.bisect_right(times, end) + 1
    parts = [p for g in groups for p in g]
    slept = [g for g in groups if g[0]["kind"] != "off"]
    known = [g for g in slept if g[0]["group"] is not None]
    return {"start": start, "end": end, "name": name, "points": [(p[0], p[1], p[3]) for p in points[lo:hi]], "ac": ac, "phases": parts, "sleeps": slept,
            "loss": sum(g[0]["group"] for g in known) if known else None, "coarse": any(g[0]["coarse"] for g in known),
            "charged": sum(g[0]["charged"] for g in slept), "slept": sum(min(p["end"], end) - max(p["start"], start) for g in slept for p in g)}


def measure_loss(group, points, times, full):
    """Verlust der ganzen Schlafphase: Akkustand davor minus danach. None, wenn ein Wert fehlt oder das Netzteil steckte."""
    i, j = bisect.bisect_right(times, group[0]["start"] + 5) - 1, bisect.bisect_left(times, group[-1]["end"] - 5)
    for p in group:
        p.update(loss=None, watt=None, about=False, group=None, full=full, coarse=False, charged=False)
    if i < 0 or j >= len(points) or i >= j or group[0]["start"] - times[i] > 900 or times[j] - group[-1]["end"] > 900:
        return
    if points[j][1] == points[i][1] and j + 1 < len(points) and times[j + 1] - times[j] <= 180:
        j += 1      # direkt nach dem Aufwachen steht manchmal noch der alte Wert da
    before, after = points[i], points[j]
    if before[3] or after[1] > before[1] + 0.5:
        for p in group:
            p["charged"] = True
        return
    if before[2] and before[1] > 0:
        full = before[2] / before[1] * 100
    loss = max(0, before[1] - after[1])
    for p in group:
        p.update(group=loss, full=full, coarse=before[2] is None or after[2] is None)     # UPower kennt nur ganze Prozent
    if len(group) == 1:
        group[0]["loss"] = loss
        return
    level = before[1]
    for p, q in zip(group, group[1:]):      # Akkustand beim Wechsel, falls ihn jemand gemessen hat
        k = bisect.bisect_left(times, p["end"])
        if k < len(points) and times[k] <= q["start"] + 5 and after[1] <= points[k][1] <= level:
            p["loss"], level = level - points[k][1], points[k][1]
        else:
            return
    group[-1]["loss"] = level - after[1]


def split(groups):
    """Rechnet die Leistung aus und teilt den Verlust auf, wenn der Akkustand beim Wechsel in den Ruhezustand fehlt."""
    length = lambda p: p["end"] - p["start"]
    alone = [p for g in groups for p in g if p["loss"] is not None and p["kind"] == "suspend" and length(p) >= 1800]
    usual = sum(p["loss"] for p in alone) / sum(map(length, alone)) if alone else None
    for g in groups:
        if len(g) > 1 and g[0]["group"] is not None and any(p["loss"] is None for p in g):
            # Im Ruhezustand ist der Laptop aus. Deshalb zaehlt der Verlust zum Standby, hoechstens so viel wie sonst im Standby
            rest, standby = g[0]["group"], [p for p in g if p["kind"] != "hibernate"]
            most = usual * sum(map(length, standby)) if alone else rest
            most = min(rest, most) if len(standby) < len(g) else rest
            for p in g:
                kin = standby if p in standby else [q for q in g if q not in standby]
                p.update(about=True, loss=(most if kin is standby else rest - most) * length(p) / sum(map(length, kin)))
        for p in g:
            if p["loss"] is not None and p["full"] and length(p) >= 600 and (not p["coarse"] or p["group"] >= 2.5):
                p["watt"] = p["loss"] / 100 * p["full"] * 3600 / length(p)


def axis(start, end):
    """Beschriftung der Zeitachse: [(Zeitpunkt, Text)] an runden Uhrzeiten oder an Tagen."""
    length = end - start
    hours = next((h for h in (3, 6, 12, 24) if length / (h * 3600) <= 9), 0)
    step = 1 if hours else -(-length // (9 * 86400))
    day, out, t = time.localtime(start)[:3], [], 0
    for i in range(0, 400, int(step)):
        for h in range(0, 24, hours or 24):
            t = time.mktime((day[0], day[1], day[2] + i, h, 0, 0, 0, 0, -1))
            if start <= t <= end:
                out.append((t, time.strftime("%H:%M", time.localtime(t)) if h or hours in (3, 6) else day_name(t)))
        if t > end:
            break
    return out


def daily(period, path, starts, end):
    rows, totals = query(path, starts[0], end)
    out = summary(period, rows, totals, starts[0])
    sums, secs = [0.0] * len(starts), [0.0] * len(starts)
    for ts, j, s in totals:
        i = bisect.bisect_right(starts, ts) - 1
        sums[i] += j / 3600
        secs[i] += s
    names = [day_name(t) for t in starts]
    out.update(unit="Wh", title=T("Verbrauch in Wattstunden, je Tag"), bars=sums, watts=[w * 3600 / t if t else 0 for w, t in zip(sums, secs)], bar_names=names,
               ranges=list(zip(starts, starts[1:] + [end])), ticks=[names[0], names[len(names) // 2], names[-1]])
    return out


def detail(data, i, path=None):
    """Die Verteilung fuer einen einzelnen Balken."""
    if data["period"] == "live":
        rows, totals = data["samples"][i]
        return summary("live", rows, totals, 0)
    a, b = data["ranges"][i]
    rows, totals = query(path, a, b)
    return summary(data["period"], rows, totals, a)


def learned(path):
    """Vom Messdienst gelernte Werte, zum Beispiel den Leerlauf des Prozessors."""
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    try:
        return dict(db.execute("SELECT key, value FROM meta"))
    finally:
        db.close()


def compare(day_a, day_b, path, limit=8):
    """Stellt zwei Tage gegenueber, als mittlere Leistung in Watt, weil die Akkuzeiten verschieden lang sind."""
    apps, hw, sides = {}, [[0.0, 0.0] for _ in HW], []
    for n, day in enumerate((day_a, day_b)):
        rows, totals = query(path, midnight(day), midnight(day, 1))
        seconds = sum(t[2] for t in totals)
        sides.append({"name": day_name(midnight(day)), "wh": sum(t[1] for t in totals) / 3600, "seconds": seconds})
        for app, h, j in rows:
            watt = j / seconds if seconds else 0
            apps.setdefault(app, [0.0, 0.0])[n] += watt
            hw[h][n] += watt
    none = apps.pop(NO_APP, None)
    ranked = sorted(apps.items(), key=lambda a: -max(a[1]))
    if len(ranked) > limit:
        tail = ranked[limit - 1:]
        ranked = ranked[:limit - 1] + [(MORE, [sum(a[1][n] for a in tail) for n in (0, 1)])]
    if none:
        ranked.append((NO_APP, none))
    return {"sides": sides, "apps": ranked, "hw": [(HW[i][0], hw[i]) for i in ORDER]}


def export(target, start, end, path):
    """Schreibt alle gespeicherten Werte im Zeitraum als CSV. Liefert die Zahl der Zeilen."""
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    n = 0
    try:
        with open(target, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f, delimiter=";" if GERMAN else ",")
            w.writerow([T("Zeit"), "App", T("Bauteil"), "Wh"])
            for ts, app, hw, j in db.execute("SELECT ts, app, hw, joule FROM energy WHERE ts>=? AND ts<? ORDER BY ts, app, hw", (start, end)):
                name = T(app)
                w.writerow([time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)), "'" + name if name[:1] in "=+-@" else name, T(HW[hw][0]), num(j / 3600, 5)])
                n += 1
    finally:
        db.close()
    return n


def live(status, now):
    """Die letzten 5 Minuten kommen direkt vom Messdienst, nicht aus der Datenbank."""
    data = (status or {}).get("live") if (status or {}).get("fresh") else None
    data = data or {"rows": [], "bars": []}
    end = status["time"] if status and status.get("fresh") else now
    # Die Balken liegen auf festen Uhrzeiten, damit ein gewaehlter Balken beim Aktualisieren derselbe bleibt
    n, last = LIVE, math.ceil(end / STEP)
    first = last - n
    start = first * STEP
    out = summary("live", data["rows"], [(0, b[1], b[2]) for b in data["bars"]], start)
    joule, secs, samples = [0.0] * n, [0.0] * n, [([], []) for _ in range(n)]
    for age, j, s, rows in data["bars"]:       # age: Sekunden zwischen dem Ende dieser Messung und jetzt
        # Messungen treffen die 10-Sekunden-Schritte nie genau, deshalb anteilig auf die Balken verteilen
        parts, a, stop = {}, end - age - s, end - age
        while a < stop - 1e-6:
            slot = int((a + 1e-6) // STEP)
            b = min(stop, (slot + 1) * STEP)
            k = min(n - 1, max(0, slot - first))
            parts[k] = parts.get(k, 0) + (b - a) / s
            a = b
        for k, f in parts.items():
            joule[k] += j * f
            secs[k] += s * f
            samples[k][0].extend((app, hw, v * f) for app, hw, v in rows)
            samples[k][1].append((0, j * f, s * f))
    at = lambda t: time.strftime("%H:%M:%S", time.localtime(t))
    out.update(unit="W", title=T("Leistung in Watt, je {step}", step=T("10 Sekunden")), bars=[j / s if s else 0 for j, s in zip(joule, secs)],
               samples=samples, ranges=[((first + i) * STEP, (first + i + 1) * STEP) for i in range(n)],
               bar_names=[f"{at(start + STEP * i)} – {at(start + STEP * (i + 1))}" for i in range(n)], ticks=[at(start), at(start + LIVE * STEP / 2), at(end)])
    return out


def now(status, factor=lambda when: 1, seconds=30):
    """Verteilung der letzten halben Minute, None ohne frische Werte. factor rechnet den Bildschirm auf seine jetzige Helligkeit um."""
    if not status or not status.get("fresh") or not status.get("on_battery"):
        return None
    rows, joule, secs = [], 0.0, 0.0
    for age, j, s, part in (status.get("live") or {}).get("bars", []):
        if age < seconds:
            f = factor(status["time"] - age)
            rows.extend((app, hw, v * (f if hw == 4 else 1)) for app, hw, v in part)
            joule += j + sum(v * (f - 1) for _a, hw, v in part if hw == 4)
            secs += s
    return summary("live", rows, [(0, joule, secs)], 0) if joule > 0 else None


def nights(status, path, now=None):
    """Mittlere Leistung im Standby und Ruhezustand aus den letzten 30 Tagen und die uebliche Zeit bis zum Ruhezustand."""
    now = now or time.time()
    day = lambda t: time.localtime(t)[:3]
    d = timeline("bereich", status, path, now, (day(now - 30 * 86400), day(now)))
    out = {"full": ((status or {}).get("battery") or {}).get("full") or 0}
    for kind in ("suspend", "hibernate"):
        known = [(p["watt"], p["end"] - p["start"]) for p in d["phases"] if p["kind"] == kind and p["watt"] is not None]
        out[kind] = sum(w * t for w, t in known) / sum(t for _w, t in known) if known else None
    waits = sorted(g[0]["end"] - g[0]["start"] for g in d["sleeps"] if len(g) > 1 and g[0]["kind"] == "suspend" and g[1]["kind"] == "hibernate")
    out["wait"] = waits[len(waits) // 2] if waits else None
    return out


def night(known, lid, kind, seconds=8 * 3600):
    """Akku in Prozent, den 8 Stunden zugeklappt kosten. None, wenn dafuer Messwerte fehlen."""
    if not known or not known["full"]:
        return None
    standby, rest = known["suspend"], known["hibernate"]
    if lid == "hibernate":
        standby, wait = 0, 0
    elif lid != "suspend":
        return None
    elif kind == "suspend-then-hibernate":
        wait = known["wait"]
    else:
        wait, rest = seconds, 0
    if None in (standby, rest, wait):
        return None
    wait = min(wait, seconds)
    return (standby * wait + rest * (seconds - wait)) / 3600 / known["full"] * 100


def summary(period, rows, totals, start):
    apps = {}
    for app, hw, j in rows:
        apps.setdefault(app, [0.0] * len(HW))[hw] += j / 3600
    none = apps.pop(NO_APP, None)
    ranked = sorted(apps.items(), key=lambda a: -sum(a[1]))
    # Kleine Apps zusammenfassen; Systemdienste behalten immer ihre eigene Zeile
    real = [a for a in ranked if a[0] != SYSTEM]
    if len(real) > MAX_APPS + 1:
        tail = real[MAX_APPS:]
        ranked = [a for a in ranked if a not in tail]
        ranked.append((MORE, [sum(a[1][i] for a in tail) for i in range(len(HW))]))
    if none:
        ranked.append((NO_APP, none))
    wh = sum(t[1] for t in totals) / 3600
    seconds = sum(t[2] for t in totals)
    out = {"period": period, "apps": ranked, "wh": wh, "seconds": seconds, "start": start,
           "hw": [sum(a[1][i] for a in ranked) for i in range(len(HW))],
           "top": next((a[0] for a in ranked if a[0] not in (SYSTEM, NO_APP, MORE)), None)}
    return out
