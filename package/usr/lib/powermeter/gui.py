#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Fenster: links Apps, rechts Hardware, dazwischen der Stromfluss. Laeuft ohne Root-Rechte."""
import glob
import json
import os
import sqlite3
import sys
import time

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango, PangoCairo  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import devices  # noqa: E402
import measure  # noqa: E402
import model  # noqa: E402
import panel  # noqa: E402
from collector import IDLE_MAX, Battery, Energy, folders, load_config  # noqa: E402
from i18n import GERMAN, T, num as de  # noqa: E402
from model import HW, ORDER, NO_APP, span  # noqa: E402

DB = os.environ.get("STROM_DB") or folders()[0] + "/verbrauch.db"
STATUS = os.environ.get("STROM_STATUS") or folders()[1] + "/status.json"
LIGHT = dict(bg="#ffffff", band="#f1f3f2", ink="#191919", mut="#5c5f5e", line="#d9dcdb", on="#191919", onink="#ffffff",
             node="#4a4d4c", sleep="#6a5be0",
             card="#ffffff", edge="#c9cdcb", track="#cdd1cf", hov="#e6e9e8", well="#eef0ef", shadow="rgba(0,0,0,0.18)", hw=["#f47230", "#00b894", "#f2a600", "#ee7fac", "#257de0", "#9a9d9c", "#008a17"])
DARK = dict(bg="#191919", band="#242625", ink="#efefef", mut="#a9acab", line="#3b3e3d", on="#efefef", onink="#191919",
            node="#c4c7c6", sleep="#9488f5",
            card="#2b2e2d", edge="#4a4e4c", track="#4a4e4c", hov="#3a3e3d", well="#191919", shadow="rgba(0,0,0,0.5)", hw=["#e76624", "#00a888", "#d28e05", "#e24d8b", "#338ced", "#7d807f", "#0aac23"])
CSS = """
.sv {{ background: {bg}; color: {ink}; }}
.sv label {{ color: {ink}; }}
.sv .mut {{ color: {mut}; font-size: 90%; }}
.sv .head {{ font-size: 170%; font-weight: bold; }}
.sv .fig {{ font-size: 150%; font-weight: bold; }}
.sv .card {{ background: {band}; border-radius: 14px; padding: 18px 20px; }}
.sv .h2 {{ font-size: 125%; font-weight: bold; }}
.sv .name {{ font-weight: bold; }}
{swatches}
.sv .seg {{ background: {band}; border-radius: 12px; padding: 4px; }}
.sv .seg button {{ background: transparent; border: none; box-shadow: none; text-shadow: none; border-radius: 9px;
  padding: 8px 16px; min-height: 24px; }}
.sv .seg button label {{ color: {ink}; font-weight: 500; }}
.sv .seg button:checked {{ background: {on}; }}
.sv .seg button:checked label {{ color: {onink}; }}
.sv .seg button:focus {{ outline: 2px solid {focus}; outline-offset: -2px; -gtk-outline-radius: 9px; }}
""" + panel.CSS


def rgba(cr, color, alpha=1.0):
    cr.set_source_rgba(*(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)), alpha)


def round_box(cr, x, y, w, h, r):
    cr.new_sub_path()
    for cx, cy, a in ((x + w - r, y + r, -1), (x + w - r, y + h - r, 0), (x + r, y + h - r, 1), (x + r, y + r, 2)):
        cr.arc(cx, cy, r, a * 1.5708, (a + 1) * 1.5708)
    cr.close_path()


def place(values, k, height, row):
    slots = [max(row, v * k + 6) for v in values]
    gap = (height - sum(slots)) / max(1, len(values) - 1)
    out, y = [], 0.0
    for v, s in zip(values, slots):
        out.append((y, s, y + (s - v * k) / 2, v * k))  # Zeile oben, Zeilenhoehe, Balken oben, Balkenhoehe
        y += s + gap
    return gap, out


class Drawing(Gtk.DrawingArea):
    """Gemeinsame Hilfen fuer die beiden gezeichneten Flaechen."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.connect("draw", self.on_draw)

    def text(self, cr, s, x, y, width, bold=False, scale=1.0, color="ink", right=False, alpha=1.0):
        """Zeichnet eine Zeile, senkrecht um y zentriert. Liefert die Textbreite."""
        lay = self.create_pango_layout(s)
        fd = self.get_pango_context().get_font_description().copy()
        fd.set_size(int(fd.get_size() * scale))
        if bold:
            fd.set_weight(Pango.Weight.BOLD)
        lay.set_font_description(fd)
        lay.set_ellipsize(Pango.EllipsizeMode.END)
        lay.set_width(int(max(1, width) * Pango.SCALE))
        if right:
            lay.set_alignment(Pango.Alignment.RIGHT)
        w, h = lay.get_pixel_size()
        rgba(cr, self.win.pal[color], alpha)
        cr.move_to(x, y - h / 2)
        PangoCairo.show_layout(cr, lay)
        return w


class Flow(Drawing):
    ROW, TOOL = 44, 36

    def __init__(self, win):
        super().__init__(win)
        self.hover = self.pick = self.tool = None
        self.rows = []
        self.turns = {i: panel.Turn() for i in ORDER}
        self.goal, self.old, self.seen, self.since, self.glide, self.ticking = None, {}, {}, 0.0, False, 0
        self.set_has_tooltip(True)
        self.connect("query-tooltip", self.on_tip)
        self.set_can_focus(True)
        self.add_events(Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK
                        | Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.KEY_PRESS_MASK)
        self.connect("motion-notify-event", lambda _w, e: self.on_move(e.x, e.y))
        self.connect("leave-notify-event", lambda *_: self.on_move(-1, -1))
        self.connect("button-press-event", self.on_click)
        self.connect("key-press-event", self.on_key)
        self.connect("focus-in-event", lambda *_: self.queue_draw())
        self.connect("focus-out-event", lambda *_: self.queue_draw())

    @property
    def sel(self):
        return self.hover or self.pick

    def hit(self, x, y):
        return next((key for key, x0, y0, w, h in self.rows if x0 <= x < x0 + w and y0 <= y < y0 + h), None)

    def tool_at(self, x, y):
        """Nummer des Bauteils, dessen Schraubenschluessel hier liegt."""
        W = self.get_allocated_width()
        return next((k[1] for k, _x, y0, _w, h in self.rows if k[0] == "h" and self.win.controls.page(k[1]) and W - 46 <= x < W
                     and abs(y - y0 - h / 2) < 22), None)

    def on_move(self, x, y):
        tool = self.tool_at(x, y)
        if tool != self.tool:
            self.tool = tool
            window = self.get_window()
            window.set_cursor(None if tool is None else Gdk.Cursor.new_from_name(window.get_display(), "pointer"))
            self.move()
        self.set_hover(self.hit(x, y))

    def on_tip(self, _w, x, y, _kb, tip):
        i = self.tool_at(x, y)
        if i is not None:
            tip.set_text(T("{name} einstellen", name=T(HW[i][0])))
        return i is not None

    def move(self):
        """Zeichnet Bild fuer Bild, bis alles an seinem Platz ist."""
        if not self.ticking:
            self.ticking = self.add_tick_callback(self.on_frame)

    def on_frame(self, _w, clock):
        now = clock.get_frame_time() / 1e6
        self.queue_draw()
        busy = self.goal is not self.win.shown or now - self.since < 0.3
        for i, t in self.turns.items():
            busy |= t.to(t.OPEN if self.win.opened == i else t.HOVER if self.tool == i else t.REST, now)
        if not busy:
            self.ticking, self.glide = 0, False
        return busy

    def between(self, d):
        """Watt je App und Bauteil. Nach einer Auswahl gleiten die Werte zum neuen Stand, statt zu springen."""
        want = {a: [v * 3600 / d["seconds"] for v in vals] for a, vals in d["apps"]} if d["seconds"] else dict(d["apps"])
        now = self.get_frame_clock().get_frame_time() / 1e6 if self.get_frame_clock() else 0
        if d is not self.goal:
            self.goal, self.old, self.since = d, self.seen, now if self.glide and self.seen and panel.smooth() else -9
        e = panel.ease((now - self.since) / 0.28)
        if e >= 1:
            self.seen = want
        else:
            none = [0.0] * len(HW)
            self.seen = {a: [x + (y - x) * e for x, y in zip(self.old.get(a, none), vals)] for a, vals in want.items()}
        back = d["seconds"] / 3600 if d["seconds"] else 1
        return [(a, [v * back for v in self.seen[a]]) for a, _v in d["apps"]]

    def set_hover(self, key):
        if key != self.hover:
            self.hover = key
            self.win.update_head()
            self.queue_draw()

    def set_pick(self, key):
        self.pick, self.hover = key, None
        self.win.update_head()
        self.queue_draw()

    def on_click(self, _w, e):
        self.grab_focus()
        tool = self.tool_at(e.x, e.y)
        if tool is not None:
            if e.type == Gdk.EventType.BUTTON_PRESS:
                self.win.open_panel(tool)
            return
        key = self.hit(e.x, e.y)
        self.set_pick(None if key == self.pick else key)

    def on_key(self, _w, e):
        keys = [r[0] for r in self.rows]
        if e.keyval == Gdk.KEY_Escape:
            self.set_pick(None)
        elif e.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_space) and self.pick and self.pick[0] == "h" and self.win.controls.page(self.pick[1]):
            self.win.open_panel(self.pick[1])
        elif e.keyval in (Gdk.KEY_Down, Gdk.KEY_Up) and keys:
            step = 1 if e.keyval == Gdk.KEY_Down else -1
            i = keys.index(self.pick) + step if self.pick in keys else (0 if step == 1 else -1)
            self.set_pick(keys[i % len(keys)])
        else:
            return False
        return True

    def value(self, wh, total):
        if wh <= 0:
            return "–"
        if self.win.unit == "pct":
            return "< 1 %" if wh / total < 0.01 else de(wh / total * 100, 0) + " %"
        return self.shown(wh)

    def shown(self, wh):
        """Mittlere Leistung im gewaehlten Zeitraum, damit sich Zeitraeume vergleichen lassen, oder die Energie."""
        seconds = self.win.shown["seconds"]
        if self.win.unit == "wh" and not self.win.peek or not seconds:
            return self.amount(wh)
        w = wh * 3600 / seconds
        return f"< {de(0.01, 2)} W" if w < 0.01 else de(w, 1 if w >= 0.995 else 2) + " W"

    @staticmethod
    def amount(wh):
        """Kleine Werte in Milliwattstunden, damit nicht ueberall "< 0,1 Wh" steht."""
        if wh < 0.001:
            return "< 1 mWh"
        return de(wh * 1000, 0) + " mWh" if wh < 0.0995 else de(wh) + " Wh"

    def on_draw(self, _w, cr):
        d, pal = self.win.shown, self.win.pal
        self.rows = []
        if not d or not d["apps"] or d["wh"] <= 0:
            return
        W, H = self.get_allocated_width(), self.get_allocated_height()
        apps = self.between(d)
        hw = [sum(a[1][i] for a in apps) for i in range(len(HW))]
        total = sum(hw)
        lv, rv = [sum(a[1]) for a in apps], [hw[i] for i in ORDER]
        k = H / total
        for _ in range(600):
            (lg, left), (rg, right) = place(lv, k, H, self.ROW), place(rv, k, H, self.ROW)
            if (lg >= 3 or len(lv) == 1) and rg >= 3:
                break
            k *= 0.98
        side = max(200, min(330, W * 0.27))
        x0, x1, bar = side + 8, W - side - 8, 8
        sel = self.sel
        A = sel[1] if sel and sel[0] == "a" else None
        B = sel[1] if sel and sel[0] == "h" else None
        if A is not None and A not in [a[0] for a in apps]:
            A = None
        lit = A is not None or B is not None

        right = dict(zip(ORDER, right))
        ry = {i: r[2] for i, r in right.items()}
        mid = (x0 + x1) / 2
        for (name, vals), (_t, _s, y, _h) in zip(apps, left):
            for j in ORDER:
                v = vals[j]
                if v <= 0:
                    continue
                t, z = v * k, ry[j]
                cr.move_to(x0 + bar, y)
                cr.curve_to(mid, y, mid, z, x1 - bar, z)
                cr.line_to(x1 - bar, z + t)
                cr.curve_to(mid, z + t, mid, y + t, x0 + bar, y + t)
                cr.close_path()
                rgba(cr, pal["hw"][j], 0.5 if not lit else (0.85 if name == A or j == B else 0.08))
                cr.fill()
                y += t
                ry[j] += t

        for i, ((name, vals), (top, slot, y, h)) in enumerate(zip(apps, left)):
            v = vals[B] if B is not None else lv[i]
            dim = 0.4 if (A is not None and name != A) or (B is not None and v <= 0) else 1
            sub = T("keiner App zuzuordnen") if name == NO_APP else ""
            self.row(cr, ("a", name), 0, side, top, slot, name, sub, self.value(v, total), dim)
            rgba(cr, pal["node"], dim)
            cr.rectangle(x0, y, bar, max(1, h))
            cr.fill()
        measured = "package-0" in (self.win.status or {}).get("rapl", ["package-0"])
        a_vals = dict(apps).get(A)
        for i, (top, slot, y, h) in right.items():
            v = a_vals[i] if a_vals else hw[i]
            dim = 0.4 if (B is not None and i != B) or (a_vals and v <= 0) else 1
            got = (self.win.status or {}).get("measured", [])
            sub = T("eingemessen") if (i == 4 and "display" in got) or (i == 3 and "wlan" in got) else T(HW[i][1])
            if i == 6 and not {"tastatur", "bluetooth", "ton", "webcam"} & set(got):
                sub = T("nicht eingemessen")
            sub = sub if measured or HW[i][1] != "gemessen" else T("kein Messwert")
            self.row(cr, ("h", i), W - side, side, top, slot, T(HW[i][0]), sub, self.value(v, total), dim)
            rgba(cr, pal["hw"][i], dim)
            cr.rectangle(x1 - bar, y, bar, max(1, h))
            cr.fill()

    def row(self, cr, key, x, w, top, slot, name, sub, value, alpha):
        self.rows.append((key, x, top, w, slot))
        if key == self.sel:
            rgba(cr, self.win.pal["band"])
            cr.rectangle(x, top, w, slot)
            cr.fill()
            if self.has_focus():
                rgba(cr, self.win.pal["hw"][4])
                cr.set_line_width(2)
                cr.rectangle(x + 1, top + 1, w - 2, slot - 2)
                cr.stroke()
        cy = top + slot / 2
        full = w
        if key[0] == "h":
            w -= self.TOOL
            if self.win.controls.page(key[1]):
                self.draw_tool(cr, key[1], x + full - 23, cy)
        used = self.text(cr, value, x + 10, cy, w - 20, bold=True, right=True, alpha=alpha)
        nx, nw = x + 10, w - used - 32
        icon = self.win.icon(name) if key[0] == "a" else None
        if icon:
            cr.save()
            cr.translate(nx, cy - 10)
            surface, size = icon
            cr.scale(20 / size, 20 / size)
            cr.set_source_surface(surface, 0, 0)
            cr.paint_with_alpha(alpha)
            cr.restore()
        if key[0] == "a":
            nx, nw = nx + 28, nw - 28
        self.text(cr, T(name), nx, cy - (9 if sub else 0), nw, alpha=alpha)
        if sub:
            self.text(cr, sub, nx, cy + 9, nw, scale=0.85, color="mut", alpha=alpha)

    def draw_tool(self, cr, i, x, y):
        pal, is_open = self.win.pal, self.win.opened == i
        if is_open or self.tool == i:
            rgba(cr, pal["on" if is_open else "line"])
            round_box(cr, x - 18, y - 18, 36, 36, 10)
            cr.fill()
        rgba(cr, pal["onink" if is_open else "ink" if self.tool == i else "mut"])
        panel.wrench(cr, x, y, 20, self.turns[i].angle)


class Chart(Drawing):
    def __init__(self, win):
        super().__init__(win)
        self.set_size_request(-1, 140)
        self.set_has_tooltip(True)
        self.connect("query-tooltip", self.on_tip)
        self.slot = 1
        self.set_can_focus(True)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.KEY_PRESS_MASK)
        self.connect("button-press-event", self.on_click)
        self.connect("key-press-event", self.on_key)
        for e in ("focus-in-event", "focus-out-event"):
            self.connect(e, lambda *_: self.queue_draw())

    def series(self):
        """(Werte, Einheit, Titel) der Balken. Tage gibt es als mittlere Leistung und als Energie."""
        d = self.win.data
        if "watts" in d and self.win.unit != "wh":
            return d["watts"], "W", T("Leistung in Watt, je {step}", step=T("Tag"))
        return d["bars"], d["unit"], d["title"]

    def on_click(self, _w, e):
        d = self.win.data
        self.grab_focus()
        if d and d["bars"] and e.type == Gdk.EventType.BUTTON_PRESS:
            i = int((e.x - 20) // self.slot)
            good = 0 <= i < len(d["bars"]) and d["bars"][i] > 0 and i != self.win.bar
            self.win.set_bar(i if good else None)

    def on_key(self, _w, e):
        d = self.win.data
        full = [i for i, v in enumerate(d["bars"]) if v > 0] if d else []
        if e.keyval == Gdk.KEY_Escape:
            self.win.set_bar(None)
        elif e.keyval in (Gdk.KEY_Left, Gdk.KEY_Right) and full:
            step = 1 if e.keyval == Gdk.KEY_Right else -1
            i = full.index(self.win.bar) + step if self.win.bar in full else (0 if step == 1 else -1)
            self.win.set_bar(full[i % len(full)])
        else:
            return False
        return True

    def on_tip(self, _w, x, _y, _kb, tip):
        d = self.win.data
        if not d or not d["bars"]:
            return False
        i = int((x - 20) // self.slot)
        if 0 <= i < len(d["bars"]):
            bars, unit, _title = self.series()
            tip.set_text(f"{d['bar_names'][i]}  {de(bars[i])} {unit}" if d["bars"][i] else f"{d['bar_names'][i]}  {T('nicht auf Akku')}")
            return True
        return False

    def on_draw(self, _w, cr):
        d, pal = self.win.data, self.win.pal
        W, H = self.get_allocated_width(), self.get_allocated_height()
        rgba(cr, pal["band"])
        round_box(cr, 0, 0, W, H, 14)
        cr.fill()
        if not d or not d["bars"]:
            return
        bars, unit, title = self.series()
        top = max(bars) or 1
        self.text(cr, title, 20, 22, W * 0.6, bold=True)
        s = self.win.status or {}
        note = f"{T('höchster Tag') if d['unit'] == 'Wh' else T('höchster Balken')} {de(max(bars))} {unit}"
        if s.get("fresh") and s.get("on_battery"):
            note = T("jetzt {w} W, {note}", w=de(s["battery"]["watt"]), note=note)
        self.text(cr, note, W * 0.6, 22, W * 0.4 - 20, scale=0.9, color="mut", right=True)
        y0, y1 = 42, H - 30
        self.slot = (W - 40) / len(d["bars"])
        bw = max(1, self.slot - max(2, min(14, self.slot * 0.15)))
        for i, v in enumerate(bars):
            h = v / top * (y1 - y0)
            if h <= 0:
                continue
            x = 20 + i * self.slot + (self.slot - bw) / 2
            q = min(4, h)
            cr.new_sub_path()
            cr.arc(x + q, y1 - h + q, q, 3.1416, 4.7124)
            cr.arc(x + bw - q, y1 - h + q, q, 4.7124, 6.2832)
            cr.line_to(x + bw, y1)
            cr.line_to(x, y1)
            cr.close_path()
            rgba(cr, pal["node"], 1 if self.win.bar in (None, i) else 0.35)
            cr.fill()
        if self.has_focus() and self.win.bar is not None:
            rgba(cr, pal["hw"][4])
            cr.set_line_width(2)
            cr.rectangle(20 + self.win.bar * self.slot + 1, y0 - 4, self.slot - 2, y1 - y0 + 4)
            cr.stroke()
        rgba(cr, pal["mut"])
        cr.rectangle(20, y1, W - 40, 1)
        cr.fill()
        a, b, c = d["ticks"]
        self.text(cr, a, 20, H - 15, 150, scale=0.85, color="mut")
        lay_w = 150
        self.text(cr, b, W / 2 - lay_w / 2 - 55, H - 15, lay_w, scale=0.85, color="mut", right=True)
        self.text(cr, c, W - 170, H - 15, 150, scale=0.85, color="mut", right=True)


class Timeline(Drawing):
    """Akkustand ueber die Zeit, dahinter Standby, Ruhezustand und Netzbetrieb."""

    def __init__(self, win):
        super().__init__(win)
        self.set_size_request(-1, 210)
        self.set_has_tooltip(True)
        self.connect("query-tooltip", self.on_tip)
        self.data = None

    def area(self):
        return 48, self.get_allocated_width() - 2, 30, self.get_allocated_height() - 26

    def on_tip(self, _w, x, _y, _kb, tip):
        d, (x0, x1, _t, _b) = self.data, self.area()
        if not d or not x0 <= x <= x1:
            return False
        t = d["start"] + (x - x0) / (x1 - x0) * (d["end"] - d["start"])
        lines = [clock(t, True)]
        i = next((i for i, p in enumerate(d["points"]) if p[0] > t), 0)
        if i:
            (a, p, _), (b, q, _) = d["points"][i - 1:i + 1]
            lines[0] += f"  {de(p + (q - p) * (t - a) / (b - a), 0)} %"
        for p in d["phases"]:
            if p["start"] <= t <= p["end"]:
                lines.append(f"{T(model.KINDS[p['kind']])}, {span(p['end'] - p['start'])}" + (f", {lost(p)}" if p["loss"] is not None or p["charged"] else ""))
        if any(a <= t <= b for a, b in d["ac"]):
            lines.append(T("Am Netz"))
        tip.set_text("\n".join(lines))
        return True

    def on_draw(self, _w, cr):
        d, pal = self.data, self.win.pal
        if not d:
            return
        x0, x1, y0, y1 = self.area()
        X = lambda t: x0 + (min(max(t, d["start"]), d["end"]) - d["start"]) / (d["end"] - d["start"]) * (x1 - x0)
        Y = lambda p: y1 - p / 100 * (y1 - y0)
        names = [(X(p["start"]), X(p["end"]), T(model.KINDS[p["kind"]])) for p in d["phases"]]
        for a, b in d["ac"]:
            rgba(cr, pal["line"], 0.55)
            cr.rectangle(X(a), y0, X(b) - X(a), y1 - y0)
            cr.fill()
            for p in d["phases"]:       # beschriftet wird nur, was neben den Schlafphasen frei bleibt
                if p["end"] > a and p["start"] < b:
                    names.append((X(a), X(p["start"]), T("Am Netz")))
                    a = max(a, p["end"])
            names.append((X(a), X(b), T("Am Netz")))
        for a, b, name in names:
            if b - a > 60:
                self.text(cr, name, a + 3, y0 - 15, b - a - 6, bold=True, scale=0.85)
        for p in d["phases"]:
            a, w = X(p["start"]), max(2, X(p["end"]) - X(p["start"]))
            color = pal["mut"] if p["kind"] == "off" else pal["sleep"]
            hatched = p["kind"] in ("hibernate", "off")
            rgba(cr, color, 0.1 if hatched else 0.3)
            cr.rectangle(a, y0, w, y1 - y0)
            cr.fill()
            if hatched:
                cr.save()
                cr.rectangle(a, y0, w, y1 - y0)
                cr.clip()
                rgba(cr, color, 0.3)
                cr.set_line_width(1)
                for q in range(int(a - (y1 - y0)), int(a + w), 9):
                    cr.move_to(q, y1)
                    cr.line_to(q + (y1 - y0), y0)
                cr.stroke()
                cr.restore()
        for p in (0, 50, 100):
            rgba(cr, pal["line"])
            cr.rectangle(x0, round(Y(p)), x1 - x0, 1)
            cr.fill()
            self.text(cr, f"{p} %", 0, Y(p), 42, scale=0.85, color="mut", right=True)
        cr.save()
        cr.rectangle(x0, 0, x1 - x0, y1 + 3)
        cr.clip()
        cr.set_line_width(2)
        rgba(cr, pal["ink"])
        true_x = lambda t: x0 + (t - d["start"]) / (d["end"] - d["start"]) * (x1 - x0)
        pts, dashed = d["points"], None
        for (a, p, ac), (b, q, _) in zip(pts, pts[1:]):
            # Gestrichelt, wo niemand gemessen hat: im Schlaf oder ohne laufenden Messdienst. Am Netz bleibt der Stand oft lange gleich
            gap = b - a > 1500 and not ac or any(s["start"] < b and s["end"] > a for s in d["phases"])
            if gap != dashed:
                cr.stroke()
                cr.set_dash([4, 4] if gap else [])
                dashed = gap
                cr.move_to(true_x(a), Y(p))
            cr.line_to(true_x(b), Y(q))
        cr.stroke()
        cr.set_dash([])
        cr.restore()
        if pts and d["start"] <= pts[-1][0] <= d["end"]:
            cr.arc(min(X(pts[-1][0]), x1 - 3), Y(pts[-1][1]), 4, 0, 6.3)
            cr.fill()
        for p in d["phases"]:
            a, w = X(p["start"]), X(p["end"]) - X(p["start"])
            if w > 60:
                if p["loss"] is not None:
                    level = next((v for t, v, _ in reversed(pts) if t <= p["start"] + 5), 50)
                    self.text(cr, lost(p), a + 8, y1 - 13 if level > 25 else y0 + 14, w - 12, scale=0.85)
        known = X(pts[0][0]) if pts else x1
        if known - x0 > 240:
            self.text(cr, T("Akkustand nicht aufgezeichnet"), x0 + 10, y0 + 14, known - x0 - 20, scale=0.85, color="mut")
        for t, name in model.axis(d["start"], d["end"]):
            self.text(cr, name, min(max(X(t) - 20, x0), x1 - 42), y1 + 16, 60, scale=0.85, color="mut")


def clock(t, day):
    return (model.day_name(t) + " " if day else "") + time.strftime("%H:%M", time.localtime(t))


def lost(p):
    v = p["loss"]
    if v is None:
        return T("am Netz") if p["charged"] else "–"
    if p["coarse"]:
        return f"≈ −{de(v, 0)} %" if v >= 0.5 else "< 1 %"
    return ("≈ " if p["about"] else "") + (T("kein Verlust") if v < 0.05 else f"−{de(v)} %")


class SleepCard(Gtk.Box):
    """Abschnitt unter dem Diagramm: Akkustand, Schlafphasen und eine Tabelle mit ihrem Verlust."""
    ROWS = 5

    def __init__(self, win):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.win, self.shown, self.every = win, None, False
        self.get_style_context().add_class("card")
        head, words = Gtk.Box(spacing=16), Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.title, self.sub, self.range = win.label("h2", short=True), win.label("mut", short=True), win.label("mut")
        words.pack_start(self.title, False, False, 0)
        words.pack_start(self.sub, False, False, 0)
        self.range.set_valign(Gtk.Align.START)
        head.pack_start(words, True, True, 0)
        self.tool = panel.Tool(win, T("{name} einstellen", name=T("Akku und Schlaf")), lambda: win.open_panel(panel.SLEEP))
        self.tool.set_no_show_all(True)
        self.range.set_margin_top(9)        # auf einer Hoehe mit dem Symbol
        head.pack_end(self.tool, False, False, 0)
        head.pack_end(self.range, False, False, 0)
        self.pack_start(head, False, False, 0)
        self.line = Timeline(win)
        self.pack_start(self.line, False, False, 0)
        self.table = Gtk.Grid(column_spacing=22, row_spacing=9)
        self.pack_start(self.table, False, False, 0)
        self.more = Gtk.Button(halign=Gtk.Align.START, no_show_all=True)
        self.more.connect("clicked", self.on_more)
        self.pack_start(self.more, False, False, 0)

    def on_more(self, *_):
        self.every = not self.every
        self.shown = None
        self.show_data(self.line.data)

    def show_data(self, d):
        self.line.data = d
        self.line.queue_draw()
        if not d:
            self.title.set_text(T("Akkustand und Schlafphasen"))
            self.sub.set_text(T("Der Messdienst hat noch nichts gespeichert."))
            return
        slept, (a, b) = d["sleeps"], (model.day_name(t) for t in (d["start"], d["end"] - 1))
        self.range.set_text(d["name"] or (a if a == b else f"{a} – {b}"))
        if d["loss"] is not None and d["coarse"]:
            self.title.set_text(T("Im Schlaf etwa {p} % Akku verloren", p=de(d["loss"], 0)) if d["loss"] >= 0.5 else T("Im Schlaf kaum Akku verloren"))
        elif d["loss"] is not None:
            self.title.set_text(T("Im Schlaf {p} % Akku verloren", p=de(d["loss"])) if d["loss"] >= 0.05 else T("Im Schlaf kein Akku verloren"))
        else:
            self.title.set_text(T("Akkustand und Schlafphasen"))
        if not slept:
            text = T("In diesem Zeitraum hat der Laptop nicht geschlafen.")
        elif len(slept) == 1:
            text = " → ".join(f"{span(p['end'] - p['start'])} {T(model.KINDS[p['kind']])}" for p in slept[0])
        else:
            text = T("{n} Schlafphasen, zusammen {t}", n=len(slept), t=model.days(d["slept"]))
        if d["charged"]:
            text += T(", davon {n} am Netz", n=d["charged"]) if len(slept) > 1 else T(", am Netz")
        self.sub.set_text(text)
        self.line.get_accessible().set_name(self.title.get_text() + ". " + text)
        rows = list(reversed(d["phases"]))
        self.more.set_visible(len(rows) > self.ROWS)
        self.more.set_label(T("Weniger anzeigen") if self.every else T("Alle {n} anzeigen", n=len(rows)))
        rows = rows if self.every else rows[:self.ROWS]
        cells = [self.cells(p, d["end"] - d["start"] > 90000 or time.localtime(p["start"])[:3] != time.localtime(p["end"])[:3]) for p in rows]
        key = [[p["kind"] for p in rows], cells]
        if key == self.shown:
            return
        self.shown = key
        for w in self.table.get_children():
            w.destroy()
        if rows:
            for x, name in enumerate((T("Zeit"), T("Dauer"), T("Verlust"), T("Leistung"), T("Voller Akku hielte"))):
                self.table.attach(Sheet.words(name, "mut"), x + 1, 0, 1, 1)
        for y, (p, row) in enumerate(zip(rows, cells), 1):
            name = Gtk.Box(spacing=9)
            mark = Gtk.DrawingArea(valign=Gtk.Align.CENTER)
            mark.set_size_request(12, 12)
            mark.connect("draw", self.draw_mark, p["kind"])
            name.pack_start(mark, False, False, 0)
            name.pack_start(self.win.label("name"), False, False, 0)
            name.get_children()[1].set_text(T(model.KINDS[p["kind"]]))
            self.table.attach(name, 0, y, 1, 1)
            for x, text in enumerate(row):
                self.table.attach(Sheet.words(text), x + 1, y, 1, 1)
        self.table.show_all()

    def draw_mark(self, _w, cr, kind):
        rgba(cr, self.win.pal["mut" if kind == "off" else "sleep"], 0.35 if kind in ("hibernate", "off") else 1)
        cr.rectangle(0, 0, 12, 12)
        cr.fill()

    @staticmethod
    def cells(p, day):
        a, b, about = p["start"], p["end"], "≈ " if p["about"] or p["coarse"] else ""
        other = time.localtime(a)[:3] != time.localtime(b)[:3]
        w = p["watt"]
        return [f"{clock(a, day)} – {clock(b, day and other)}", model.days(b - a), lost(p),
                "–" if w is None else about + ("< " + de(0.01, 2) if w < 0.01 else de(w, 2)) + " W",
                "–" if not w or w < 0.01 else about + model.days(p["full"] / w * 3600)]


class Window(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Powermeter")
        self.set_default_size(1160, 900)
        self.set_icon_name("powermeter")
        self.data, self.view, self.bar, self.status, self.pal = None, None, None, None, LIGHT
        self.days = None
        self.peek = self.opened = self.panel = self.shade = None    # Blick auf "jetzt" und die offenen Einstellungen eines Bauteils
        self.cfg, self.values, self.nights, self.worker = load_config(), {}, None, panel.Worker()
        self.controls = panel.Controls(self.on_controls)
        self.period, self.unit, self.stamp, self.loaded = "voll", "w", None, 0.0
        self.icons, self.icon_cache = None, {}
        self.css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), self.css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin=20)
        page = Gtk.EventBox()
        page.get_style_context().add_class("sv")
        self.over = Gtk.Overlay()
        self.over.add(box)
        self.over.connect("get-child-position", self.place_panel)
        page.add(self.over)
        self.scroll = scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroll.add(page)
        self.add(scroll)

        bar = Gtk.Box()
        self.tabs = {}
        bar.pack_start(self.segment([(k, T(n)) for k, n in model.PERIODS] + [("bereich", "")], self.period, self.set_period, self.tabs), False, False, 0)
        self.tabs["bereich"].set_no_show_all(True)
        bar.pack_end(self.segment([("w", "W"), ("wh", "Wh"), ("pct", T("Anteil"))], self.unit, self.set_unit), False, False, 0)
        box.pack_start(bar, False, False, 0)

        head = Gtk.Box(spacing=24)
        words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, valign=Gtk.Align.END)
        self.title = self.label("head", short=True)
        self.sub = self.label("mut", short=True)
        words.pack_start(self.title, False, False, 0)
        words.pack_start(self.sub, False, False, 0)
        head.pack_start(words, True, True, 0)
        self.figs = []
        figs = Gtk.Box(spacing=26, valign=Gtk.Align.END)
        for _ in range(4):
            v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            pair = (self.label("fig"), self.label("mut"))
            for p in pair:
                v.pack_start(p, False, False, 0)
            figs.pack_start(v, False, False, 0)
            self.figs.append(pair)
        head.pack_end(figs, False, False, 0)
        box.pack_start(head, False, False, 0)

        names = Gtk.Box()
        for i, t in enumerate(("Apps", "Hardware")):
            lab = Gtk.Label(use_markup=True, label=f"<b><big>{t}</big></b>" + (f" <small>{T('geschätzt')}</small>" if i == 0 else ""))
            (names.pack_end if i else names.pack_start)(lab, False, False, 10)
        box.pack_start(names, False, False, 0)
        self.flow = Flow(self)
        self.flow.set_size_request(760, 430)
        box.pack_start(self.flow, True, True, 0)
        self.chart = Chart(self)
        box.pack_start(self.chart, False, False, 0)
        self.sleep = SleepCard(self)
        box.pack_start(self.sleep, False, False, 0)
        foot = Gtk.Box(spacing=16)
        menu = Gtk.Menu()
        for name, action in ((T("Verlauf auswerten …"), lambda: HistoryDialog(self).open()),
                             (T("Bauteile einmessen …"), lambda: SeriesDialog(self).open()),
                             (T("Info …"), lambda: InfoWindow(self).show_all())):
            item = Gtk.MenuItem(label=name)
            item.connect("activate", lambda _w, a=action: a())
            menu.append(item)
        menu.show_all()
        cal = Gtk.MenuButton(label=T("Optionen"), popup=menu, direction=Gtk.ArrowType.UP)
        self.gpu, self.note = self.label("mut"), self.label("mut")
        foot.pack_start(self.gpu, False, False, 0)
        foot.pack_end(cal, False, False, 0)
        foot.pack_end(self.note, False, False, 0)
        box.pack_start(foot, False, False, 0)

        self.recolor()
        st = Gtk.Settings.get_default()
        for p in ("gtk-theme-name", "gtk-application-prefer-dark-theme"):
            st.connect("notify::" + p, lambda *_: GLib.idle_add(self.recolor))
        self.hidden = self.paused = False
        self.connect("window-state-event", self.on_state)
        self.refresh()
        # Der Messdienst liefert alle 10 s neue Werte; minimiert ruht die Anzeige
        GLib.timeout_add_seconds(10, self.tick)

    @staticmethod
    def label(cls, short=False):
        lab = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END if short else Pango.EllipsizeMode.NONE)
        lab.get_style_context().add_class(cls)
        return lab

    def segment(self, items, active, action, keep=None):
        box = Gtk.Box()
        box.get_style_context().add_class("seg")
        group = None
        for key, name in items:
            b = Gtk.RadioButton.new_with_label_from_widget(group, name)
            b.set_mode(False)
            group = group or b
            b.set_active(key == active)
            b.connect("toggled", lambda w, k=key: w.get_active() and action(k))
            box.pack_start(b, False, False, 0)
            if keep is not None:
                keep[key] = b
        return box

    def on_state(self, _w, e):
        hidden = bool(e.new_window_state & (Gdk.WindowState.ICONIFIED | Gdk.WindowState.WITHDRAWN))
        if self.hidden and not hidden:
            GLib.idle_add(self.refresh)
        self.hidden = hidden

    def recolor(self):
        ref = Gtk.Window()
        c = ref.get_style_context().get_color(Gtk.StateFlags.NORMAL)
        ref.destroy()
        self.pal = DARK if c.red + c.green + c.blue > 1.5 else LIGHT
        self.css.load_from_data(CSS.format(focus=self.pal["hw"][4], swatches="\n".join(f".sv .hw{i} {{ background: {c}; border-radius: 3px; }}" for i, c in enumerate(self.pal["hw"])) + panel.css(self.pal), **{k: v for k, v in self.pal.items() if k != "hw"}).encode())
        self.queue_draw()

    def icon(self, name):
        if self.icons is None:
            self.icons = {}
            for a in Gio.AppInfo.get_all():
                if a.get_icon():
                    self.icons.setdefault(a.get_display_name(), a.get_icon())
            for f in glob.glob("/etc/xdg/autostart/*.desktop"):
                try:
                    a = Gio.DesktopAppInfo.new_from_filename(f)
                except TypeError:
                    continue
                if a.get_icon():
                    self.icons.setdefault(a.get_display_name(), a.get_icon())
            self.icons.setdefault("Cinnamon", Gio.ThemedIcon.new_from_names(["cinnamon", "user-desktop"]))
            self.icons.setdefault("Synology Drive", Gio.ThemedIcon.new_from_names(["synology-drive", "folder-remote"]))
            self.icons[model.SYSTEM] = Gio.ThemedIcon.new_from_names(["applications-system", "emblem-system-symbolic"])
        scale = self.get_scale_factor()
        if (name, scale) not in self.icon_cache:
            surf = None
            gicon = self.icons.get(name)
            info = gicon and Gtk.IconTheme.get_default().lookup_by_gicon_for_scale(gicon, 20, scale, Gtk.IconLookupFlags.FORCE_SIZE)
            if info:
                try:
                    pix = info.load_icon()
                    surf = (Gdk.cairo_surface_create_from_pixbuf(pix, 1, None), pix.get_width())
                except GLib.Error:
                    pass
            self.icon_cache[(name, scale)] = surf
        return self.icon_cache[(name, scale)]

    def set_period(self, key):
        self.period, self.stamp, self.bar = key, None, None
        self.flow.glide = True
        self.flow.pick = self.flow.hover = None
        self.refresh()

    def set_days(self, first, last):
        """Zeigt einen frei gewaehlten Zeitraum in einem eigenen Reiter."""
        self.days = (first, last)
        a, b = (model.day_name(model.midnight(d)) for d in self.days)
        tab = self.tabs["bereich"]
        tab.set_label(a if a == b else f"{a} – {b}")
        tab.show()
        if tab.get_active():
            self.set_period("bereich")
        else:
            tab.set_active(True)

    def set_bar(self, i):
        self.bar, self.flow.hover, self.flow.glide = i, None, True
        self.stamp = None if i is None else self.stamp
        self.refresh()

    def pick_view(self, old):
        """Bleibt beim gewaehlten Balken, auch wenn neue Daten dazukommen."""
        if self.bar is not None and old is not self.data:
            want = old["ranges"][self.bar][0] if old else None
            starts = [r[0] for r in self.data["ranges"]]
            self.bar = starts.index(want) if want in starts else None
        self.view = self.data if self.bar is None else model.detail(self.data, self.bar, DB)

    # ---------- Einstellungen ----------
    @property
    def shown(self):
        return self.peek or self.view

    def on_controls(self):
        self.sleep.tool.set_visible(bool(self.controls.page(panel.SLEEP)))
        self.flow.queue_draw()
        return False

    def now(self):
        """Solange Einstellungen offen sind, zeigt die Mitte die letzte halbe Minute, damit Aenderungen sofort sichtbar sind."""
        if self.panel and self.opened != panel.SLEEP:
            self.peek = model.now(self.status, self.panel.factor)
            self.flow.glide = True
            self.flow.move()
            self.panel.show_effect()
            self.update_head()

    def open_panel(self, key):
        if self.opened == key or self.paused:
            return self.close_panel()
        kept = self.drop_panel() if self.panel else self.flow.pick
        try:
            with open(os.path.join(measure.folder(), "messwerte.json")) as f:
                self.values = measure.valid(json.load(f))
        except (OSError, ValueError):
            self.values = {}
        if key == panel.SLEEP:
            try:
                self.nights = model.nights(self.status, DB)
            except (OSError, sqlite3.Error):
                self.nights = None
        new = panel.Panel(self, key, self.controls, self.worker)
        if not new.names:       # zum Beispiel, wenn inzwischen kein WLAN mehr verbunden ist
            new.destroy()
            return None
        self.panel, self.opened, self.kept = new, key, kept
        self.shade = Gtk.EventBox(visible_window=False, above_child=True)
        self.shade.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.shade.connect("button-press-event", self.on_shade)
        self.over.add_overlay(self.shade)
        self.over.add_overlay(new)
        self.shade.show()
        new.show_all()
        self.flow.hover, self.flow.pick = None, None if key == panel.SLEEP else ("h", key)
        self.sleep.tool.set_open(key == panel.SLEEP)
        self.flow.move()
        self.now()
        self.fade(new, 0, 1)
        new.child_focus(Gtk.DirectionType.TAB_FORWARD)
        return None

    def fade(self, widget, start, end, then=None):
        widget.slide = start
        began = []

        def frame(_w, clock):
            t = clock.get_frame_time() / 1e6
            began.append(t) if not began else None
            e = panel.ease((t - began[0]) / 0.2) if panel.smooth() else 1
            widget.slide = start + (end - start) * e
            widget.set_opacity(widget.slide)
            self.over.queue_resize()
            if e >= 1 and then:
                then()
            return e < 1
        widget.set_opacity(start)
        widget.add_tick_callback(frame)

    def drop_panel(self):
        """Blendet die Einstellungen aus. Liefert die Auswahl, die vorher galt."""
        old, self.panel, self.opened, self.peek = self.panel, None, None, None
        self.shade.destroy()
        self.sleep.tool.set_open(False)
        old.set_sensitive(False)
        self.fade(old, 1, 0, lambda: GLib.idle_add(old.destroy))
        return self.kept

    def close_panel(self):
        if self.panel:
            self.flow.pick = self.drop_panel()
            self.flow.glide = True
            self.flow.move()
            self.update_head()
            self.flow.grab_focus()

    def on_shade(self, _w, e):
        x, y = self.shade.translate_coordinates(self.flow, e.x, e.y)
        tool = self.flow.tool_at(x, y)
        x, y = self.shade.translate_coordinates(self.sleep.tool, e.x, e.y)
        if 0 <= x < self.sleep.tool.get_allocated_width() and 0 <= y < self.sleep.tool.get_allocated_height():
            tool = panel.SLEEP
        if tool is None or tool == self.opened:
            self.close_panel()
        else:
            self.open_panel(tool)
        return True

    def place_panel(self, over, child, spot):
        """Neben die Zeile des Bauteils, aber immer ganz im sichtbaren Teil der Seite."""
        W, H = over.get_allocated_width(), over.get_allocated_height()
        if not isinstance(child, panel.Panel):
            spot.x = spot.y = 0
            spot.width, spot.height = W, H
            return True
        air = child.AIR
        w = min(panel.WIDTH + 2 * air, W)
        h = child.get_preferred_height_for_width(w)[1]
        if not hasattr(child, "anchor"):
            if child.key == panel.SLEEP:
                x, y = self.sleep.tool.translate_coordinates(over, 0, self.sleep.tool.get_allocated_height() // 2)
                x -= 12
            else:
                row = next((r for r in self.flow.rows if r[0] == ("h", child.key)), None) or (None, self.flow.get_allocated_width(), 0, 0, 0)
                x, y = self.flow.translate_coordinates(over, int(row[1]) - 24, int(row[2] + row[4] / 2))
            child.anchor = x, y
            v = self.scroll.get_vadjustment()
            child.room = v.get_value(), v.get_value() + v.get_page_size()
        x, y = child.anchor
        top, end = child.room
        y = min(max(y - 46 - air, top), max(end - h, top))
        spot.x, spot.y = int(max(0, x - w + air) + 18 * (1 - getattr(child, "slide", 1))), int(max(0, min(y, H - h)))
        spot.width, spot.height = w, h
        return True

    def set_unit(self, key):
        self.unit = key
        self.update_head()
        self.flow.queue_draw()
        self.chart.queue_draw()

    def tick(self):
        if not self.hidden and not self.paused:
            self.refresh()
        return True

    def refresh(self):
        self.status = model.load_status(STATUS)
        self.error = None
        try:
            mtime, old = os.stat(DB).st_mtime, self.data
            if mtime != self.stamp or time.monotonic() - self.loaded > 60:
                self.data = model.load(self.period, self.status, DB, days=self.days)
                self.stamp, self.loaded = mtime if self.period != "live" else None, time.monotonic()
                self.sleep.show_data(model.timeline(self.period, self.status, DB, days=self.days))
            self.pick_view(old)
        except (OSError, sqlite3.Error):
            if not self.data:
                self.error = T("Der Messdienst hat noch nichts gespeichert.")
        if self.panel:
            self.panel.follow()
            self.now()
        self.update_head()
        self.flow.queue_draw()
        self.chart.queue_draw()
        return False

    def update_head(self):
        d, s = self.shown, self.status
        has = bool(d and d["apps"] and d["wh"] > 0)
        sel = self.flow.sel
        pct = lambda v, t: "0 %" if not t or v <= 0 else "< 1 %" if v / t < 0.01 else de(v / t * 100, 0) + " %"
        best = lambda pairs: max(pairs, key=lambda p: p[1])
        apps = dict(d["apps"]) if has else {}
        if not has:
            title = T("Noch keine Daten")
            sub = self.error or T("Gemessen wird nur im Akkubetrieb. Zieh das Netzteil ab, nach etwa einer Minute erscheinen die ersten Werte.")
            if s and s["fresh"] and not s["battery"]:
                sub = T("Es wurde kein Akku gefunden.")
        elif sel and sel[0] == "a" and sel[1] in apps:
            v = apps[sel[1]]
            m = best([(HW[i][0], x) for i, x in enumerate(v)])
            title = f"{T(sel[1])}: {self.flow.shown(sum(v))}"
            sub = T("{p} vom Gesamtverbrauch, größter Posten: {name} ({q})", p=pct(sum(v), d["wh"]), name=T(m[0]), q=pct(m[1], sum(v)))
        elif sel and sel[0] == "h":
            i, v = sel[1], d["hw"][sel[1]]
            m = best([(n, a[i]) for n, a in apps.items()])
            title = f"{T(HW[i][0])}: {self.flow.shown(v)}"
            sub = T("{p} vom Gesamtverbrauch, größter Anteil: {name} ({q})", p=pct(v, d["wh"]), name=T(m[0]), q=pct(m[1], v))
        else:
            title = T("{name} zieht am meisten Strom", name=T(d["top"])) if d["top"] else T("Stromverbrauch")
            sub = T("App, Hardware oder Balken anklicken, um nur diesen Teil zu sehen.")
        if has and self.bar is not None:
            sub = T("Nur {t}. Balken noch einmal anklicken für den ganzen Zeitraum.", t=self.data["bar_names"][self.bar]) if not sel else f"{self.data['bar_names'][self.bar]}: {sub}"
        if self.peek:
            sub = T("In der letzten halben Minute: {was}", was=sub)
        self.title.set_text(title)
        self.sub.set_text(sub)
        d = self.view
        has = bool(d and d["apps"] and d["wh"] > 0)
        self.flow.get_accessible().set_name(f"{title}. {sub}")

        figs = [("–", T("verbraucht")), ("–", T("im Schnitt")), ("–", T("auf Akku")), ("–", T("Restlaufzeit"))]
        if has:
            figs[:3] = [(self.flow.amount(d["wh"]), T("verbraucht")), (de(d["wh"] * 3600 / d["seconds"]) + " W", T("im Schnitt")),
                        (span(d["seconds"]), T("auf Akku"))]
        left, full = model.runtime(s)
        if s and s["battery"]:
            note = T("Akku {p} %", p=de(s["battery"]["percent"], 0)) + (T(", voll ca. {t}", t=span(full)) if full else "")
            figs[3] = (T("noch {t}", t=span(left)) if left is not None and s["on_battery"] else (T("am Netz") if not s["on_battery"] else "–"), note)
        for (a, b), (v, t) in zip(self.figs, figs):
            a.set_text(v)
            b.set_text(t)
        state = (s or {}).get("nvidia")
        self.gpu.set_text({"suspended": T("NVIDIA-Grafik: im Ruhezustand"), "active": T("NVIDIA-Grafik: aktiv, zählt zu „Übriges“")}.get(state, ""))
        self.note.set_text(T("Messdienst läuft nicht") if not s or not s["fresh"] else
                           (T("Aktualisiert sich von selbst") if s["on_battery"] else T("Am Netz pausiert die Messung")))


class SeriesDialog(Gtk.Dialog):
    """Fuehrt durch die Messreihe."""

    def __init__(self, win):
        super().__init__(title=T("Bauteile einmessen"), transient_for=win, modal=True, resizable=False)
        self.win, self.series, self.rig, self.guard, self.timer, self.cookie = win, None, None, None, 0, 0
        self.battery, self.energy = Battery(""), Energy("")
        box = self.get_content_area()
        box.set_property("margin", 18)
        box.set_spacing(14)
        self.text = Gtk.Label(xalign=0, wrap=True, max_width_chars=64, width_chars=64, selectable=True)
        self.bar = Gtk.ProgressBar(show_text=True, no_show_all=True)
        box.pack_start(self.text, False, False, 0)
        box.pack_start(self.bar, False, False, 0)
        self.stop = self.add_button(T("Schließen"), Gtk.ResponseType.CLOSE)
        self.go = self.add_button(T("Starten"), Gtk.ResponseType.OK)
        self.connect("response", self.on_response)
        self.connect("destroy", self.on_destroy)

    def open(self):
        note = ""
        t = devices.keyboard_timeout()
        if t is not None and t < 300:
            d = devices.keyboard().dir
            note = ("\n\n" + T("Dein Tastaturlicht geht nach {t} Sekunden von selbst aus, das ist zu kurz zum Messen. Mit diesem Befehl im Terminal bleibt es 5 Minuten an, danach dieses Fenster neu öffnen:", t=t)
                    + f"\n\necho 5m | sudo tee {d}/stop_timeout\n\n" + T("Ohne den Befehl stimmt nur der Wert für das Tastaturlicht nicht."))
        self.text.set_text("\n\n".join((
            T("Die App schaltet nacheinander Tastaturlicht, Bildschirm, WLAN, Bluetooth, SSD, Webcam und Ton an und aus und misst jedes Mal den Unterschied am Akku. Das dauert knapp 30 Minuten."),
            "\n".join((T("• Zieh das Netzteil ab, der Akku sollte über 40 % haben."), T("• Schließ alle anderen Programme."),
                       T("• Drück direkt vor dem Start eine Taste und lass den Laptop dann in Ruhe."))),
            T("Zwischendurch wird der Bildschirm zweimal für eine halbe Minute schwarz, WLAN und Bluetooth sind zeitweise weg, und ein leiser Ton ist zu hören. Beim WLAN-Test gehen leere Datenpakete an deinen Router, nichts davon ins Internet. Am Ende stellt die App alles wieder so ein wie vorher."))) + note)
        self.show_all()
        self.go.grab_focus()

    def on_response(self, _d, answer):
        if answer == Gtk.ResponseType.OK:
            self.start()
        else:
            self.destroy()

    def counter(self):
        e = self.energy.read()
        return (e[0], e[1].get("package-0", 0) + e[1].get("dram", 0)) if e else None

    def start(self):
        b = self.battery.read()
        if not b or b["status"] != "Discharging":
            self.text.set_text(T("Der Laptop hängt noch am Netzteil. Zieh es ab, warte ein paar Sekunden und drück dann noch einmal auf Starten."))
            return
        if b["percent"] < 40:
            self.text.set_text(T("Der Akku hat nur noch {p} %. Lade ihn zuerst auf mindestens 40 %.", p=de(b["percent"], 0)))
            return
        if not self.counter():
            self.text.set_text(T("Der Messdienst läuft nicht. Ohne ihn lassen sich die Schwankungen des Prozessors nicht herausrechnen."))
            return
        self.cookie = self.win.get_application().inhibit(self.win, Gtk.ApplicationInhibitFlags.IDLE, T("Messreihe läuft"))
        self.guard, self.rig = devices.Guard(), devices.Rig()
        self.series = measure.Series(self.rig.tests(), self.battery.read, self.counter, time.monotonic)
        self.win.paused = True
        self.go.set_sensitive(False)
        self.stop.set_label(T("Abbrechen"))
        self.bar.show()
        self.timer = GLib.timeout_add_seconds(1, self.tick)

    def tick(self):
        s = self.series
        s.tick()
        self.bar.set_fraction(min(1, s.elapsed / s.total))
        self.bar.set_text(T("noch etwa {t}", t=span(max(60, s.total - s.elapsed))))
        self.text.set_text(T("Messreihe läuft: {name}", name=s.current.title) + "\n\n"
                           + T("Bitte nichts anfassen, auch wenn der Bildschirm kurz schwarz wird."))
        if not s.done:
            return True
        self.timer = 0
        self.release()
        self.bar.hide()
        self.stop.set_label(T("Schließen"))
        self.go.set_sensitive(True)
        self.go.set_label(T("Noch einmal messen"))
        if s.error:
            self.text.set_text(s.error + " " + T("Die Messreihe wurde beendet, bisherige Werte bleiben unverändert."))
            return False
        values, lines, raw = s.results()
        try:
            measure.save(values, raw)
            end = T("Ab jetzt rechnet die App mit diesen Werten.")
        except OSError as e:
            end = T("Das Ergebnis konnte nicht gespeichert werden: {e}", e=e.strerror)
        self.text.set_text(T("Fertig. Alles ist wieder eingestellt wie vorher.") + "\n\n" + "\n".join("• " + x for x in lines) + "\n\n" + end)
        return False

    def release(self):
        self.win.paused = False
        if self.rig:
            self.rig.close()
            self.rig = None
        if self.guard:
            self.guard.restore()
            self.guard = None
        if self.cookie:
            self.win.get_application().uninhibit(self.cookie)
            self.cookie = 0

    def on_destroy(self, *_):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        if self.series:
            self.release()


class Sheet(Gtk.Window):
    """Zusatzfenster im Stil der App: Ueberschrift, Karten, Knopfleiste."""

    def __init__(self, win, title, sub, size):
        super().__init__(title=title, transient_for=win, destroy_with_parent=True)
        self.main, self.pal = win, win.pal
        self.set_default_size(*size)
        self.connect("key-press-event", lambda _w, e: e.keyval == Gdk.KEY_Escape and (self.destroy() or True))
        page = Gtk.EventBox()
        page.get_style_context().add_class("sv")
        self.add(page)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.add(outer)
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        outer.pack_start(scroll, True, True, 0)
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin=22)
        scroll.add(self.box)
        head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        head.pack_start(self.words(title, "head"), False, False, 0)
        head.pack_start(self.words(sub, "mut"), False, False, 0)
        self.box.pack_start(head, False, False, 0)
        self.buttons = Gtk.Box(spacing=10, margin=16, halign=Gtk.Align.END)
        outer.pack_end(self.buttons, False, False, 0)

    @staticmethod
    def words(text, cls=None):
        lab = Gtk.Label(label=text, xalign=0, yalign=0, wrap=True, max_width_chars=60, hexpand=True)
        if cls:
            lab.get_style_context().add_class(cls)
        return lab

    def card(self, title, sub=None):
        c = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        c.get_style_context().add_class("card")
        top = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        top.pack_start(self.words(title, "h2"), False, False, 0)
        if sub:
            top.pack_start(self.words(sub, "mut"), False, False, 0)
        c.pack_start(top, False, False, 0)
        self.box.pack_start(c, False, False, 0)
        return c

    def button(self, text, action):
        b = Gtk.Button(label=text)
        b.connect("clicked", lambda *_: action())
        self.buttons.pack_start(b, False, False, 0)
        return b


class ResultChart(Drawing):
    """Gemessene Werte als Balken, mit Strich fuer die Unsicherheit."""
    ROW = 34

    def __init__(self, win, items):
        super().__init__(win)
        self.items = items
        self.set_size_request(-1, self.ROW * len(items))
        self.get_accessible().set_name("; ".join(f"{n} {note}: {de(w, 2) + ' W' if w is not None else ''}" for n, w, _e, note in items))

    def on_draw(self, _w, cr):
        pal, W = self.win.pal, self.get_allocated_width()
        top = max([w + e for _n, w, e, _t in self.items if w is not None] or [1])
        x0, x1 = W * 0.44, W - 130
        for i, (name, w, err, note) in enumerate(self.items):
            y = i * self.ROW + self.ROW / 2
            shown = self.text(cr, name, 0, y, W * 0.18, bold=True)
            if w is None:
                self.text(cr, note, x0, y, W - x0, scale=0.9, color="mut")
                continue
            self.text(cr, note, max(W * 0.18, shown + 10), y, x0 - max(W * 0.18, shown + 10) - 10, scale=0.9, color="mut")
            k = (x1 - x0) / top
            rgba(cr, pal["node"])
            cr.rectangle(x0, y - 7, max(2, w * k), 14)
            cr.fill()
            a, b = x0 + max(0, w - err) * k, x0 + (w + err) * k
            for width, color in ((4, pal["band"]), (2, pal["hw"][4])):
                rgba(cr, color)
                cr.set_line_width(width)
                cr.move_to(a, y)
                cr.line_to(b, y)
                cr.stroke()
            v = self.text(cr, f"± {de(max(0.01, err), 2)}", W - 60, y, 60, scale=0.9, color="mut", right=True)
            self.text(cr, f"{de(w, 2)} W", W - 130, y, 130 - v - 8, bold=True, right=True)


class InfoWindow(Sheet):
    """Erklaert, wie jede Zahl entsteht, und zeigt die Ergebnisse der Messreihe."""

    def __init__(self, win):
        super().__init__(win, T("So entstehen die Zahlen"),
                         T("Der Akku meldet den Gesamtverbrauch. Die App teilt ihn auf Bauteile und Apps auf, die Summe stimmt deshalb immer."), (820, 860))
        cfg = load_config()
        try:
            known = model.learned(DB)
        except (OSError, sqlite3.Error):
            known = {}
        values, items, when, span_cpu = {}, [], None, None
        try:
            path = os.path.join(measure.folder(), "messreihe-rohdaten.json")
            with open(path) as f:
                values, self.lines, items, span_cpu = measure.report(json.load(f))
            when = time.strftime("%d.%m.%Y %H:%M" if GERMAN else "%Y-%m-%d %H:%M", time.localtime(os.stat(path).st_mtime))
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            self.lines = []

        w = lambda v, n=2: de(v, n) + " W"
        idle = float(known.get("base_cpu", IDLE_MAX["base_cpu"]))
        loss = values.get("verlust")
        got = lambda key: T("eingemessen") if key in values else T("geschätzt")
        c = self.card(T("Bauteile"))
        self.table(c, [
            (0, T("gemessen"), T("Energiezähler im Prozessor. Davon gelten zurzeit {w} als Leerlauf, der Rest wird nach Rechenzeit auf die Apps verteilt.", w=w(idle))),
            (1, T("gemessen"), T("Eigener Energiezähler, verteilt nach der Zeit, die jede App die Grafik nutzt.")),
            (2, T("gemessen"), T("Eigener Energiezähler. Der Anteil je App ist eine Näherung über die Rechenzeit.")),
            (3, got("wlan"), T("WLAN {a} im Leerlauf und {b} J je MB, SSD {c} im Leerlauf (Annahme) und {d} bei voller Arbeit. SSD-Zugriffe zählen zur App, WLAN-Verkehr lässt sich keiner App zuordnen.",
                               a=w(values.get("wlan", cfg["wlan_leerlauf"])), b=de(values.get("wlan_joule_pro_mb", cfg["wlan_joule_pro_mb"]), 2),
                               c=w(cfg["ssd_leerlauf"]), d=w(values.get("ssd_aktiv", cfg["ssd_aktiv"]), 1))),
            (6, T("eingemessen") if {"tastatur", "bluetooth", "webcam", "ton"} & set(values) else T("nicht eingemessen"),
             T("Tastaturlicht, Bluetooth, Webcam und Ton zählen mit ihrem gemessenen Wert, solange sie eingeschaltet sind.")),
            (4, got("display"), T("Grundlast {a}, bei voller Helligkeit {b}. Dazwischen rechnet die App mit der eingestellten Helligkeit.",
                                  a=w(values.get("display_grund", cfg["bildschirm_min"]), 1),
                                  b=w(values["display_grund"] + values["display"][-1][1] if "display" in values and "display_grund" in values else cfg["bildschirm_max"], 1))),
            (5, T("berechneter Rest"), T("Was der Akku liefert und keinem Bauteil zugeordnet werden kann, zum Beispiel Chipsatz und Lüfter.")),
        ])
        c = self.card(T("Ergebnis der Messreihe"), T("Messreihe vom {t}", t=when) if when else None)
        if items:
            c.pack_start(ResultChart(win, items), False, False, 0)
            text = T("± und der blaue Strich zeigen, wie weit der Wert durch Schwankungen während der Messung danebenliegen kann.")
            if span_cpu:
                text += " " + T("Der Prozessor brauchte dabei {a} bis {b}, das ist herausgerechnet.", a=w(span_cpu[0], 1), b=w(span_cpu[1], 1))
            c.pack_start(self.words(text, "mut"), False, False, 0)
        else:
            c.pack_start(self.words(T("Es gibt noch kein Ergebnis. Starte zuerst „Bauteile einmessen“.")), False, False, 0)
        c = self.card(T("Annahmen"))
        self.table(c, [(None, a, b) for a, b in (
            (T("Ohne App"), T("Was der Laptop auch ohne offene Programme braucht: Bildschirm, WLAN, SSD im Leerlauf, weitere Geräte, Übriges und der Leerlauf des Prozessors (höchstens {w}). Das Betriebssystem selbst steht unter „Systemdienste“ und beim Namen des Desktops, zum Beispiel „Cinnamon“.", w=w(IDLE_MAX["base_cpu"], 1))),
            (T("Verluste"), T("Auf Prozessor, Grafik und Arbeitsspeicher kommen {p} % für die Stromversorgung dazu (gemessen).", p=de(loss * 100, 0)) if loss is not None
             else T("Verluste der Stromversorgung sind noch nicht gemessen und stecken in „Übriges“.")),
            (T("Restlaufzeit"), T("Akkustand geteilt durch den mittleren Verbrauch der letzten 10 Minuten. Eine andere Helligkeit wirkt sofort.")),
            (T("Messung"), T("Alle {n} Sekunden, nur im Akkubetrieb. Zeit im Standby zählt nicht mit.", n=de(cfg["intervall"], 0))),
            (T("Schlafphasen"), T("Verglichen wird der Akkustand vor und nach dem Schlaf. Beim Wechsel vom Standby in den Ruhezustand ist er meist unbekannt. Dann ist nur die Summe gemessen und die Aufteilung mit ≈ geschätzt.")),
            (T("Verlauf"), T("5-Minuten-Werte, 90 Tage lang, nur auf diesem Rechner und nur für dein Benutzerkonto lesbar.")),
            (T("NVIDIA-Grafik"), T("Hat hier keinen lesbaren Zähler. Ist sie aktiv, steckt ihr Verbrauch in „Übriges“.")),
        ) if a != T("NVIDIA-Grafik") or (win.status or {}).get("nvidia")])
        if self.lines:
            self.copy = self.button(T("Ergebnis kopieren"), self.on_copy)
        self.button(T("Bauteile einmessen …"), lambda: (self.destroy(), SeriesDialog(win).open()))
        self.button(T("Schließen"), self.destroy).grab_focus()

    def table(self, card, rows):
        g = Gtk.Grid(column_spacing=12, row_spacing=14)
        for y, (color, a, b) in enumerate(rows):
            if color is None:
                left = self.words(a[:1].upper() + a[1:], "name")
            else:
                dot = Gtk.Box(valign=Gtk.Align.START, margin_top=4)
                dot.set_size_request(12, 12)
                dot.get_style_context().add_class(f"hw{color}")
                g.attach(dot, 0, y, 1, 1)
                left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
                left.pack_start(self.words(T(HW[color][0]), "name"), False, False, 0)
                left.pack_start(self.words(a, "mut"), False, False, 0)
            left.set_hexpand(False)
            left.set_size_request(150, -1)
            g.attach(left, 1, y, 1, 1)
            g.attach(self.words(b), 2, y, 1, 1)
        card.pack_start(g, False, False, 0)

    def on_copy(self):
        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text("\n".join("• " + x for x in self.lines), -1)
        self.copy.set_label(T("Kopiert"))


class CompareChart(Drawing):
    """Je Zeile zwei Balken, oben der erste und unten der zweite Tag."""
    ROW = 42

    def __init__(self, win, rows, top):
        super().__init__(win)
        self.rows, self.top = rows, top
        self.set_size_request(300, self.ROW * len(rows))
        self.get_accessible().set_name("; ".join(f"{T(n)}: {de(a, 2)} W, {de(b, 2)} W" for n, (a, b) in rows))

    def on_draw(self, _w, cr):
        W = self.get_allocated_width()
        x0, x1 = W * 0.4, W - 62
        for i, (name, pair) in enumerate(self.rows):
            y = i * self.ROW + self.ROW / 2
            self.text(cr, T(name), 0, y, x0 - 12)
            for v, dy, alpha in ((pair[0], -8, 0.4), (pair[1], 8, 1)):
                rgba(cr, self.win.pal["node"], alpha)
                cr.rectangle(x0, y + dy - 6, max(1, v / self.top * (x1 - x0)), 12)
                cr.fill()
                self.text(cr, f"{de(v, 2)} W", W - 62, y + dy, 62, scale=0.85, right=True)


class CompareWindow(Sheet):
    """Stellt zwei Tage gegenueber."""

    def __init__(self, win, day_a, day_b):
        d = model.compare(day_a, day_b, DB)
        a, b = d["sides"]
        super().__init__(win, T("{a} und {b} im Vergleich", a=a["name"], b=b["name"]),
                         T("Mittlere Leistung in Watt, damit unterschiedlich lange Akkuzeiten vergleichbar sind."), (1000, 760))
        both = Gtk.Box(spacing=16, homogeneous=True)
        for side, alpha in ((a, 0.4), (b, 1)):
            card = Gtk.Box(spacing=12)
            card.get_style_context().add_class("card")
            key = Gtk.DrawingArea(valign=Gtk.Align.CENTER)
            key.set_size_request(14, 38)
            key.connect("draw", lambda _w, cr, al=alpha: (rgba(cr, win.pal["node"], al), cr.paint()) and False)
            card.pack_start(key, False, False, 0)
            t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            t.pack_start(self.words(f"{side['name']}: {de(side['wh'] * 3600 / side['seconds'], 1)} W", "h2"), False, False, 0)
            t.pack_start(self.words(T("{wh} Wh in {t} auf Akku", wh=de(side["wh"]), t=span(side["seconds"])), "mut"), False, False, 0)
            card.pack_start(t, True, True, 0)
            both.pack_start(card, True, True, 0)
        self.box.pack_start(both, False, False, 0)
        top = max(v for rows in (d["apps"], d["hw"]) for _n, pair in rows for v in pair) or 1
        both = Gtk.Box(spacing=16, homogeneous=True)
        for title, rows in (("Apps", d["apps"]), ("Hardware", d["hw"])):
            c = self.card(title)
            self.box.remove(c)
            c.pack_start(CompareChart(win, rows, top), False, False, 0)
            both.pack_start(c, True, True, 0)
        self.box.pack_start(both, False, False, 0)
        self.button(T("Schließen"), self.destroy).grab_focus()


class HistoryDialog(Gtk.Dialog):
    """Zeitraum aus dem gespeicherten Verlauf waehlen, anzeigen oder als Tabelle speichern."""

    def __init__(self, win):
        super().__init__(title=T("Verlauf auswerten"), transient_for=win, modal=True, resizable=False)
        self.win, self.days = win, []
        box = self.get_content_area()
        box.set_property("margin", 18)
        box.set_spacing(12)
        self.info = Gtk.Label(xalign=0, wrap=True, max_width_chars=70)
        box.pack_start(self.info, False, False, 0)
        both = Gtk.Box(spacing=18, homogeneous=True)
        self.cals = []
        for name in (T("Von"), T("Bis")):
            v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            c = Gtk.Calendar()
            lab = Gtk.Label(label=name, xalign=0)
            lab.set_mnemonic_widget(c)
            v.pack_start(lab, False, False, 0)
            v.pack_start(c, False, False, 0)
            c.connect("month-changed", self.mark)
            c.connect("day-selected", self.check)
            both.pack_start(v, True, True, 0)
            self.cals.append(c)
        box.pack_start(both, False, False, 0)
        self.add_button(T("Schließen"), Gtk.ResponseType.CLOSE)
        self.save = self.add_button(T("Als Tabelle speichern …"), Gtk.ResponseType.APPLY)
        self.both = self.add_button(T("Beide Tage vergleichen"), Gtk.ResponseType.YES)
        self.show_ = self.add_button(T("Anzeigen"), Gtk.ResponseType.OK)
        self.connect("response", self.on_response)

    def open(self):
        try:
            self.days = model.days_with_data(DB)
        except (OSError, sqlite3.Error):
            pass
        if self.days:
            first = model.day_name(model.midnight(self.days[0]))
            self.intro = T("Gespeichert ist der Verlauf ab {t}, in Schritten von 5 Minuten und für 90 Tage. Tage mit Werten sind fett.", t=first)
            for c, d in zip(self.cals, self.win.days or (self.days[-1], self.days[-1])):
                c.select_month(d[1] - 1, d[0])
                c.select_day(d[2])
                self.mark(c)
        else:
            self.intro = T("Es ist noch kein Verlauf gespeichert.")
        self.check()
        self.show_all()

    def mark(self, c):
        y, m, _d = c.get_date()
        c.clear_marks()
        for d in self.days:
            if d[:2] == (y, m + 1):
                c.mark_day(d[2])

    def chosen(self):
        return [(y, m + 1, max(1, d)) for y, m, d in (c.get_date() for c in self.cals)]

    def check(self, *_):
        if not hasattr(self, "intro"):
            return
        a, b = self.chosen()
        some = any(a <= d <= b for d in self.days)
        text = "" if some or not self.days else T("In diesem Zeitraum gibt es keine Werte.") if a <= b else T("„Von“ liegt nach „Bis“.")
        self.info.set_text(self.intro + ("\n" + text if text else "\n "))
        self.save.set_sensitive(some)
        self.show_.set_sensitive(some)
        self.both.set_sensitive(a != b and a in self.days and b in self.days)

    def on_response(self, _d, answer):
        a, b = self.chosen()
        if answer == Gtk.ResponseType.OK:
            self.win.set_days(a, b)
        elif answer == Gtk.ResponseType.YES:
            CompareWindow(self.win, a, b).show_all()
        elif answer == Gtk.ResponseType.APPLY:
            dlg = Gtk.FileChooserNative.new(T("Als Tabelle speichern …"), self, Gtk.FileChooserAction.SAVE, None, None)
            dlg.set_do_overwrite_confirmation(True)
            dlg.set_current_name("powermeter-%04d-%02d-%02d.csv" % b)
            path = dlg.get_filename() if dlg.run() == Gtk.ResponseType.ACCEPT else None
            dlg.destroy()
            if path:
                try:
                    n = model.export(path, model.midnight(a), model.midnight(b, 1), DB)
                    self.info.set_text(self.intro + "\n" + T("{n} Zeilen gespeichert.", n=n))
                except (OSError, sqlite3.Error) as e:
                    self.info.set_text(self.intro + "\n" + T("Das Ergebnis konnte nicht gespeichert werden: {e}", e=e))
            return
        self.destroy()


def start_service():
    """Startet den Messdienst des Benutzers, falls er seit der Anmeldung noch nicht laeuft, etwa direkt nach der Installation."""
    status = model.load_status(STATUS)
    if not status or not status["fresh"]:
        try:
            Gio.Subprocess.new(["systemctl", "--user", "start", "--no-block", "powermeter.service"],
                               Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_SILENCE)
        except GLib.Error:
            pass    # das Fenster meldet dann "Messdienst läuft nicht"


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="de.powermeter.App")

    def do_activate(self):
        if "STROM_DB" not in os.environ:
            start_service()
        win = self.get_active_window() or Window(self)
        win.show_all()
        win.present()


if __name__ == "__main__":
    GLib.set_prgname("powermeter")
    GLib.set_application_name("Powermeter")
    measure.adopt()
    measure.refresh()
    sys.exit(App().run(sys.argv))
