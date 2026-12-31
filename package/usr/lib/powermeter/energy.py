#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Passes on the processor's energy counters, summed up every two seconds. This is the only system-wide part.

The kernel lets only root read these counters, because very fast readings can reveal secrets of other programs
(CVE-2020-8694). This program does not run as root either: systemd opens the counter files, see OpenFile= in
powermeter-energy.service, and hands them over to an otherwise unprivileged throwaway user.
"""
import json
import os
import time

ZONES = os.environ.get("POWERMETER_ZONES", "/sys/class/powercap/intel-rapl:")
OUTPUT = "/run/powermeter/energy.json"
INTERVAL = 2        # seconds, slow enough to be harmless
MAX_WATT = 250      # more is not plausible: the counter was reset, for example during standby


def text(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def add(total, last, value, limit, seconds):
    """Adds the energy since the last reading in joules. The counter starts again at 0 after reaching its limit."""
    joule = ((value - last) % limit if limit else max(0, value - last)) / 1e6
    return total + joule if joule <= MAX_WATT * seconds else total


def main():
    counters = []       # (file descriptor, name, limit)
    for i, zone in enumerate(filter(None, os.environ.get("LISTEN_FDNAMES", "").split(":"))):
        folder = ZONES + zone.replace("-", ":")
        counters.append((3 + i, text(folder + "/name"), int(text(folder + "/max_energy_range_uj") or 0)))
    if not counters:
        print("No energy counters found. Processor, graphics and memory cannot be measured.")
        return
    read = lambda: [int(os.pread(fd, 32, 0)) for fd, _name, _limit in counters]
    joule, last, then = [0.0] * len(counters), read(), time.monotonic()
    while True:
        now, values = time.monotonic(), read()
        joule = [add(j, a, b, c[2], now - then + 1) for j, a, b, c in zip(joule, last, values, counters)]
        last, then = values, now
        with open(OUTPUT + ".new", "w") as f:
            json.dump({"time": round(now, 3), "joule": {c[1]: round(j, 3) for c, j in zip(counters, joule)}}, f)
        os.replace(OUTPUT + ".new", OUTPUT)
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
