#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Kleine Lastprogramme fuer die Messreihe: loads.py cpu|ssd|wlan|webcam SEKUNDEN [Ziel]. Enden immer von selbst."""
import mmap
import os
import socket
import sys
import time


def cpu(end):
    """Lastet mehrere Kerne zu 60 % aus: genug fuer ein klares Signal, ohne den Luefter voll hochzudrehen."""
    parent = os.getpid()
    for _ in range(max(1, min(4, (os.cpu_count() or 2) // 2)) - 1):
        if os.fork() == 0:
            break
    child = os.getpid() != parent
    while time.monotonic() < end and not (child and os.getppid() != parent):   # endet auch, wenn der erste beendet wird
        t = time.monotonic() + 0.06
        while time.monotonic() < t:
            pass
        time.sleep(0.04)


def ssd(end):
    """Liest vorhandene Programmdateien am Zwischenspeicher vorbei. Geschrieben wird nichts."""
    files, size = [], 0
    for d, _s, names in os.walk("/usr"):
        for n in names:
            p = os.path.join(d, n)
            try:
                s = os.lstat(p)
            except OSError:
                continue
            if s.st_size > 4 << 20 and (s.st_mode & 0o170000) == 0o100000:
                files.append(p)
                size += s.st_size
        if size > 4 << 30:
            break
    buf = mmap.mmap(-1, 1 << 20)
    while files and time.monotonic() < end:
        good = 0
        for p in files:
            if time.monotonic() >= end:
                return
            try:
                fd = os.open(p, os.O_RDONLY | os.O_DIRECT)
            except OSError:
                continue
            pos = 0
            try:
                while time.monotonic() < end:
                    n = os.preadv(fd, [buf], pos)
                    good += n
                    if n < 1 << 20:
                        break
                    pos += n
            except OSError:
                pass
            finally:
                os.close(fd)
        if not good:
            return


def wlan(end, target):
    """Schickt leere Pakete nur bis zum eigenen Router (Port 9, wird dort verworfen), etwa 4 MB/s."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.IPPROTO_IP, socket.IP_TTL, 1)
    data = bytes(1400)
    while time.monotonic() < end:
        t = time.monotonic() + 0.02
        for _ in range(57):
            try:
                s.sendto(data, (target, 9))
            except OSError:
                time.sleep(0.005)
        time.sleep(max(0, t - time.monotonic()))


def webcam(end):
    """Startet den Bildstrom der Kamera, ohne die Bilder abzuholen oder zu speichern."""
    import fcntl
    import glob
    import struct
    for dev in sorted(glob.glob("/dev/video*")):
        try:
            fd = os.open(dev, os.O_RDWR)
        except OSError:
            continue
        try:
            fcntl.ioctl(fd, 0xC0145608, struct.pack("5I", 4, 1, 1, 0, 0))                 # VIDIOC_REQBUFS
            for i in range(4):
                fcntl.ioctl(fd, 0xC058560F, bytearray(struct.pack("II", i, 1) + bytes(52) + struct.pack("I", 1) + bytes(24)))  # VIDIOC_QBUF
            fcntl.ioctl(fd, 0x40045612, struct.pack("i", 1))                               # VIDIOC_STREAMON
            time.sleep(max(0, end - time.monotonic()))
            return
        except OSError:
            continue
        finally:
            os.close(fd)
    sys.exit(1)


if __name__ == "__main__":
    stop = time.monotonic() + min(120.0, float(sys.argv[2]))
    {"cpu": cpu, "ssd": ssd, "webcam": webcam, "wlan": lambda e: wlan(e, sys.argv[3])}[sys.argv[1]](stop)
