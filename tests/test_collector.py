import os, sys, time, tempfile, shutil, sqlite3, json, unittest
sys.dont_write_bytecode = True
os.environ["LANGUAGE"] = "de"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../package/usr/lib/powermeter"))
import collector as C, apps, energy, model, timeline

T0 = 1798700000

class Fake:
    def __init__(s):
        s.r = tempfile.mkdtemp(); s.uj = {"package-0": 0, "core": 0, "uncore": 0, "dram": 0}; s.ticks = {}; s.busy = 1000; s.t = 100.0
        s.boot = 100.0; s.late = 0
        b = "sys/class/power_supply/BAT0/"
        for k, v in dict(type="Battery", status="Discharging", voltage_now=11590000, voltage_min_design=11400000, current_now=776532,
                         charge_now=2386000, charge_full=2974000, capacity=80).items(): s.w(b + k, v)
        s.w("sys/class/power_supply/hid/type", "Battery"); s.w("sys/class/power_supply/hid/scope", "Device")
        s.w("sys/class/backlight/intel_backlight/max_brightness", 1000); s.w("sys/class/backlight/intel_backlight/brightness", 300)
        s.w("sys/class/net/wlp2s0/wireless/x", ""); s.w("sys/class/net/wlp2s0/operstate", "up")
        s.w("sys/class/net/wlp2s0/statistics/rx_bytes", 0); s.w("sys/class/net/wlp2s0/statistics/tx_bytes", 0)
        s.w("sys/block/nvme0n1/stat", "0 0 0 0 0 0 0 0 0 0 0"); s.w("sys/block/nvme0n1/removable", 0)
        s.w("sys/bus/pci/devices/0000:01:00.0/vendor", "0x10de"); s.w("sys/bus/pci/devices/0000:01:00.0/class", "0x030200")
        s.w("sys/bus/pci/devices/0000:01:00.0/power/runtime_status", "suspended")
        s.proc(1, "systemd", 0, "/usr/lib/systemd/systemd", 0); s.proc(2, "kthreadd", 0, None, 0); s.proc(50, "kworker/0:1", 2, None, 0)
        s.proc(1500, "cinnamon", 1, "/usr/bin/cinnamon", 1000)
        s.proc(2000, "firefox-bin", 1500, "/usr/lib/firefox/firefox-bin", 1000)
        s.proc(2001, "Isolated Web Co", 2000, "/usr/lib/firefox/firefox-bin", 1000)
        s.proc(2100, "kate", 1, "/usr/bin/kate", 1000); s.proc(2200, "cloud-drive-dae", 1, "/home/j/.SynologyDrive/SynologyDrive.app/bin/cloud-drive-daemon", 1000)
        s.proc(2300, "python3", 1, "/usr/bin/python3.14", 1000, "python3\0/usr/lib/linuxmint/mintUpdate/mintUpdate.py\0")
        s.proc(2350, "python3", 1500, "/usr/bin/python3.14", 1000, "/usr/bin/python3\0-I\0/usr/lib/powermeter/gui.py\0")
        s.proc(2400, "meinprog", 1500, "/home/j/meinprog", 1000)
        os.makedirs(s.r + "/proc/2000/fd"); os.symlink("/dev/dri/renderD128", s.r + "/proc/2000/fd/9"); s.gpu(0)
        d = s.r + "/apps/"
        for f, n, e in (("strom", "Powermeter", "powermeter"), ("firefox", "Firefox-Browser", "firefox %u"), ("org.kde.kate", "Kate", "kate -b %U"), ("mintupdate", "Aktualisierungsverwaltung", "mintupdate"),
                        ("lo-calc", "LibreOffice Calc", "/usr/lib/libreoffice/program/soffice --calc"), ("lo", "LibreOffice", "/usr/lib/libreoffice/program/soffice")):
            s.w(f"apps/{f}.desktop", f"[Desktop Entry]\nType=Application\nName=X\nName[de]={n}\nExec={e}\n[Desktop Action new]\nName=Falsch\nExec=falsch\n")
        os.mkfifo(d + "falle.desktop")
        s.index = apps.AppIndex([d], "de_DE.UTF-8")
        s.sync()
        s.c = C.Collector(s.r, s.r + "/state", s.r + "/run", s.r + "/conf", s.index, "")
    def w(s, p, v):
        p = os.path.join(s.r, p); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "w").write(str(v) + "\n")
    def proc(s, pid, comm, ppid, exe, uid, cmd=None):
        os.makedirs(f"{s.r}/proc/{pid}", exist_ok=True); s.ticks[pid] = [comm, ppid, 100]
        if exe: os.symlink(exe, f"{s.r}/proc/{pid}/exe")
        s.w(f"proc/{pid}/status", f"Name:\t{comm}\nUid:\t{uid}\t{uid}"); s.w(f"proc/{pid}/cmdline", cmd or (exe or "") + "\0")
        s.w(f"proc/{pid}/cgroup", "0::/user.slice/session-2.scope"); s.w(f"proc/{pid}/io", "rchar: 5\nread_bytes: 0\nwrite_bytes: 0\ncancelled_write_bytes: 9")
    def gpu(s, ns): s.w("proc/2000/fdinfo/9", f"pos:\t0\ndrm-client-id:\t7\ndrm-engine-render:\t{int(ns)} ns\ndrm-engine-capacity-video:\t2\ndrm-engine-video:\t0 ns")
    def sync(s):
        for p, (c, pp, t) in s.ticks.items(): s.w(f"proc/{p}/stat", f"{p} ({c}) S {pp} " + " ".join(["0"] * 9) + f" {t} 0 0 0 20 0 1 0 77 0")
        s.w("proc/stat", f"cpu {s.busy} 0 0 5 5 0 0 0 0 0")
        s.w("run/powermeter/energy.json", json.dumps({"time": s.t - s.late, "joule": {n: v / 1e6 for n, v in s.uj.items()}}))
    def run(s, dt=10, pkg=2.0, gpu=0.4, ram=0.5, **use):
        s.t += dt; s.boot += dt
        for n, v in (("package-0", pkg), ("uncore", gpu), ("dram", ram), ("core", 0.5)): s.uj[n] += v * dt * 1e6
        for p, t in use.items(): s.ticks[int(p[1:])][2] += t; s.busy += t
        s.sync(); s.c.step((s.t, s.boot), T0 + s.t)
    def rows(s):
        s.c.flush(T0 + s.t)
        db = sqlite3.connect(s.r + "/state/verbrauch.db"); r = {}
        for a, h, j in db.execute("SELECT app,hw,sum(joule) FROM energy GROUP BY app,hw"): r[(a, h)] = j
        t = db.execute("SELECT sum(joule),sum(seconds) FROM total").fetchone(); db.close(); return r, t

class Tests(unittest.TestCase):
    def setUp(s): s.f = Fake()
    def tearDown(s): shutil.rmtree(s.f.r)

    def test_names(s):
        f = s.f; procs, _ = f.c.procs.scan(); n = lambda p: f.index.classify(p, procs, f.r)
        s.assertEqual([n(p) for p in (50, 1, 1500, 2000, 2001, 2100, 2200, 2300, 2350, 2400)],
            ["Systemdienste", "Systemdienste", "Cinnamon", "Firefox-Browser", "Firefox-Browser", "Kate", "Synology Drive", "Aktualisierungsverwaltung", "Powermeter", "meinprog"])
        s.assertEqual(f.index.by_exec["soffice"], "LibreOffice")

    def test_energy_balance(s):
        f = s.f; f.c.step((f.t, f.boot), T0 + f.t); f.run(pkg=1.0)      # Leerlauf 0,6 W CPU
        f.gpu(5e9); f.w("proc/2000/io", "read_bytes: 1024\nwrite_bytes: 0"); f.w("sys/block/nvme0n1/stat", "0 0 2 0 0 0 0 0 0 1000 0")
        f.run(pkg=3.0, p2001=50, p2000=25, p2100=25)
        r, (tot, sec) = f.rows()
        s.assertAlmostEqual(tot, 180, delta=.1); s.assertEqual(sec, 20)
        s.assertAlmostEqual(sum(r.values()), tot, places=3)
        dyn = 26 - 6 * (1 + .02 * 10 / 3600)
        s.assertAlmostEqual(r[("Firefox-Browser", 0)], dyn * .75, places=2); s.assertAlmostEqual(r[("Kate", 0)], dyn * .25, places=2)
        s.assertAlmostEqual(r[("Firefox-Browser", 1)], 4, places=3); s.assertAlmostEqual(r[("Ohne App", 1)], 4, places=3)
        s.assertAlmostEqual(r[("Firefox-Browser", 3)], 3.5, places=3)
        s.assertAlmostEqual(r[("Ohne App", 4)], 63, places=3)   # 1.5+5.5*0.3 = 3.15 W * 20 s
        s.assertGreater(r[("Ohne App", 5)], 0)

    def test_measured_exceeds_battery(s):
        f = s.f; f.c.step((f.t, f.boot), T0 + f.t); f.run(pkg=40, p2000=10); r, (tot, _) = f.rows()
        s.assertAlmostEqual(sum(r.values()), tot, places=3); s.assertAlmostEqual(tot, 90, delta=.1)

    def test_energy_reader(s):
        s.assertAlmostEqual(energy.add(5, 1e6, 3e6, 262e9, 3), 7); s.assertAlmostEqual(energy.add(5, 262e9 - 1e6, 1e6, 262e9, 3), 7)     # Ueberlauf
        s.assertEqual(energy.add(5, 9e9, 1e6, 262e9, 3), 5); s.assertEqual(energy.add(5, 9e9, 1e6, 0, 3), 5)       # nach dem Ruhezustand zaehlt der Prozessor wieder ab 0

    def test_energy_file(s):
        f = s.f; f.c.step((f.t, f.boot), T0 + f.t); e = f.c.energy
        # Die Datei ist bis zu 2 s alt: Der Verbrauch wird auf die genaue Dauer umgerechnet
        e.last = (100.0, {"package-0": 0.0}); f.w("run/powermeter/energy.json", '{"time": 108, "joule": {"package-0": 16}}')
        s.assertEqual(e.delta(110, 10), {"package-0": 20}); s.assertEqual(e.delta(110, 10), {})
        for bad in ("", "[]", "{}", '{"time": "x"}', '{"time": 109, "joule": 5}', '{"time": 50, "joule": {}}'): f.w("run/powermeter/energy.json", bad); s.assertIsNone(e.read(110))
        e.last = (100.0, {"package-0": 50.0}); f.w("run/powermeter/energy.json", '{"time": 108, "joule": {"package-0": 1}}'); s.assertEqual(e.delta(110, 10), {})    # Dienst neu gestartet

    def test_disk_shares(s):
        c, S = s.f.c, "Systemdienste"; s.assertEqual(c.disk_shares({}, 100), {S: 100}); s.assertEqual(c.disk_shares({}, 0), {S: 1}); s.assertEqual(c.disk_shares({"a": 60}, 100), {"a": 60, S: 40}); s.assertEqual(c.pending, {})
        # Geschriebenes kommt erst spaeter auf der SSD an und gehoert trotzdem zur App
        s.assertEqual(c.disk_shares({"a": 1e6}, 0), {S: 1}); r = c.disk_shares({}, 9e5); s.assertAlmostEqual(r["a"], 9e5); s.assertAlmostEqual(r[S], 0); s.assertEqual(c.pending, {})

    def test_adopt_history(s):
        f = s.f; f.c.db.execute("INSERT INTO total VALUES(300,5,10)"); f.c.db.commit(); new = f.r + "/neu"
        make = lambda: C.Collector(f.r, new, f.r + "/run2", f.r + "/conf", f.index, f.r + "/state/verbrauch.db")
        c = make(); s.assertEqual(c.db.execute("SELECT * FROM total").fetchall(), [(300, 5, 10)]); c.db.execute("INSERT INTO total VALUES(600,1,1)"); c.db.commit(); c.db.close()
        s.assertEqual(make().db.execute("SELECT count(*) FROM total").fetchone(), (2,)); s.assertEqual(os.listdir(new), ["verbrauch.db"])     # nur beim ersten Mal
        s.assertEqual(os.stat(new).st_mode & 0o777, 0o700)
        os.makedirs(f.r + "/n3"); f.w("kaputt.db", "x" * 5000); c = C.Collector(f.r, f.r + "/n3", f.r + "/run3", f.r + "/conf", f.index, f.r + "/kaputt.db"); s.assertEqual(c.db.execute("SELECT count(*) FROM total").fetchone(), (0,))

    def test_short_lived(s):
        f = s.f; f.c.step((f.t, f.boot), T0 + f.t); f.run(pkg=1.0); f.busy += 100; f.run(pkg=3.0)
        r, _ = f.rows(); s.assertGreater(r[("Systemdienste", 0)], 15)

    def test_suspend_and_ac(s):
        f = s.f; f.c.step((f.t, f.boot), T0 + f.t); f.run(); f.boot += 3600; f.run(); f.run()
        _, (_, sec) = f.rows(); s.assertEqual(sec, 20)
        f.w("sys/class/power_supply/BAT0/status", "Charging"); f.run(); f.run()
        s.assertNotIn("last_full", f.c.meta)
        f.w("sys/class/power_supply/BAT0/status", "Full"); f.run(); full = int(f.c.meta["last_full"])
        f.w("sys/class/power_supply/BAT0/status", "Discharging"); f.run(); f.run()
        _, (_, sec) = f.rows(); s.assertEqual(sec, 30); s.assertEqual(int(f.c.meta["last_full"]), full)

    def test_status_and_rights(s):
        f = s.f; f.c.step((f.t, f.boot), T0 + f.t); f.run()
        st = json.load(open(f.r + "/run/status.json")); s.assertEqual(st["nvidia"], "suspended")
        left, full = model.runtime(st); s.assertAlmostEqual(left / 3600, 27.2 / 9, delta=.02); s.assertAlmostEqual(full / 3600, 33.9 / 9, delta=.02)
        s.assertEqual(os.stat(f.r + "/state").st_mode & 0o777, 0o700)

    def test_rename(s):
        f = s.f; f.c.db.executemany("INSERT INTO energy VALUES(?,?,?,?)", [(300, "gui", 0, 5), (300, "Stromverbrauch", 0, 2), (600, "gui", 1, 1)]); f.c.db.commit()
        c = C.Collector(f.r, f.r + "/state", f.r + "/run", f.r + "/conf", f.index, "")
        s.assertEqual(c.db.execute("SELECT * FROM energy ORDER BY ts").fetchall(), [(300, "Powermeter", 0, 7), (600, "Powermeter", 1, 1)])

    def test_idle_cap(s):
        f = s.f; f.c.step((f.t, f.boot), T0 + f.t); f.run(pkg=8.4, p2000=10)   # Start unter Last: 8 W CPU, hoechstens 1,5 W davon Leerlauf
        r, (tot, _) = f.rows(); k = tot / (80 + 4 + 5)
        s.assertAlmostEqual(r[("Ohne App", 0)] / r[("Firefox-Browser", 0)], 15 / 65, places=3)

    def test_model(s):
        f = s.f; f.c.step((f.t, f.boot), T0 + f.t)
        for _ in range(100): f.run(pkg=2.0 + _ % 2, p2000=20, p2100=5)
        f.rows()
        for p in ("stunde", "voll", "woche"):
            d = model.load(p, {}, f.r + "/state/verbrauch.db", now=T0 + f.t)
            s.assertAlmostEqual(d["wh"], 2.5, delta=.01); s.assertAlmostEqual(sum(d["hw"]), d["wh"], places=4)
            s.assertEqual(d["apps"][-1][0], "Ohne App"); s.assertEqual(d["top"], "Firefox-Browser"); s.assertEqual(len(d["bars"]), len(d["bar_names"]))
        s.assertAlmostEqual(sum(d["bars"]), 2.5, delta=.01)
        db = f.r + "/state/verbrauch.db"; now = T0 + f.t; day = __import__("time").localtime(now)[:3]
        for p in ("stunde", "voll", "woche", "bereich"):
            d = model.load(p, {}, db, now=now, days=(day, day)); s.assertEqual(len(d["bars"]), len(d["ranges"])); s.assertAlmostEqual(d["wh"], 2.5, delta=.01)
            parts = [model.detail(d, i, db) for i in range(len(d["bars"]))]
            s.assertAlmostEqual(sum(x["wh"] for x in parts), d["wh"], places=6); s.assertAlmostEqual(sum(sum(x["hw"]) for x in parts), sum(d["hw"]), places=6)
        s.assertEqual(len(d["bars"]), 24); s.assertEqual(model.days_with_data(db), [day])
        d = model.load("bereich", {}, db, days=((2026, 3, 1), (2026, 12, 31))); s.assertEqual((len(d["bars"]), d["unit"]), (306, "Wh")); s.assertEqual(len(d["watts"]), 306); s.assertAlmostEqual(max(d["watts"]), d["wh"] * 3600 / d["seconds"], places=6); s.assertEqual(len(set(d["ranges"])), 306)
        f.c.db.execute("INSERT INTO energy SELECT ts-86400, app, hw, joule*2 FROM energy"); f.c.db.execute("INSERT INTO total SELECT ts-86400, joule*2, seconds FROM total"); f.c.db.commit()
        c = model.compare(__import__("time").localtime(now - 86400)[:3], day, db); s.assertAlmostEqual(sum(v[0] for _, v in c["apps"]), 18, delta=.1); s.assertAlmostEqual(sum(v[1] for _, v in c["hw"]), 9, delta=.05); s.assertEqual(c["apps"][-1][0], "Ohne App")
        n = model.export(f.r + "/x.csv", 0, now + 999, db); L = open(f.r + "/x.csv", encoding="utf-8-sig").read().splitlines(); s.assertEqual(len(L), n + 1); s.assertEqual(L[0], "Zeit;App;Bauteil;Wh"); s.assertRegex(L[1], r"^20..-..-.. ..:..;.+;.+;\d+,\d{5}$")

    def sim(s, noise=.15, events=None, breaks=()):
        """Simulierter Laptop mit bekannten Werten; die Messreihe muss sie wiederfinden."""
        import measure as M, random
        rnd = random.Random(5); st = {"t": 0.0, "j": 0.0, "kbd": 0, "cpu": 0, "scr": .3, "wlan": "an", "bt": 1, "ssd": 0, "cam": 0, "ton": 0, "tx": 0.0, "ms": 0.0}
        def tick():
            st["t"] += 1; rapl = 1.8 + rnd.uniform(-.4, .6) + 5 * st["cpu"] + .7 * (st["wlan"] == "senden") + 1.2 * st["ssd"]
            st["j"] += rapl; st["tx"] += 4e6 * (st["wlan"] == "senden") + 2e3; st["ms"] += 1.5e9 * st["ssd"]
            scr = 0 if st["scr"] == "aus" else 1.9 + 4.2 * st["scr"]
            w = 2.5 + 1.2 * rapl + scr + .8 * st["kbd"] + .45 * (st["wlan"] != "aus") + 1.1 * (st["wlan"] == "senden") + .02 * st["bt"] + 2.4 * st["ssd"] + 1.3 * st["cam"] + .3 * st["ton"]
            st["b"] = {"status": "Discharging", "percent": 80, "watt": w + .0004 * st["t"] + rnd.gauss(0, noise)}
            for at, k, v in events or (): 
                if st["t"] == at: st["over"] = {**st.get("over", {}), k: v}
            st["b"].update(st.get("over", {}))
        def put(k, conv=lambda x: x):
            def f(v): st[k] = conv(v); return k not in breaks
            return f
        on = lambda v: v == "an"; oo = ["aus", "an"] * 2 + ["aus"]; T = M.Test
        tests = [T("tastatur", "Tastaturlicht", [0, .5, 1, 0, .5, 1, 0], 0, put("kbd"), settle=6, measure=16), T("verlust", "V", oo, "aus", put("cpu", on)),
                 T("display", "Bildschirm", [.05, .5, 1.0, "aus", .75, .25, .25, .75, "aus", 1.0, .5, .05], "aus", put("scr")),
                 T("wlan", "WLAN", ["an", "senden", "aus", "an", "senden", "aus", "an"], "aus", put("wlan"), lambda: st["tx"], slow=("an",)),
                 T("bluetooth", "Bluetooth", ["aus", "an"] * 3 + ["aus"], "aus", put("bt", on)), T("ssd_aktiv", "SSD", oo, "aus", put("ssd", on), lambda: st["ms"]),
                 T("webcam", "Webcam", oo, "aus", put("cam", on)), T("ton", "Lautsprecher", oo, "aus", put("ton", on))]
        tick(); r = M.Series(tests, lambda: st["b"], lambda: (st["t"] // 2 * 2, st["j"] if st["t"] % 2 == 0 else st["old"]), lambda: st["t"])
        st["old"] = st["j"]; n = 0
        while not r.done:
            r.tick()
            if st["t"] % 2 == 0: st["old"] = st["j"]
            tick(); n += 1; s.assertLess(n, 3000); s.assertLessEqual(r.elapsed, r.total)
        return r, n

    def test_series(s):
        r, n = s.sim(); v, lines, raw = r.results(); print("\n", n // 60, "min", v, *lines, sep="\n")
        s.assertIsNone(r.error); s.assertLess(n, 1800)
        for k, w, d in (("verlust", .2, .05), ("display_grund", 2.11, .25), ("wlan", .45, .2), ("wlan_joule_pro_mb", .275, .06), ("ssd_aktiv", 2.4, .35), ("ssd_tempo", 1500, 1), ("webcam", 1.3, .2), ("bluetooth", 0, .12), ("ton", .3, .2)):
            s.assertAlmostEqual(v[k], w, delta=d, msg=k)
        s.assertAlmostEqual(v["display"][-1][1], 3.99, delta=.25); s.assertAlmostEqual(v["tastatur"][-1][1], .8, delta=.15)
        s.assertEqual(json.loads(json.dumps(v)).keys(), v.keys())
        import measure as M; vals, again, items, calm = M.report(json.loads(json.dumps(raw))); s.assertEqual(vals, v); s.assertEqual(len(items), 10); s.assertEqual([i[0] for i in items if i[1] is None], ["Bluetooth"]); s.assertEqual([x.replace("Verluste der Stromversorgung", "V") for x in again], lines)
        s.assertEqual(len([x for x in lines if "±" in x]), 6)

    def test_series_problems(s):
        s.assertIn("Netzteil", s.sim(events=[(300, "status", "Charging")])[0].error)
        s.assertIn("leer", s.sim(events=[(300, "percent", 5)])[0].error)
        r, _ = s.sim(breaks=("bt", "cam")); v, lines, _ = r.results()
        s.assertNotIn("webcam", v); s.assertIn("wlan", v); s.assertTrue(any("Webcam: ließ sich nicht" in x for x in lines))
        v, lines, _ = s.sim(noise=6)[0].results(); s.assertTrue(any("zu klein" in x or "nicht eindeutig" in x for x in lines))

    def test_values_checked(s):
        import measure as M
        for bad in (None, [], {"wlan": -1}, {"wlan": "1"}, {"wlan": float("nan")}, {"wlan": True}, {"verlust": 5}, {"display": [[0, 5], [1, 1]]}, {"display": "x"}, {"display": [[0, 999]]}, {"x": 1}):
            s.assertEqual(M.valid(bad), {})
        f = s.f; f.c.user_dir = f.r + "/k"; M.save({"wlan": .4}, [], f.c.user_dir)
        open(f.r + "/k/messwerte.json", "w").write("[" * 100000); f.c.load_values(); s.assertEqual(f.c.values, {})

    def test_ssd(s):
        """Die Auslastung des Kernels (alte Rohdaten: ms/s) darf den Wert nicht hochrechnen, kurze Zugriffe zaehlen nach Datenmenge."""
        import measure as M
        W = lambda n, st, w, c, r: {"state": st, "t": n * 30 + 10, "from": n * 30, "to": n * 30 + 20, "watt": w, "rate": r, "cpu": c}
        raw = [{"key": "ssd_aktiv", "failed": None, "windows": [W(0, "aus", 8, 2, 5), W(1, "an", 14, 3, 200), W(2, "aus", 8.2, 2, 5), W(3, "an", 14.2, 3, 600), W(4, "aus", 8, 2, 5)]}]
        v, lines, items, _ = M.report(raw); s.assertAlmostEqual(v["ssd_aktiv"], 5, delta=.2); s.assertNotIn("ssd_tempo", v)
        h = tempfile.mkdtemp(); keep = os.environ.get("HOME"); os.environ["HOME"] = h; M.save({"ssd_aktiv": 9, "wlan": .2}, raw); M.refresh(); os.environ["HOME"] = keep
        s.assertEqual(json.load(open(h + "/.config/powermeter/messwerte.json")), {"ssd_aktiv": v["ssd_aktiv"]})
        f = s.f; f.c.values = {"ssd_aktiv": 5.0, "ssd_tempo": 1000}; f.c.prev = {"extra": (False, 0, 0, 0)}
        io = lambda ms, size: sum(f.c.estimate(10, {"watt": 20}, {}, ({"x": 1}, {"x": 1}, {"x": 1e9}), (False, 0, ms, size))[1].get((a, 3), 0) for a in ("x", "Systemdienste"))
        s.assertAlmostEqual(io(500, 2e9), 10); s.assertAlmostEqual(io(3000, 2e9), 15); s.assertAlmostEqual(io(99999, 0), 50)

    def test_runtime_follows_brightness(s):
        import measure as M
        f = s.f; f.c.user_dir = f.r + "/k"; M.save({"display_grund": 4, "display": [[.1, 0], [1, 5]]}, [], f.c.user_dir)
        def light(level, watt): f.w("sys/class/backlight/intel_backlight/brightness", level); f.w("sys/class/power_supply/BAT0/current_now", int(watt / 11.59 * 1e6))
        light(1000, 12); f.c.step((f.t, f.boot), T0 + f.t)
        for _ in range(30): f.run(pkg=1.0)
        s.assertAlmostEqual(f.c.avg, 12, delta=.05); light(100, 7); f.run(pkg=1.0); s.assertAlmostEqual(f.c.avg, 7, delta=.1)
        light(1000, 12); f.run(pkg=1.0); s.assertAlmostEqual(f.c.avg, 12, delta=.1)

    def test_measured_values_used(s):
        import measure as M
        f = s.f; f.c.user_dir = f.r + "/k"
        M.save({"wlan": .5, "wlan_joule_pro_mb": 0, "verlust": .2, "display_grund": 2, "display": [[.05, 0], [.3, 1], [1, 4]], "tastatur": [[0, 0], [1, .8]], "bluetooth": .1, "ton": .3, "webcam": 1.3}, [], f.c.user_dir)
        f.w("sys/class/leds/dell::kbd_backlight/max_brightness", 2); f.w("sys/class/leds/dell::kbd_backlight/brightness", 1); f.w("sys/class/rfkill/rfkill0/type", "bluetooth")
        f.w("sys/class/rfkill/rfkill0/soft", 0); f.w("sys/class/rfkill/rfkill0/hard", 0); f.w("proc/asound/card0/pcm0p/sub0/status", "state: RUNNING")
        f.w("sys/usb/1-12/power/control", "auto"); f.w("sys/usb/1-12/power/runtime_status", "active"); os.makedirs(f.r + "/sys/usb/1-12/1-12:1.0"); os.makedirs(f.r + "/sys/class/video4linux/video0")
        os.symlink(f.r + "/sys/usb/1-12/1-12:1.0", f.r + "/sys/class/video4linux/video0/device")
        f.c.step((f.t, f.boot), T0 + f.t); f.run(pkg=1.0, gpu=.4, ram=.5); r, _ = f.rows()
        s.assertAlmostEqual(r[("Ohne App", 6)], (.4 + .1 + .3 + 1.3) * 10, places=2); s.assertAlmostEqual(r[("Ohne App", 1)], 4.8, places=2); s.assertAlmostEqual(r[("Ohne App", 3)], 5.5, places=2)
        # Grundlast 2 + 1 W, aber nie mehr, als der Akku hergibt
        s.assertAlmostEqual(sum(r.values()), 90, delta=.1); s.assertAlmostEqual(r[("Ohne App", 4)], 30, delta=9)
        f.w("sys/class/leds/dell::kbd_backlight/stop_timeout", "10s"); f.w("proc/interrupts", " 1:  5 6  IO-APIC 1-edge i8042"); s.assertTrue(f.c.keyboard_lit(f.r + "/sys/class/leds/dell::kbd_backlight"))
        f.c.keys = (11, f.c.keys[1] - 20); s.assertFalse(f.c.keyboard_lit(f.r + "/sys/class/leds/dell::kbd_backlight"))

    def test_live(s):
        f = s.f; f.c.step((f.t, f.boot), T0 + f.t); full = lambda: dict(json.load(open(f.r + "/run/status.json")), fresh=True)
        for i in range(12): f.run(pkg=2.0 + i % 2, p2000=20)
        d = model.load("live", full()); s.assertEqual(len(d["bars"]), 30); s.assertAlmostEqual(d["seconds"], 120, delta=1); s.assertEqual([round(b) for b in d["bars"]], [0] * 18 + [9] * 12)
        # Ein gewaehlter Balken wandert mit neuen Messungen nach links und behaelt seinen Inhalt
        t, v = d["ranges"][20][0], model.detail(d, 20)["wh"]; f.run(pkg=2.0); f.run(pkg=3.0); e = model.load("live", full()); s.assertEqual(e["ranges"][18][0], t); s.assertAlmostEqual(model.detail(e, 18)["wh"], v, places=6)
        for i in range(45): f.run(dt=10.13 if i % 3 else 9.9, pkg=2.0 + i % 2, p2000=20)       # krumme Abstaende duerfen keine Luecken geben
        d = model.load("live", full()); s.assertAlmostEqual(d["seconds"], 300, delta=11); s.assertAlmostEqual(d["wh"], .75, delta=.03); s.assertAlmostEqual(sum(d["hw"]), d["wh"], places=5)
        s.assertEqual([round(b) for b in d["bars"]], [9] * 30); s.assertEqual(d["top"], "Firefox-Browser"); parts = [model.detail(d, i) for i in range(30)]
        s.assertAlmostEqual(sum(p["wh"] for p in parts), d["wh"], places=6); s.assertAlmostEqual(sum(sum(p["hw"]) for p in parts), d["wh"], places=5)
        f.t += 301; f.boot += 301; f.w("sys/class/power_supply/BAT0/status", "Charging"); f.c.step((f.t, f.boot), T0 + f.t)
        s.assertEqual(model.load("live", full())["wh"], 0); s.assertEqual(model.load("live", None)["apps"], [])

    def test_old_folder(s):
        h = tempfile.mkdtemp(); old, new = h + "/.config/stromverbrauch", h + "/.config/powermeter"
        import measure as M
        s.assertEqual(M.folder(h), new); os.makedirs(old); open(old + "/messwerte.json", "w").write('{"wlan": 0.4}'); s.assertEqual(M.folder(h), old)
        s.f.c.home = h; s.f.c.load_values(); s.assertEqual(s.f.c.values, {"wlan": .4})
        keep = os.environ.get("HOME"); os.environ["HOME"] = h; M.adopt(); M.adopt(); os.environ["HOME"] = keep
        s.assertEqual(os.listdir(h + "/.config"), ["powermeter"]); s.f.c.load_values(); s.assertEqual(s.f.c.values, {"wlan": .4})

    def test_follow(s):
        f = Fake(); f.c.user_dir = f.r + "/user"; calls = []; code = [1]
        run = lambda cmd, **k: calls.append(cmd[-2:]) or type("R", (), {"returncode": code[0]})
        f.c.follow(True, run); s.assertEqual((calls, f.c.source), ([], "bat"))      # nothing stored: nothing to do
        f.w("user/einstellungen.json", "{}")
        f.c.follow(True, run); s.assertEqual(calls, [])
        f.c.follow(False, run); s.assertEqual((calls, f.c.source), ([["apply", "ac"]], "bat"))   # refused: tries again
        code[0] = 0; f.c.follow(False, run); f.c.follow(False, run); s.assertEqual((len(calls), f.c.source), (2, "ac"))
        s.assertEqual(f.c.db.execute("SELECT value FROM meta WHERE key='quelle'").fetchone()[0], "ac")     # still known after a restart
        code[0] = 1
        for _ in range(5): f.c.follow(True, run)
        s.assertEqual((len(calls), f.c.source), (5, "bat"))
        t = time.monotonic(); f.w("sys/class/power_supply/BAT0/status", "Charging"); f.c.rest(0.2, False); s.assertGreater(time.monotonic() - t, 0.19)

    def test_night(s):
        n = {"full": 50, "suspend": 1.0, "hibernate": 0.05, "wait": 7200}
        s.assertAlmostEqual(model.night(n, "suspend", "suspend"), 16); s.assertAlmostEqual(model.night(n, "hibernate", "suspend"), 0.8)
        s.assertAlmostEqual(model.night(n, "suspend", "suspend-then-hibernate"), 4.6); s.assertIsNone(model.night(n, "nothing", "suspend"))
        s.assertIsNone(model.night(dict(n, hibernate=None), "hibernate", "suspend")); s.assertIsNone(model.night(None, "suspend", "suspend"))

    def test_now(s):
        rows = [["Firefox", 0, 20], ["Ohne App", 4, 40]]
        st = {"fresh": True, "on_battery": True, "time": 1000, "live": {"rows": [], "bars": [[5, 60, 10, rows], [15, 60, 10, rows], [45, 600, 10, rows]]}}
        d = model.now(st, lambda when: 0.5 if when < 990 else 1)
        s.assertAlmostEqual(d["hw"][4] * 3600 / d["seconds"], 3); s.assertAlmostEqual(d["wh"] * 3600 / d["seconds"], 5)
        s.assertIsNone(model.now(dict(st, on_battery=False))); s.assertIsNone(model.now(None))

    def test_journal(s):
        E = lambda t, i, m: json.dumps({"__REALTIME_TIMESTAMP": str(int((t + 99) * 1e6)), "_SOURCE_REALTIME_TIMESTAMP": str(int(t * 1e6)), "MESSAGE_ID": i, "MESSAGE": m})
        A, Z = timeline.START, timeline.STOP; go = lambda t, k: E(t, A, f"Performing sleep operation '{k}'..."); back = lambda t: E(t, Z, "System returned from sleep operation 'suspend-then-hibernate'.")
        text = "\n".join([back(5), go(100, "suspend"), back(700), go(701, "hibernate"), back(9000), "kaputt", "[]", go(9100, "suspend"), back(9103), go(9200, "suspend"), go(9900, "hibernate"), back(9990)])
        s.assertEqual(timeline.sleeps(0, lambda *a: text), [(100, 700, "suspend"), (701, 9000, "hibernate"), (9900, 9990, "hibernate")])
        boots = json.dumps([{"index": i, "first_entry": a * 10**6, "last_entry": b * 10**6} for i, a, b in ((-2, 10, 500), (-1, 530, 900), (0, 5000, 6000))])
        s.assertEqual(timeline.offs(lambda *a: boots), [(900, 5000, "off")])
        for bad in ("", "x", "{}", "[1]", '[{"index": 0}]'): s.assertEqual(timeline.offs(lambda *a: bad), [])

    def test_upower(s):
        f = s.f; b = "sys/class/power_supply/BAT0/model_name"; d = "var/lib/upower/history-charge-"; get = lambda: timeline.upower(f.r, f.r + "/sys/class/power_supply/BAT0")
        s.assertEqual(get(), []); f.w(b, "DELL GPM0365"); s.assertEqual(get(), [])
        f.w(d + "Maus-1.dat", "5\t9.0\tdischarging"); f.w(d + "DELL_GPM0365-97-1.dat", "100\t80,500\tdischarging\n130\t0,000\tunknown\n160\t81,000\tcharging"); s.assertEqual(get(), [(100, 80.5, False), (160, 81.0, True)])
        f.w(d + "DELL_GPM0365-96-1.dat", "160\t81.000\tcharging\nkaputt\n5\tx\ty"); s.assertEqual(len(get()), 2)       # zweite Datei fuer denselben Akku
        f.c.keep((150, 80, 27, 0)); f.c.backfill(T0); s.assertEqual([r[0] for r in f.c.db.execute("SELECT ts FROM battery")], [100, 150, 160]); f.c.db.execute("DELETE FROM battery"); f.c.db.commit()
        f.c.backfill(T0); s.assertEqual(f.c.db.execute("SELECT ts, percent, ac FROM battery").fetchall(), [(100, 80.5, 0), (160, 81.0, 1)])

    def test_sleep_detected(s):
        f = s.f; f.c.step((f.t, f.boot), T0 + f.t); f.run(); rows = lambda: f.c.db.execute("SELECT * FROM sleep").fetchall(); wall = lambda: T0 + f.t
        real = f.run; off = [0]
        def step(dt, sleep=0, mah=2386):
            f.w("sys/class/power_supply/BAT0/charge_now", mah * 1000); f.t += dt; f.boot += dt + sleep; off[0] += sleep; f.sync(); f.c.step((f.t, f.boot), T0 + f.t + off[0])
        a = T0 + f.t; step(10, 7200, 2300); b = T0 + f.t + off[0]; s.assertEqual(rows(), [])
        for _ in range(100): step(10, 0, 2300)
        s.assertEqual(rows(), [(a, b, "sleep")])            # ohne Systemprotokoll ist nur die Dauer bekannt
        d = model.timeline("live", None, f.r + "/state/verbrauch.db", now=b + 990); p = d["phases"][0]; s.assertAlmostEqual(p["loss"], 86 / 2974 * 100, places=3); s.assertAlmostEqual(p["watt"], .086 * 11.4 / 7210 * 3600, places=3); s.assertAlmostEqual(d["loss"], p["loss"])
        f.c.journal = lambda *x: "" if x[0] == "--list-boots" else "\n".join(json.dumps({"__REALTIME_TIMESTAMP": str(int(t) * 10**6), "MESSAGE_ID": i, "MESSAGE": f"'{k}'"}) for t, i, k in ((c + 2, timeline.START, "suspend"), (c + 3600, timeline.STOP, ""), (c + 3602, timeline.START, "hibernate"), (c + 9000, timeline.STOP, "")))
        c = T0 + f.t + off[0]; step(10, 9000, 2250); s.assertEqual([r[2] for r in rows()], ["sleep", "suspend", "hibernate"])
        for _ in range(100): step(10, 0, 2250)
        s.assertEqual(len(rows()), 3); d = model.timeline("live", None, f.r + "/state/verbrauch.db", now=T0 + f.t + off[0]); x, y = d["phases"][1:]; s.assertTrue(x["about"] and y["about"]); s.assertAlmostEqual(x["loss"] + y["loss"], 50 / 2974 * 100, places=3); s.assertEqual(len(d["sleeps"]), 2)

    def test_timeline_losses(s):
        def T(points, phases, now=100000, **k):
            db = sqlite3.connect(s.f.r + "/t.db"); db.executescript("DROP TABLE IF EXISTS battery; DROP TABLE IF EXISTS sleep;" + C.SCHEMA)
            db.executemany("INSERT INTO battery VALUES(?,?,?,?)", points); db.executemany("INSERT INTO sleep VALUES(?,?,?)", phases); db.commit(); db.close()
            return model.timeline("live", {"battery": {"full": 50}}, s.f.r + "/t.db", now=now)
        loss = lambda d: [None if p["loss"] is None else round(p["loss"], 2) for p in d["phases"]]
        P = lambda t, p, ac=0: (t, p, p / 2, ac); two = [(20000, 27200, "suspend"), (27203, 60000, "hibernate")]
        d = T([P(19990, 80), P(60010, 76)], two); s.assertEqual(loss(d), [4, 0]); s.assertTrue(d["phases"][0]["about"]); s.assertEqual(d["phases"][1]["watt"], 0)
        d = T([P(19990, 80), P(27201, 78), P(60010, 76)], two); s.assertEqual(loss(d), [2, 2]); s.assertFalse(d["phases"][0]["about"])       # Wert beim Wechsel bekannt
        d = T([P(19990, 80), P(60010, 76), P(70000, 70), P(73600, 69)], two + [(70000, 73600, "suspend")]); s.assertEqual(loss(d), [2, 2, 1]); s.assertAlmostEqual(d["phases"][2]["watt"], .5); s.assertAlmostEqual(d["loss"], 5)
        d = T([P(19990, 80, 1), P(60010, 76)], two); s.assertEqual(loss(d), [None, None]); s.assertIsNone(d["loss"]); s.assertEqual(len(d["sleeps"]), 1)
        d = T([P(19990, 80), P(60010, 95, 1), P(61000, 96, 1), P(62000, 95)], two); s.assertEqual(loss(d), [None, None]); s.assertEqual(d["ac"], [[60010, 62000]])
        d = T([P(19990, 80), P(60003, 80), P(60060, 76)], two); s.assertEqual(loss(d), [4, 0])     # alter Wert direkt nach dem Aufwachen
        d = T([P(19990, 80), P(60010, 76)], [(5000, 60000, "hibernate")], now=100000); s.assertEqual(d["slept"], 60000 - 13600)      # nur der sichtbare Teil zaehlt
        d = T([P(1, 80)], two); s.assertEqual(loss(d), [None, None]); d = T([], []); s.assertEqual((d["phases"], d["loss"]), ([], None))
        d = T([P(19990, 80), P(60010, 76)], [(20000, 30000, "suspend"), (30002, 40000, "suspend"), (40002, 60000, "suspend"), (60200, 61000, "off")]); s.assertEqual([(p["start"], p["end"]) for p in d["phases"]], [(20000, 60000), (60200, 61000)]); s.assertEqual(len(d["sleeps"]), 1)
        # UPower kennt nur ganze Prozent: keine Leistung aus einem einzelnen Prozent ableiten
        Q = lambda t, p, ac=0: (t, p, None, ac); one = [(20000, 27200, "suspend")]
        d = T([Q(19990, 80), Q(27210, 79)], one); s.assertTrue(d["coarse"]); s.assertEqual(loss(d), [1]); s.assertIsNone(d["phases"][0]["watt"]); d = T([Q(19990, 80), Q(27210, 76)], one); s.assertAlmostEqual(d["phases"][0]["watt"], 1)
        d = T([Q(19990, 80, 1), Q(27210, 90, 1)], one); s.assertEqual((d["charged"], d["loss"]), (1, None)); d = T([], one); s.assertEqual(d["charged"], 0)
        # Zeitraum: wie oben gewaehlt, mindestens 24 Stunden
        w = lambda p, full=0, **k: model.window(p, {"last_full": full}, T0, **k); s.assertEqual(w("stunde")[0], T0 - 86400); s.assertEqual(w("voll", T0 - 500)[0], T0 - 86400); s.assertEqual(w("voll", T0 - 200000)[0], T0 - 200000)
        day = time.localtime(T0 - 5 * 86400)[:3]; a, b, _ = w("bereich", days=(day, day)); s.assertAlmostEqual(b - a, 86400, delta=3700)
        for n in (1, 3, 7, 30, 90): s.assertTrue(3 <= len(model.axis(T0 - n * 86400, T0)) <= 10, n)

    def test_translations(s):
        import ast, glob, i18n, re
        d = os.path.dirname(i18n.__file__); seen = set()
        for p in glob.glob(d + "/*.py"):
            for n in ast.walk(ast.parse(open(p).read())):
                if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "T" and isinstance(n.args[0], ast.Constant): seen.add(n.args[0].value)
        import measure; seen |= set(model.KINDS.values()) | set(measure.TITLES.values()) | {x for h in model.HW for x in h} | {n for _, n in model.PERIODS} | {"Ohne App", "Systemdienste", "Weitere Apps"}
        s.assertEqual(seen - set(i18n.EN), set()); s.assertEqual(set(i18n.EN) - seen, set())
        for a, b in i18n.EN.items(): s.assertEqual(sorted(re.findall(r"{\w+}", a)), sorted(re.findall(r"{\w+}", b)), a)

unittest.main()
