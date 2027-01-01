# SPDX-License-Identifier: GPL-3.0-or-later
"""Einstellungen eines Bauteils: erscheinen im Fenster neben der Zeile, wirken sofort und zeigen, was sie bringen."""
import math
import threading
import time

from gi.repository import Gdk, GLib, Gtk, Pango

import measure
import model
import settings
from i18n import T, num as de
from model import HW, span
from settings import AC, BAT

WIDTH, SLEEP = 442, "schlaf"
PAGES = {0: ("profil",), 3: ("wlan",), 6: ("tastatur", "bluetooth"), 4: ("helligkeit", "abdunkeln", "aus"),
         SLEEP: ("deckel", "leerlauf", "schlafart", "grenze")}
# Schraubenschluessel, nach dem Symbol "wrench" von Lucide (ISC-Lizenz), in einem Feld von 24 x 24
WRENCH = [(14.7, 6.3), (14.32, 6.69, 14.32, 7.31, 14.7, 7.7), (16.3, 9.3), (16.69, 9.68, 17.31, 9.68, 17.7, 9.3), (21.47, 5.53),
          (22.5, 7.81, 22.01, 10.48, 20.25, 12.25), (18.48, 14.01, 15.81, 14.5, 13.53, 13.47), (6.62, 20.38),
          (5.79, 21.21, 4.45, 21.21, 3.62, 20.38), (2.79, 19.55, 2.79, 18.21, 3.62, 17.38), (10.53, 10.47),
          (9.5, 8.19, 9.99, 5.52, 11.75, 3.75), (13.52, 1.99, 16.19, 1.5, 18.47, 2.53)]
CSS = """
.sv .dlg {{ background: {card}; border-radius: 16px; border: 1px solid {edge}; box-shadow: 0 6px 18px {shadow}; padding: 17px 19px 11px; }}
.sv .dlg .seg {{ background: {well}; }}
.sv .dlg .seg button {{ padding: 6px 6px; }}
.sv .dlg .seg button:hover:not(:checked) {{ background: {hov}; }}
.sv .dlg .tabs button {{ padding: 8px 6px; }}
.sv .dlg separator {{ background: {line}; min-height: 1px; }}
.sv .dlg switch, .sv .dlg switch:backdrop {{ background: {track}; border: none; border-radius: 13px; min-width: 44px; min-height: 26px; box-shadow: none; transition: background 180ms; }}
.sv .dlg switch slider, .sv .dlg switch slider:backdrop {{ background: #ffffff; border: none; border-radius: 10px; min-width: 20px; min-height: 20px; margin: 3px; box-shadow: none; }}
.sv .dlg switch image {{ color: transparent; }}
.sv .dlg scale {{ padding: 8px 0; min-height: 10px; }}
.sv .dlg scale trough, .sv .dlg scale trough:backdrop {{ background: {track}; border: none; border-radius: 3px; min-height: 6px; box-shadow: none; }}
.sv .dlg scale highlight {{ border: none; border-radius: 3px; min-height: 6px; box-shadow: none; }}
.sv .dlg scale slider, .sv .dlg scale slider:backdrop {{ background: #ffffff; border: 1px solid {edge}; border-radius: 11px; min-width: 20px; min-height: 20px; margin: -8px; box-shadow: none; }}
.sv .dlg switch:focus, .sv .dlg scale:focus, .sv .flat:focus {{ outline: 2px solid {focus}; outline-offset: 2px; -gtk-outline-radius: 12px; }}
.sv .flat, .sv .flat:backdrop {{ background: transparent; border: none; box-shadow: none; text-shadow: none; border-radius: 9px; padding: 7px 11px; min-height: 20px; min-width: 20px; }}
.sv .flat label {{ color: {ink}; font-weight: 500; }}
.sv .flat:hover {{ background: {hov}; }}
.sv .flat:disabled label {{ color: {mut}; }}
.sv .tool {{ padding: 0; min-width: 36px; min-height: 36px; border-radius: 10px; }}
.sv .tool.open {{ background: {on}; }}
.sv .wait trough, .sv .wait progress {{ min-height: 4px; border: none; border-radius: 2px; box-shadow: none; }}
.sv .wait trough {{ background: {track}; }}
"""


def css(pal):
    """Farben des Bauteils fuer Schalter, Regler und Fortschritt."""
    colors = [(str(i), c) for i, c in enumerate(pal["hw"])] + [(SLEEP, pal["sleep"])]
    return "\n".join(f".sv .of-{k} switch:checked, .sv .of-{k} switch:checked:backdrop, .sv .of-{k} scale highlight, .sv .of-{k} progress, "
                     f".sv .of-{k} .mark {{ background: {c}; }}" for k, c in colors) + "\n.sv .mark { border-radius: 3px; }"


def smooth():
    return Gtk.Settings.get_default().get_property("gtk-enable-animations")


def ease(x):
    return 1 - (1 - min(1, max(0, x))) ** 3


def wrench(cr, x, y, size, degrees):
    """Umriss des Schraubenschluessels um den Mittelpunkt (x, y), in der gesetzten Farbe."""
    cr.save()
    cr.translate(x, y)
    cr.rotate(math.radians(degrees))
    cr.scale(size / 24, size / 24)
    cr.translate(-12, -12)
    for i, p in enumerate(WRENCH):
        (cr.curve_to if len(p) == 6 else cr.line_to if i else cr.move_to)(*p)
    cr.close_path()
    cr.restore()
    cr.set_line_width(1.9 * size / 24)
    cr.set_line_join(1)
    cr.stroke()


class Turn:
    """Winkel des Symbols: dreht sich weich zu seinem Ziel. Der Wert folgt der Uhr des Bildschirms."""
    REST, HOVER, OPEN = 0.0, -15.0, -45.0

    def __init__(self):
        self.angle = self.start = self.goal = self.REST
        self.since = 0.0

    def to(self, goal, now):
        """Liefert True, solange sich noch etwas bewegt."""
        if goal != self.goal:
            self.start, self.goal, self.since = self.angle, goal, now
        e = ease((now - self.since) / 0.24) if smooth() else 1
        self.angle = self.start + (self.goal - self.start) * e
        return e < 1


class Tool(Gtk.Button):
    """Schraubenschluessel als Knopf, fuer die Karte mit den Schlafphasen."""

    def __init__(self, win, name, action):
        super().__init__(valign=Gtk.Align.START, tooltip_text=name)
        self.win, self.open, self.turn = win, False, Turn()
        for c in ("flat", "tool"):
            self.get_style_context().add_class(c)
        self.get_accessible().set_name(name)
        area = Gtk.DrawingArea()
        area.set_size_request(36, 36)
        area.show()
        area.connect("draw", self.on_draw)
        self.add(area)
        self.area = area
        self.connect("clicked", lambda *_: action())
        self.connect("state-flags-changed", lambda *_: self.area.queue_draw())

    def set_open(self, on):
        self.open = on
        (self.get_style_context().add_class if on else self.get_style_context().remove_class)("open")
        self.area.queue_draw()

    def on_draw(self, area, cr):
        hover = bool(self.get_state_flags() & Gtk.StateFlags.PRELIGHT)
        moving = self.turn.to(Turn.OPEN if self.open else Turn.HOVER if hover else Turn.REST, time.monotonic())
        color = self.win.pal["onink" if self.open else "ink" if hover else "mut"]
        cr.set_source_rgb(*(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)))
        wrench(cr, area.get_allocated_width() / 2, area.get_allocated_height() / 2, 20, self.turn.angle)
        if moving:
            GLib.timeout_add(16, lambda: area.queue_draw())


class Worker:
    """Schaltet im Hintergrund, damit das Fenster fluessig bleibt. Je Einstellung zaehlt nur der neueste Wunsch."""

    def __init__(self):
        self.jobs, self.running, self.lock = {}, False, threading.Lock()

    def put(self, key, job, done):
        with self.lock:
            self.jobs.pop(key, None)
            self.jobs[key] = (job, done)
            if self.running:
                return
            self.running = True
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while True:
            with self.lock:
                if not self.jobs:
                    self.running = False
                    return
                job, done = self.jobs.pop(next(iter(self.jobs)))
            try:
                ok = bool(job())
            except (OSError, GLib.Error, KeyError, TypeError, ValueError):
                ok = False
            GLib.idle_add(done, ok)

    @property
    def busy(self):
        return self.running


def length(seconds):
    if seconds <= 0:
        return T("Nie")
    if seconds < 60:
        return f"{seconds} s"
    return f"{seconds // 60} min" if seconds < 3600 or seconds % 3600 else f"{seconds // 3600} h"


def offer(choices, now):
    """Ergaenzt den aktuellen Wert, falls er nicht zur Auswahl gehoert."""
    have = [c[0] for c in choices]
    return choices if now in have or now is None else choices + [(now, str(now), "")]


class Controls:
    """Alle Einstellungen, die es auf diesem Laptop gibt. Prueft das System im Hintergrund, damit das Fenster sofort erscheint."""

    def __init__(self, ready):
        self.all = {k: m() for k, m in settings.MAKERS.items() if k in ("abdunkeln", "aus", "deckel", "leerlauf", "schlafart")}
        self.here, self.sleeps, self.ready = set(), {}, ready
        threading.Thread(target=self.probe, daemon=True).start()

    def probe(self):
        rest = {}
        for k, m in settings.MAKERS.items():
            if k not in self.all:
                rest[k] = m()
        here = {k for k, s in rest.items() if s.get(BAT) is not None}
        sleeps = {a: settings.can(a) for a in ("Suspend", "Hibernate", "SuspendThenHibernate")}
        GLib.idle_add(self.done, rest, here, sleeps)

    def done(self, rest, here, sleeps):
        self.all.update(rest)
        self.sleeps = sleeps
        self.here = here | {k for k in ("abdunkeln", "aus", "deckel", "leerlauf") if self.all[k].get(BAT) is not None}
        if self.all["schlafart"].get() is not None and sleeps["Suspend"] and (sleeps["SuspendThenHibernate"] or self.all["schlafart"].get() != "suspend"):
            self.here.add("schlafart")
        self.ready()

    def page(self, key):
        return [k for k in PAGES.get(key, ()) if k in self.here]


class Panel(Gtk.EventBox):
    """Die Karte mit den Einstellungen. Das Fenster legt sie ueber die Seite und fragt sie nach ihrem Platz."""

    AIR = 22        # Platz fuer den Schatten

    def __init__(self, win, key, controls, worker):
        super().__init__(visible_window=False)
        self.win, self.key, self.controls, self.worker = win, key, controls, worker
        self.names = controls.page(key)
        if "wlan" in self.names:        # inzwischen kann ein anderes WLAN verbunden sein
            controls.all["wlan"] = settings.WifiSaving()
            if controls.all["wlan"].get() is None:
                self.names = []
        self.sets = {k: controls.all[k] for k in self.names}
        self.src = self.now = settings.source()
        self.before = {k: s.state() for k, s in self.sets.items()}
        self.read()
        self.first = dict(self.values)
        self.status, self.opened = win.status, time.time()
        self.levels = [(0.0, self.values.get(("helligkeit", self.now)))]
        self.changed_at = self.failed = None
        self.came, self.timer, self.loading = 0.0, 0, False

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=15)
        for c in ("dlg", f"of-{key}"):
            card.get_style_context().add_class(c)
        card.set_property("margin", self.AIR)
        self.add(card)
        head = Gtk.Box(spacing=10)
        mark = Gtk.Box(valign=Gtk.Align.CENTER)
        mark.set_size_request(10, 10)
        mark.get_style_context().add_class("mark")
        head.pack_start(mark, False, False, 0)
        self.title = T("Akku und Schlaf") if key == SLEEP else T(HW[key][0])
        name = win.label("h2")
        name.set_text(self.title)
        head.pack_start(name, True, True, 0)
        self.watt = win.label("name")
        head.pack_start(self.watt, False, False, 0)
        close = self.flat("✕", self.win.close_panel)
        close.get_accessible().set_name(T("Schließen"))
        close.set_tooltip_text(T("Schließen"))
        head.pack_start(close, False, False, 0)
        card.pack_start(head, False, False, 0)
        if any(s.split for s in self.sets.values()):
            self.tabs = {}
            tabs = win.segment([(BAT, T("Auf Akku")), (AC, T("Am Netz"))], self.src, self.set_source, self.tabs)
            self.fill(tabs)
            tabs.get_style_context().add_class("tabs")
            card.pack_start(tabs, False, False, 0)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=160)
        card.pack_start(self.stack, False, False, 0)
        self.fill_stack()
        card.pack_start(Gtk.Separator(), False, False, 0)
        words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, valign=Gtk.Align.CENTER)
        self.line, self.sub = win.label("name", short=True), win.label("mut", short=True)
        self.bar = Gtk.ProgressBar(no_show_all=True, margin_top=4)
        self.bar.get_style_context().add_class("wait")
        for w in (self.line, self.sub, self.bar):
            words.pack_start(w, False, False, 0)
        words.set_size_request(-1, 42)
        card.pack_start(words, False, False, 0)
        foot = Gtk.Box(spacing=2, halign=Gtk.Align.END)
        self.std, self.undo = self.flat(T("Standard"), self.on_standard), self.flat(T("Rückgängig"), self.on_undo)
        self.std.set_tooltip_text(T("So, wie das System es vorgibt"))
        foot.pack_start(self.std, False, False, 0)
        foot.pack_start(self.undo, False, False, 0)
        card.pack_start(foot, False, False, 0)
        self.connect("key-press-event", self.on_key)
        self.connect("destroy", lambda *_: self.timer and GLib.source_remove(self.timer))
        self.show_effect()

    # ---------- Aufbau ----------
    def flat(self, text, action):
        b = Gtk.Button(label=text, valign=Gtk.Align.CENTER)
        b.get_style_context().add_class("flat")
        b.connect("clicked", lambda *_: action())
        return b

    @staticmethod
    def fill(seg):
        for b in seg.get_children():
            seg.set_child_packing(b, True, True, 0, Gtk.PackType.START)
            b.get_child().set_ellipsize(Pango.EllipsizeMode.NONE)

    def read(self):
        self.values = {(k, src): s.get(src) for k, s in self.sets.items() for src in ((BAT, AC) if s.split else (None,))}

    def value(self, name):
        return self.values.get((name, self.src if self.sets[name].split else None))

    def fill_stack(self):
        """Baut die Bedienelemente fuer die gewaehlte Stromquelle und blendet sie ueber die alten."""
        old = self.stack.get_children()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=17)
        mixed = False
        for name in self.names:
            if not self.sets[name].split and any(s.split for s in self.sets.values()) and not mixed:
                mixed = True
                both = self.win.label("mut")
                both.set_text(T("Auf Akku und am Netz gleich:"))
                box.pack_start(both, False, False, 0)
            box.pack_start(getattr(self, "row_" + name)(name), False, False, 0)
        self.stack.add(box)
        box.show_all()
        self.stack.set_visible_child(box)
        GLib.timeout_add(200, lambda: [w.destroy() for w in old] and False)

    def head(self, text, side=None):
        row = Gtk.Box(spacing=8)
        lab = self.win.label("name")
        lab.set_text(text)
        row.pack_start(lab, True, True, 0)
        if side:
            row.pack_end(side, False, False, 0)
        row.set_size_request(-1, 26)
        return row

    def notes(self, texts, now):
        """Hinweise zu den Auswahlmoeglichkeiten. Alle brauchen gleich viel Platz, deshalb springt beim Wechseln nichts."""
        s = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=160)
        for k, text in texts.items():
            lab = Gtk.Label(label=text, xalign=0, yalign=0, wrap=True, max_width_chars=10, hexpand=True)
            lab.get_style_context().add_class("mut")
            lab.show()
            s.add_named(lab, str(k))
        if str(now) in map(str, texts):
            s.set_visible_child_name(str(now))
        return s

    def choice(self, name, text, choices):
        """Auswahl aus wenigen Moeglichkeiten: [(Wert, Name, Hinweis)]"""
        now = self.value(name)
        choices = offer(choices, now)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        box.pack_start(self.head(text), False, False, 0)
        hints = self.notes({c[0]: c[2] for c in choices}, now) if any(c[2] for c in choices) else None

        def pick(v):
            if hints:
                hints.set_visible_child_name(str(v))
            self.put(name, v)
        seg = self.win.segment([c[:2] for c in choices], now, pick)
        self.fill(seg)
        seg.get_accessible().set_name(text)
        box.pack_start(seg, False, False, 0)
        if hints:
            box.pack_start(hints, False, False, 0)
        return box

    def switch(self, name, text, hint=None):
        b = Gtk.Switch(active=bool(self.value(name)), valign=Gtk.Align.CENTER)
        b.get_accessible().set_name(text)
        b.connect("notify::active", lambda *_: self.put(name, b.get_active()))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.pack_start(self.head(text, b), False, False, 0)
        if hint:
            box.pack_start(self.notes({0: hint}, 0), False, False, 0)
        return box

    def times(self, name, text, steps):
        now = self.value(name)
        steps = sorted(set(steps) | {now}, key=lambda s: s if s > 0 else 1e9)
        return self.choice(name, text, [(s, length(s), "") for s in steps])

    # ---------- Die einzelnen Einstellungen ----------
    def row_profil(self, name):
        have = self.sets[name].choices
        return self.choice(name, T("Energieprofil"), [c for c in (
            ("power-saver", T("Sparsam"), T("Der Laptop bleibt kühler, große Aufgaben dauern länger.")),
            ("balanced", T("Ausgewogen"), T("Volle Leistung nur dann, wenn sie gebraucht wird.")),
            ("performance", T("Leistung"), T("Am schnellsten, aber mit mehr Verbrauch, Wärme und Lüfter."))) if c[0] in have])

    def row_wlan(self, name):
        return self.switch(name, T("WLAN-Energiesparen"), T("Kann Verbindungen im Heimnetz träger machen, zum Beispiel zu einem NAS. Gilt für das verbundene WLAN. Beim Umschalten ist es ein paar Sekunden weg."))

    def row_tastatur(self, name):
        top = self.sets[name].light.top
        if top == 1:
            return self.switch(name, T("Tastaturlicht"))
        steps = [(0, T("Aus"), ""), (1, T("Schwach"), ""), (2, T("Hell"), "")] if top == 2 else \
            [(round(top * i / 4), T("Aus") if not i else f"{i * 25} %", "") for i in range(5)] if top > 4 else [(i, str(i) if i else T("Aus"), "") for i in range(top + 1)]
        now = self.value(name)
        if now not in [s[0] for s in steps]:
            steps = [min(steps, key=lambda s: abs(s[0] - now)) if s is None else s for s in steps] + [(now, f"{round(now / top * 100)} %", "")]
        return self.choice(name, T("Tastaturlicht"), sorted(steps))

    def row_bluetooth(self, name):
        return self.switch(name, T("Bluetooth"))

    def row_helligkeit(self, name):
        shown = self.win.label("name")
        bar = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 5, 100, 1)
        bar.set_draw_value(False)
        bar.set_value(round(self.value(name) * 100))
        bar.get_accessible().set_name(T("Helligkeit"))

        def moved(*_):
            shown.set_text(f"{bar.get_value():.0f} %")
            self.put(name, round(bar.get_value()) / 100)
        shown.set_text(f"{self.value(name) * 100:.0f} %")
        bar.connect("value-changed", moved)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        box.pack_start(self.head(T("Helligkeit"), shown), False, False, 0)
        box.pack_start(bar, False, False, 0)
        return box

    def row_abdunkeln(self, name):
        return self.switch(name, T("Bei Untätigkeit abdunkeln"))

    def row_aus(self, name):
        return self.times(name, T("Bildschirm aus nach"), (60, 120, 300, 600, 0))

    def row_deckel(self, name):
        can, now = self.controls.sleeps, self.value(name)
        every = (("nothing", T("Nichts"), T("Läuft zugeklappt weiter, kann in der Tasche heiß werden.")),
                 ("blank", T("Sperren"), T("Läuft zugeklappt weiter, kann in der Tasche heiß werden.")),
                 ("suspend", T("Standby"), T("Sofort wieder da, verbraucht aber die ganze Zeit etwas.")),
                 ("hibernate", T("Ruhezustand"), T("Braucht fast nichts, das Aufwachen dauert länger.")),
                 ("shutdown", T("Ausschalten"), T("Nicht gespeicherte Arbeit geht verloren.")),
                 ("interactive", T("Fragen"), ""))
        have = {"nothing", now} | ({"suspend"} if can.get("Suspend") else set()) | ({"hibernate"} if can.get("Hibernate") else set())
        return self.choice(name, T("Beim Zuklappen"), [c for c in every if c[0] in have])

    def row_leerlauf(self, name):
        return self.times(name, T("Ohne Eingabe schlafen nach"), (600, 1800, 3600, 0))

    def row_schlafart(self, name):
        now = self.value(name)
        every = (("suspend", T("Nur Standby"), T("Der Laptop bleibt im Standby, bis du ihn aufweckst.")),
                 ("suspend-then-hibernate", T("Später Ruhezustand"), T("Nach einer Weile im Standby folgt der Ruhezustand.")),
                 ("hybrid-sleep", T("Hybrid"), T("Standby, der Stand liegt zusätzlich auf der SSD.")))
        have = {"suspend", now} | ({"suspend-then-hibernate"} if self.controls.sleeps.get("SuspendThenHibernate") else set())
        return self.choice(name, T("Im Standby"), [c for c in every if c[0] in have])

    def row_grenze(self, name):
        return self.switch(name, T("Nur bis {p} % laden", p=self.sets[name].end), T("Schont den Akku, wenn der Laptop oft am Netz hängt."))

    # ---------- Bedienung ----------
    def set_source(self, src):
        if src != self.src:
            self.src = src
            self.fill_stack()
            self.show_effect()

    def put(self, name, value):
        if self.loading or value == self.value(name):
            return
        s = self.sets[name]
        src = self.src if s.split else None
        self.values[(name, src)] = value
        self.failed = False
        live = src in (None, self.now)
        if live:
            if name == "helligkeit":
                self.levels.append((time.time(), value))
            if name == "profil":
                self.changed_at = time.time()
                self.watch()
        if isinstance(s, settings.Desktop) or isinstance(s, settings.OldSleepKind):
            self.answer(s.set(value, src))
        else:
            self.worker.put((name, src), lambda: s.set(value, src), self.answer)
        self.show_effect()
        if live:
            self.win.now()

    def answer(self, ok):
        if not ok and self.get_parent():
            self.reload()
            self.failed = True
            self.show_effect()
        return False

    def reload(self):
        self.read()
        self.loading = True
        self.fill_stack()
        self.loading = False

    def follow(self):
        """Das Netzteil wurde gesteckt oder abgezogen, waehrend die Einstellungen offen sind."""
        now = settings.source()
        if now != self.now and not self.worker.busy:
            self.now = now
            self.reload()
            self.levels.append((time.time(), self.values.get(("helligkeit", now))))
            self.show_effect()

    def all_at_once(self, action):
        """Standard und Rueckgaengig: aendert alles auf dieser Seite, danach zeigen die Bedienelemente den neuen Stand."""
        was = self.values.get(("helligkeit", self.now)), self.values.get(("profil", self.now))

        def done(ok):
            if self.get_parent():
                self.reload()
                self.failed = not ok
                level, profile = self.values.get(("helligkeit", self.now)), self.values.get(("profil", self.now))
                if level != was[0]:
                    self.levels.append((time.time(), level))
                if profile != was[1]:
                    self.changed_at = time.time()
                    self.watch()
                self.show_effect()
                self.win.now()
            return False
        desk = {k: s for k, s in self.sets.items() if isinstance(s, (settings.Desktop, settings.OldSleepKind))}
        for k, s in desk.items():
            action(k, s)
        rest = {k: s for k, s in self.sets.items() if k not in desk}
        self.worker.put("alle", lambda: [action(k, s) for k, s in rest.items()] is not None, done)

    def on_standard(self):
        self.all_at_once(lambda _k, s: [s.reset(src) for src in ((BAT, AC) if s.split else (None,))])

    def on_undo(self):
        self.all_at_once(lambda k, s: s.restore(self.before[k]))

    def on_key(self, _w, e):
        if e.keyval == Gdk.KEY_Escape:
            self.win.close_panel()
            return True
        return False

    # ---------- Wirkung ----------
    def display(self, when=None):
        """Leistung des Bildschirms bei der Helligkeit, die zu dieser Zeit eingestellt war."""
        level = next((v for t, v in reversed(self.levels) if when is None or t <= when), None)
        return None if level is None else measure.display_watt(self.win.values, self.win.cfg, level)

    def factor(self, when):
        """So viel heller oder dunkler als damals ist der Bildschirm jetzt."""
        old, new = self.display(when), self.display()
        return new / old if old else 1

    def watch(self):
        if not self.timer:
            self.timer = GLib.timeout_add(500, self.on_time)

    def on_time(self):
        self.show_effect()
        if self.changed_at and time.time() - self.changed_at < 75:
            return True
        self.timer = 0
        return False

    def measured(self):
        """Mittlere Leistung des Bauteils vor der ersten und nach der letzten Aenderung: (vorher, nachher, Sekunden nachher)"""
        sums = {"a": [0.0, 0.0], "b": [0.0, 0.0]}
        for s, limit in ((self.status, None), (self.win.status, self.changed_at)):
            for age, _j, secs, rows in ((s or {}).get("live") or {}).get("bars", []):
                end = s["time"] - age
                part = "a" if limit is None and self.opened - end < 70 else "b" if limit and end - secs > limit else None
                if part:
                    sums[part][0] += sum(j for _a, hw, j in rows if hw == self.key)
                    sums[part][1] += secs
        (ja, ta), (jb, tb) = sums["a"], sums["b"]
        return ja / ta if ta >= 20 else None, jb / tb if tb else None, tb

    def gain(self, watts):
        """Laufzeit, die eine Aenderung um so viel Watt bringt oder kostet."""
        s = self.status
        left = model.runtime(s)[0]
        if not left or not s["on_battery"] or not s["fresh"] or s["avg_watt"] + watts < 0.5:
            return ""
        minutes = round((left * s["avg_watt"] / (s["avg_watt"] + watts) - left) / 60)
        if not minutes:
            return T("Kaum Einfluss auf die Laufzeit.")
        return (T("Der Akku hält etwa {t} länger.", t=span(minutes * 60)) if minutes > 0 else T("Der Akku hält etwa {t} kürzer.", t=span(-minutes * 60)))

    def steady(self, name, points):
        """Eingemessene Leistung bei diesem Wert, None ohne Messwert."""
        v = self.win.values
        if name == "bluetooth":
            return v.get("bluetooth", None) and v["bluetooth"] * bool(points)
        if name == "tastatur" and "tastatur" in v:
            return measure.watt_at(v["tastatur"], points / self.sets[name].light.top) if points else 0.0
        return None

    def effect(self):
        """(Zeile, Zusatz, Fortschritt oder None)"""
        W = lambda v: de(v, 1 if v >= 0.995 else 2) + " W"
        new = [k for k, v in self.values.items() if v != self.first[k]]
        if self.failed:
            return T("Das hat nicht geklappt."), T("Das System hat die Änderung abgelehnt."), None
        if self.key == SLEEP:
            return self.night()
        away = [k for k in new if k[1] not in (None, self.now)]
        if away and self.src != self.now:
            return (T("Gilt, sobald das Netzteil steckt.") if self.now == BAT else T("Gilt, sobald der Laptop auf Akku läuft.")), "", None
        new = [k for k in new if k not in away]
        if ("helligkeit", self.now) in new:
            a, b = self.display(0), self.display()
            return f"{W(a)} → {W(b)}", self.gain(b - a), None
        if ("profil", self.now) in new:
            if self.now == AC:
                return T("Die Änderung wirkt sofort."), T("Messen lässt sich die Wirkung nur auf Akku."), None
            a, b, secs = self.measured()
            if a is None or not (self.win.status or {}).get("fresh"):
                return T("Die Änderung wirkt sofort."), "", None
            if secs < 45:
                return T("Wirkung wird gemessen …"), "", min(1, (time.time() - self.changed_at) / 62)
            return f"{W(a)} → {W(b)}", T("Je eine Minute gemessen. Es zählt mit, was gerade läuft."), None
        if ("wlan", None) in new:
            return T("Das WLAN verbindet sich kurz neu."), "", None
        pairs = [(self.steady(k[0], self.first[k]), self.steady(k[0], self.values[k])) for k in new]
        pairs = [p for p in pairs if None not in p]
        if pairs:
            a = sum(b - a for a, b in pairs)
            return (T("Spart {w}", w=W(-a)) if a < 0 else T("Braucht {w} mehr", w=W(a))) + ".", self.gain(a), None
        return T("Änderungen wirken sofort."), "", None

    def night(self):
        lid = self.values.get(("deckel", BAT))
        cost = lambda v: model.night(self.win.nights, v.get(("deckel", BAT)), v.get(("schlafart", None)))
        if lid in ("nothing", "blank"):
            return T("Zugeklappt verbraucht der Laptop weiter Strom."), "", None
        now, old = cost(self.values), cost(self.first)
        if now is None:
            return T("Änderungen wirken sofort."), "", None
        p = lambda v: "< 1 %" if v < 1 else "≈ " + de(v, 0) + " %"
        line = T("8 Stunden Schlaf kosten {p} Akku.", p=p(now))
        return line, T("Vorher {p}, berechnet aus deinen letzten Schlafphasen.", p=p(old)) if old is not None and p(old) != p(now) else \
            T("Berechnet aus deinen letzten Schlafphasen."), None

    def show_effect(self):
        line, sub, part = self.effect()
        self.line.set_text(line)
        self.sub.set_text(sub)
        self.sub.set_visible(bool(sub))
        self.sub.set_no_show_all(not sub)
        self.bar.set_visible(part is not None)
        self.bar.set_fraction(part or 0)
        self.undo.set_sensitive(self.values != self.first)
        view = self.win.peek if self.key != SLEEP else None
        self.watt.set_text(T("jetzt {w}", w=de(view["hw"][self.key] * 3600 / view["seconds"], 1) + " W") if view else "")
