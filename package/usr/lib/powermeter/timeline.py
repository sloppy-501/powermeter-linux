# SPDX-License-Identifier: GPL-3.0-or-later
"""Schlafphasen und frueherer Akkustand, damit die Zeitleiste zeigt, was der Akku im Standby verliert.

Quellen: das Systemprotokoll (systemd meldet jeden Standby und Ruhezustand) und der Verlauf von UPower.
"""
import glob
import json
import re
import subprocess

START, STOP = "6bbd95ee977941e497c48be27c254128", "8811e6df2a8e40f58a94cea26f8ebf14"     # Kennungen von systemd-sleep


def run(*args):
    try:
        return subprocess.run(["journalctl", "--quiet", "--no-pager", "-o", "json", *args], capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError):
        return ""


def sleeps(since, run=run):
    """[(Beginn, Ende, Art)] aller Standby- und Ruhezustand-Phasen seit dem Zeitpunkt."""
    out, begun = [], None
    text = run(f"--since=@{int(since)}", "--output-fields=MESSAGE,MESSAGE_ID,_SOURCE_REALTIME_TIMESTAMP", "MESSAGE_ID=" + START, "MESSAGE_ID=" + STOP)
    for line in text.splitlines():
        try:
            d = json.loads(line)
            # Zeitpunkt des Absenders, denn das Protokoll selbst schreibt manche Meldung erst nach dem Aufwachen
            when = int(d.get("_SOURCE_REALTIME_TIMESTAMP") or d["__REALTIME_TIMESTAMP"]) / 1e6
            if d["MESSAGE_ID"] == START:
                m = re.search(r"'([\w-]+)'", str(d["MESSAGE"]))
                begun = (when, "hibernate" if m and m.group(1).startswith("hibernate") else "suspend")
            elif begun:
                if when - begun[0] >= 10:
                    out.append((int(begun[0]), int(when), begun[1]))
                begun = None
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    return out


def offs(run=run):
    """[(Beginn, Ende, "off")]: Zeiten zwischen dem letzten Eintrag eines Systemstarts und dem ersten des naechsten."""
    try:
        boots = sorted((int(b["first_entry"]) / 1e6, int(b["last_entry"]) / 1e6) for b in json.loads(run("--list-boots") or "[]"))
    except (ValueError, KeyError, TypeError, AttributeError):
        return []
    return [(int(a[1]), int(b[0]), "off") for a, b in zip(boots, boots[1:]) if b[0] - a[1] >= 120]


def upower(root, battery):
    """[(Zeitpunkt, Prozent, am Netz)] der letzten 7 Tage aus dem Verlauf von UPower."""
    try:
        with open(battery + "/model_name") as f:
            model = re.sub(r"""[\\\t"?' /,.]""", "_", f.read().strip())
    except (OSError, TypeError):
        return []
    out = {}
    if not model:
        return []
    # Fuer denselben Akku kann es mehrere Dateien geben, wenn UPower seine Kapazitaet einmal anders gerundet hat
    for path in sorted(glob.glob(glob.escape(root + "/var/lib/upower/history-charge-" + model) + "*.dat")):
        try:
            with open(path) as f:
                lines = f.readlines()
        except (OSError, ValueError):
            continue
        for line in lines:
            p = line.split()
            try:        # auf Deutsch schreibt UPower ein Komma
                when, percent = int(p[0]), float(p[1].replace(",", "."))
                if p[2] != "unknown" and 0 < percent <= 100:
                    out[when] = (when, percent, p[2] not in ("discharging", "empty"))
            except (ValueError, IndexError):
                continue
    return [out[t] for t in sorted(out)]
