# SPDX-License-Identifier: GPL-3.0-or-later
"""Ordnet Prozesse einer App zu (anhand der .desktop-Dateien und des Prozessbaums)."""
import glob
import os
import re
import shlex
import stat

SYSTEM = "Systemdienste"
NO_APP = "Ohne App"
DESKTOP = "Cinnamon"

GENERIC_DIRS = {"/usr/bin", "/bin", "/usr/local/bin", "/usr/sbin", "/sbin", "/usr/games",
                "/usr/libexec", "/usr/lib", "/opt", "/"}
INTERPRETERS = re.compile(r"^(python[\d.]*|perl|bash|sh|dash|zsh|node|nodejs|gjs|cjs|ruby|java|env|mono)$")
DESKTOP_PROCS = re.compile(r"^(cinnamon.*|csd-.*|muffin.*|Xwayland|Xorg|nemo-desktop|xapp-.*|xdg-desktop-por.*)$")


def read(path):
    try:
        with open(path, "rb") as f:
            return f.read().decode("utf-8", "replace")
    except OSError:
        return ""


def read_small(path):
    """Wie read(), aber nur fuer kleine, normale Dateien: diese Ordner darf auch der Benutzer beschreiben."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY)
    except OSError:
        return ""
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > 262144:
            return ""
        return f.read(262144).decode("utf-8", "replace")


def base(path):
    return re.sub(r"(-bin|\.bin|\.py|\.sh)$", "", os.path.basename(path))


def key(path):
    return base(path).lower()


class AppIndex:
    def __init__(self, dirs=None, lang=None):
        self.dirs = dirs or (["/usr/share/applications", "/usr/local/share/applications",
                              "/var/lib/flatpak/exports/share/applications", "/etc/xdg/autostart"]
                             + [os.path.expanduser("~/.local/share/" + d) for d in ("applications", "flatpak/exports/share/applications")])
        self.lang = (lang or os.environ.get("LANG") or self.system_language()).split(".")[0]
        self.stamp = None
        self.refresh()

    @staticmethod
    def system_language():
        m = re.search(r'^LANG="?([\w.]+)', read("/etc/default/locale"), re.M)
        return m.group(1) if m else "en_US"

    def refresh(self):
        """Liest die .desktop-Dateien neu ein, wenn sich ein Verzeichnis geaendert hat."""
        stamp = []
        for d in self.dirs:
            try:
                stamp.append(os.stat(d).st_mtime)
            except OSError:
                stamp.append(0)
        if stamp == self.stamp:
            return False
        self.stamp = stamp
        self.by_exec, self.by_dir, self.by_id = {}, {}, {}
        found = []
        for d in self.dirs:
            for f in sorted(glob.glob(d + "/*.desktop")):
                entry = self.parse(f)
                if entry:
                    found.append(entry)
        # Sichtbare Eintraege zuerst, dann der kuerzeste Name ("LibreOffice" vor "LibreOffice Calc")
        found.sort(key=lambda e: (e[2], len(e[0])))
        for name, exe, _hidden, ident in found:
            self.by_id.setdefault(ident, name)
            if not exe or name == DESKTOP:
                continue
            self.by_exec.setdefault(key(exe), name)
            full = exe if exe.startswith("/") else "/usr/bin/" + exe
            real = os.path.realpath(full)
            self.by_exec.setdefault(key(real), name)
            folder = os.path.dirname(real)
            if folder not in GENERIC_DIRS:
                self.by_dir.setdefault(folder, name)
        return True

    def parse(self, path):
        names, exe, hidden, section = {}, "", False, False
        for line in read_small(path).splitlines():
            if line.startswith("["):
                section = line.strip() == "[Desktop Entry]"
                continue
            if not section or "=" not in line:
                continue
            field, value = (x.strip() for x in line.split("=", 1))
            if field.startswith("Name"):
                names[field] = value
            elif field == "Exec":
                exe = value
            elif field == "NoDisplay":
                hidden = value.lower() == "true"
            elif field == "Type" and value != "Application":
                return None
        name = names.get(f"Name[{self.lang}]") or names.get(f"Name[{self.lang.split('_')[0]}]") or names.get("Name")
        if not name:
            return None
        return name[:80], self.program(exe), hidden, os.path.basename(path)[:-8]

    @staticmethod
    def program(line):
        """Das eigentliche Programm aus einer Befehlszeile, ohne env, Interpreter und Optionen."""
        try:
            parts = shlex.split(line)
        except ValueError:
            parts = line.split()
        while parts:
            p = parts[0]
            if base(p) in ("flatpak", "pkexec", "sudo", "gapplication"):
                return ""
            if INTERPRETERS.match(os.path.basename(p)) or p.startswith("-") or re.match(r"^\w+=", p):
                parts.pop(0)
                continue
            return p
        return ""

    @staticmethod
    def script(exe, cmdline):
        """Bei Interpretern (python3 xyz.py) das Skript, sonst das Programm selbst."""
        if exe and not INTERPRETERS.match(os.path.basename(exe)):
            return exe
        return next((a for a in cmdline[1:4] if a and not a.startswith("-")), "")

    def match(self, comm, exe, cmdline):
        prog = self.script(exe, cmdline)
        if "SynologyDrive" in exe or comm.startswith("cloud-drive"):
            return "Synology Drive"
        if DESKTOP_PROCS.match(comm) or DESKTOP_PROCS.match(base(prog)):
            return DESKTOP
        if prog:
            if key(prog) in self.by_exec:
                return self.by_exec[key(prog)]
            folder = os.path.dirname(prog)
            if folder in self.by_dir:
                return self.by_dir[folder]
            # Programmordner wie /usr/lib/<name>/ oder /usr/share/<name>/
            m = re.match(r"/(?:usr/lib|usr/share|usr/libexec|opt)/([^/]+)/", prog)
            if m and m.group(1).lower() in self.by_exec:
                return self.by_exec[m.group(1).lower()]
        return None

    def classify(self, pid, procs, root=""):
        """procs: {pid: (comm, ppid)}. Liefert den App-Namen."""
        cur, first = pid, True
        fallback = None
        for _ in range(40):
            if cur not in procs or cur <= 2:
                break
            comm, ppid = procs[cur]
            if first and ppid == 2:
                return SYSTEM  # Kernel-Thread
            p = f"{root}/proc/{cur}"
            try:
                exe = os.readlink(p + "/exe").replace(" (deleted)", "")
            except OSError:
                exe = ""
            cmd = read(p + "/cmdline").split("\0")
            if not exe and cmd[0].startswith("/"):
                exe = cmd[0]        # Prozesse anderer Benutzer zeigen nur ihre Befehlszeile
            if first:
                cgroup = read(p + "/cgroup")
                m = re.search(r"app-flatpak-(.+?)-\d+\.scope", cgroup)
                if m:
                    ident = m.group(1).replace("\\x2d", "-")
                    return self.by_id.get(ident, ident)
                name = self.match(comm, exe, cmd)
                if name:
                    return name
                uid = re.search(r"^Uid:\s+(\d+)", read(p + "/status"), re.M)
                if cgroup.strip().endswith(".service") or not uid or int(uid.group(1)) < 1000:
                    return SYSTEM
                fallback = base(self.script(exe, cmd))[:80] or comm
            else:
                name = self.match(comm, exe, cmd)
                if name == DESKTOP:
                    return fallback  # vom Desktop gestartet, also eigenes Programm
                if name:
                    return name
            cur, first = ppid, False
        return fallback or SYSTEM
