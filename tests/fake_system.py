"""Stand-in for the system services behind the settings: fake_system.py DIRECTORY (run inside dbus-run-session).

Offers power-profiles-daemon, logind, UPower and NetworkManager on the bus it finds, with their real names and interfaces.
Writes every change to DIRECTORY/calls. The files below DIRECTORY/sys replace /sys."""
import json, os, sys
import gi
from gi.repository import Gio, GLib

R = sys.argv[1]
XML = """<node>
<interface name="org.freedesktop.UPower.PowerProfiles"><property name="ActiveProfile" type="s" access="readwrite"/><property name="Profiles" type="aa{sv}" access="read"/></interface>
<interface name="org.freedesktop.login1.Session"><method name="SetBrightness"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="u" direction="in"/></method></interface>
<interface name="org.freedesktop.login1.Manager"><method name="CanSuspend"><arg type="s" direction="out"/></method><method name="CanHibernate"><arg type="s" direction="out"/></method>
<method name="CanSuspendThenHibernate"><arg type="s" direction="out"/></method></interface>
<interface name="org.freedesktop.UPower"><method name="EnumerateDevices"><arg type="ao" direction="out"/></method></interface>
<interface name="org.freedesktop.UPower.Device"><method name="EnableChargeThreshold"><arg type="b" direction="in"/></method><property name="Type" type="u" access="read"/>
<property name="ChargeThresholdSupported" type="b" access="read"/><property name="ChargeThresholdEnabled" type="b" access="read"/><property name="ChargeEndThreshold" type="u" access="read"/></interface>
<interface name="org.freedesktop.NetworkManager"><method name="GetDeviceByIpIface"><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
<method name="ActivateConnection"><arg type="o" direction="in"/><arg type="o" direction="in"/><arg type="o" direction="in"/><arg type="o" direction="out"/></method></interface>
<interface name="org.freedesktop.NetworkManager.Device"><property name="ActiveConnection" type="o" access="read"/></interface>
<interface name="org.freedesktop.NetworkManager.Connection.Active"><property name="Connection" type="o" access="read"/></interface>
<interface name="org.freedesktop.NetworkManager.Settings.Connection"><method name="GetSettings"><arg type="a{sa{sv}}" direction="out"/></method><method name="Update"><arg type="a{sa{sv}}" direction="in"/></method></interface>
</node>"""
V = GLib.Variant
S = {"profile": "balanced", "limit": False, "net": {"connection": {"id": V("s", "Test"), "timestamp": V("t", 5)}, "802-11-wireless": {"ssid": V("ay", b"Test"), "mtu": V("u", 0)}}}
NM = "/org/freedesktop/NetworkManager"


def log(*what):
    with open(R + "/calls", "a") as f:
        f.write(json.dumps(what) + "\n")


def call(_c, _s, path, iface, name, args, inv):
    a, out = args.unpack(), None
    if name == "SetBrightness":
        log(name, *a)
        with open(f"{R}/sys/class/{a[0]}/{a[1]}/brightness", "w") as f:
            f.write(str(a[2]))
    elif name.startswith("Can"):
        out = V("(s)", ("yes",))
    elif name == "EnumerateDevices":
        out = V("(ao)", (["/org/freedesktop/UPower/devices/battery_BAT0"],))
    elif name == "EnableChargeThreshold":
        log(name, *a)
        S["limit"] = a[0]
    elif name == "GetDeviceByIpIface":
        out = V("(o)", (NM + "/Devices/2",))
    elif name == "ActivateConnection":
        log(name, *a)
        out = V("(o)", (NM + "/ActiveConnection/2",))
    elif name == "GetSettings":
        out = V("(a{sa{sv}})", (S["net"],))
    elif name == "Update":
        pairs = lambda v: [(e.get_child_value(0).get_string(), e.get_child_value(1)) for e in (v.get_child_value(i) for i in range(v.n_children()))]
        S["net"] = {n: {k: x.get_variant() for k, x in pairs(p)} for n, p in pairs(args.get_child_value(0))}
        log(name, {n: {k: [x.get_type_string(), x.unpack()] for k, x in p.items()} for n, p in S["net"].items()})
    inv.return_value(out)


def get(_c, _s, path, iface, name):
    return {"ActiveProfile": V("s", S["profile"]), "Profiles": V("aa{sv}", [{"Profile": V("s", p)} for p in ("power-saver", "balanced", "performance")]), "Type": V("u", 2),
            "ChargeThresholdSupported": V("b", True), "ChargeThresholdEnabled": V("b", S["limit"]), "ChargeEndThreshold": V("u", 80),
            "ActiveConnection": V("o", NM + "/ActiveConnection/1"), "Connection": V("o", NM + "/Settings/7")}[name]


def put(_c, _s, path, iface, name, value):
    log(name, value.unpack())
    S["profile"] = value.unpack()
    return True


bus, node = Gio.bus_get_sync(Gio.BusType.SESSION), Gio.DBusNodeInfo.new_for_xml(XML)
for path, iface in (("/org/freedesktop/UPower/PowerProfiles", "org.freedesktop.UPower.PowerProfiles"), ("/org/freedesktop/login1/session/auto", "org.freedesktop.login1.Session"),
                    ("/org/freedesktop/login1", "org.freedesktop.login1.Manager"), ("/org/freedesktop/UPower", "org.freedesktop.UPower"),
                    ("/org/freedesktop/UPower/devices/battery_BAT0", "org.freedesktop.UPower.Device"), (NM, "org.freedesktop.NetworkManager"),
                    (NM + "/Devices/2", "org.freedesktop.NetworkManager.Device"), (NM + "/ActiveConnection/1", "org.freedesktop.NetworkManager.Connection.Active"),
                    (NM + "/Settings/7", "org.freedesktop.NetworkManager.Settings.Connection")):
    bus.register_object(path, node.lookup_interface(iface), call, get, put)
for n in ("org.freedesktop.UPower.PowerProfiles", "org.freedesktop.login1", "org.freedesktop.UPower", "org.freedesktop.NetworkManager"):
    Gio.bus_own_name_on_connection(bus, n, Gio.BusNameOwnerFlags.NONE, None, None)
GLib.timeout_add(100, lambda: open(R + "/ready", "w").close())
GLib.MainLoop().run()
