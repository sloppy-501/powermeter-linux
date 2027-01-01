"""Tests the settings against stand-ins for the system services. Needs python3-gi and dbus-daemon, otherwise it is skipped."""
import json, os, shutil, subprocess, sys, tempfile, time, unittest
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__)); LIB = os.path.join(HERE, "../package/usr/lib/powermeter")
try:
    import gi
    from gi.repository import Gio
    ready = bool(shutil.which("dbus-run-session") and shutil.which("glib-compile-schemas"))
except ImportError:
    ready = False
if not ready:
    sys.exit(print("Settings: skipped, python3-gi, dbus-daemon or glib-compile-schemas is missing"))

SCHEMA = """<schemalist>
<enum id="action"><value nick="blank" value="0"/><value nick="suspend" value="1"/><value nick="shutdown" value="2"/><value nick="hibernate" value="3"/><value nick="interactive" value="4"/><value nick="nothing" value="5"/></enum>
<schema id="org.cinnamon.settings-daemon.plugins.power" path="/org/cinnamon/settings-daemon/plugins/power/">
<key name="idle-dim-battery" type="b"><default>true</default></key><key name="idle-dim-ac" type="b"><default>false</default></key>
<key name="sleep-display-battery" type="i"><default>1800</default></key><key name="sleep-display-ac" type="i"><default>1800</default></key>
<key name="lid-close-battery-action" enum="action"><default>"suspend"</default></key><key name="lid-close-ac-action" enum="action"><default>"suspend"</default></key>
<key name="sleep-inactive-battery-timeout" type="i"><default>1800</default></key><key name="sleep-inactive-ac-timeout" type="i"><default>0</default></key></schema>
<schema id="org.cinnamon.SessionManager" path="/org/cinnamon/SessionManager/">
<key name="suspend-action" type="s"><choices><choice value="suspend"/><choice value="suspend-then-hibernate"/></choices><default>"suspend"</default></key></schema>
</schemalist>"""


def w(path, v):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(str(v) + "\n")


def prepare(r):
    """Files and environment for the stand-in system in the folder r."""
    for p, v in {"power_supply/BAT0/type": "Battery", "power_supply/BAT0/status": "Discharging", "backlight/intel_backlight/max_brightness": 1000,
                 "backlight/intel_backlight/brightness": 400, "leds/dell::kbd_backlight/max_brightness": 2, "leds/dell::kbd_backlight/brightness": 1,
                 "net/wlp2s0/wireless/x": "", "rfkill/rfkill0/type": "bluetooth", "rfkill/rfkill0/soft": 0, "rfkill/rfkill0/hard": 0}.items():
        w(f"{r}/sys/class/{p}", v)
    w(r + "/schemas/test.gschema.xml", SCHEMA)
    subprocess.run(["glib-compile-schemas", r + "/schemas"], check=True)
    return dict(os.environ, POWERMETER_TEST=r, HOME=r + "/home", GSETTINGS_SCHEMA_DIR=r + "/schemas", GSETTINGS_BACKEND="memory", LANGUAGE="de")


def start(r):
    """Inside the session bus: starts the stand-ins and uses this bus as the system bus."""
    os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = os.environ["DBUS_SESSION_BUS_ADDRESS"]
    p = subprocess.Popen([sys.executable, HERE + "/fake_system.py", r])
    for _ in range(100):
        if os.path.exists(r + "/ready"):
            break
        time.sleep(0.05)
    sys.path.insert(0, LIB)
    import devices
    devices.SYS = r + "/sys"
    devices.set_bluetooth = lambda on: w(r + "/sys/class/rfkill/rfkill0/soft", int(not on)) or True
    return p


if "POWERMETER_TEST" not in os.environ:
    with tempfile.TemporaryDirectory() as tmp:
        sys.exit(subprocess.run(["dbus-run-session", "--", sys.executable, os.path.abspath(__file__), *sys.argv[1:]], env=prepare(tmp)).returncode)
R = os.environ["POWERMETER_TEST"]


class Settings(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.service = start(R)
        import settings
        c.m = settings

    @classmethod
    def tearDownClass(c):
        c.service.terminate(); c.service.wait()

    def setUp(s):
        s.plug(False)
        s.m.save_store({"bat": {}, "ac": {}})
        w(R + "/sys/class/backlight/intel_backlight/brightness", 400)
        w(R + "/calls", "")

    def plug(s, ac): w(R + "/sys/class/power_supply/BAT0/status", "Charging" if ac else "Discharging")
    def level(s): return int(open(R + "/sys/class/backlight/intel_backlight/brightness").read())
    def calls(s): return [json.loads(x) for x in open(R + "/calls") if x.strip()]

    def test_brightness_per_source(s):
        b = s.m.Brightness(); before = b.state()
        s.assertEqual((b.get("bat"), b.get("ac")), (0.4, 0.4))
        s.assertTrue(b.set(0.2, "bat")); s.assertEqual(s.level(), 200)
        s.assertEqual((b.get("bat"), b.get("ac")), (0.2, 0.4))          # the other source keeps what it had
        s.assertTrue(b.set(0.9, "ac")); s.assertEqual(s.level(), 200)   # only stored for later
        s.plug(True); s.assertTrue(s.m.apply("ac")); s.assertEqual(s.level(), 900)
        s.plug(False); s.assertTrue(s.m.apply("bat")); s.assertEqual(s.level(), 200)
        b.restore(before); s.assertEqual(s.level(), 400); s.assertFalse(os.path.exists(s.m.store_path()))
        b.set(0.2, "bat"); b.set(0.2, "ac"); s.assertFalse(os.path.exists(s.m.store_path()))    # same value on both: nothing to switch

    def test_profile(s):
        p = s.m.Profile(); s.assertEqual(p.get("bat"), "balanced")
        s.assertTrue(p.set("power-saver", "bat")); s.assertEqual((p.live(), p.get("ac")), ("power-saver", "balanced"))
        s.assertFalse(p.set("turbo", "bat")); s.assertEqual(p.get("bat"), "power-saver")
        p.reset("bat"); p.reset("ac"); s.assertEqual(p.live(), "balanced"); s.assertFalse(os.path.exists(s.m.store_path()))

    def test_store_is_checked(s):
        for bad in ("[", "[]", '{"bat": 3}', '{"bat": {"helligkeit": "x", "profil": "a b"}}', '{"bat": {"helligkeit": 0}, "ac": {"helligkeit": NaN}}', '{"bat": {"helligkeit": true}}', "[" * 9000):
            w(s.m.store_path(), bad); s.assertEqual(s.m.load_store(), {"bat": {}, "ac": {}}, bad)

    def test_desktop(s):
        lid, was = s.m.MAKERS["deckel"](), None
        was = lid.state(); s.assertEqual(lid.get("bat"), "suspend")
        lid.set("nothing", "ac"); s.assertEqual((lid.get("bat"), lid.get("ac")), ("suspend", "nothing"))
        lid.restore(was); s.assertEqual((lid.get("ac"), lid.state()), ("suspend", [None, None]))
        off = s.m.MAKERS["aus"](); off.set(120, "bat"); s.assertEqual(off.get("bat"), 120); off.reset("bat"); s.assertEqual(off.get("bat"), 1800)
        kind = s.m.sleep_kind(); kind.set("suspend-then-hibernate"); s.assertEqual(kind.get(), "suspend-then-hibernate")
        s.assertIsNone(s.m.Desktop("org.example.missing", "x").get()); s.assertIsNone(s.m.Desktop(s.m.SESSION, "missing").get())
        s.assertIsNone(s.m.OldSleepKind().get())

    def test_wifi(s):
        n = s.m.WifiSaving(); n.driver = lambda: True
        s.assertTrue(n.get()); was = n.state()
        s.assertTrue(n.set(False)); s.assertFalse(n.get())
        update, activate = s.calls()
        s.assertEqual(update[1]["802-11-wireless"], {"ssid": ["ay", list(b"Test")], "mtu": ["u", 0], "powersave": ["u", 2]})    # everything else stays, with its type
        s.assertEqual(update[1]["connection"]["timestamp"], ["t", 5]); s.assertEqual(activate[0], "ActivateConnection")
        n.restore(was); s.assertNotIn("powersave", s.calls()[-2][1]["802-11-wireless"])
        w(R + "/calls", ""); n.reset(); n.restore(was); s.assertEqual(s.calls(), [])     # nothing to do, so no reconnect

    def test_switches(s):
        g = s.m.ChargeLimit(); s.assertEqual((g.get(), g.end), (False, 80)); g.set(True); s.assertTrue(g.get()); g.reset(); s.assertFalse(g.get())
        k = s.m.KeyboardLight(); k.set(2); s.assertEqual(k.get(), 2)
        b = s.m.Bluetooth(); b.set(False); s.assertFalse(b.get()); b.reset(); s.assertTrue(b.get())
        s.assertTrue(s.m.can("SuspendThenHibernate")); s.assertFalse(s.m.can("Fly"))


if __name__ == "__main__":
    unittest.main()
