#!/bin/sh
# Checks the installed package with a real systemd: does the energy reader work without root, does the user service start?
# Changes the system, so only run it on a throwaway machine. The counters are replaced by stand-in files.
set -eu
# Two sleep messages like those of systemd-sleep, for the timeline
note() { printf 'MESSAGE_ID=%s\nMESSAGE=%s\n' "$1" "$2" | sudo logger --journald; }
note 6bbd95ee977941e497c48be27c254128 "Performing sleep operation 'suspend'..."
zones=/opt/powermeter-test
for z in 0 0:0; do
    sudo mkdir -p "$zones/intel-rapl:$z"
    echo 262143328850 | sudo tee "$zones/intel-rapl:$z/max_energy_range_uj" > /dev/null
    echo 1000000 | sudo tee "$zones/intel-rapl:$z/energy_uj" > /dev/null
    sudo chmod 400 "$zones/intel-rapl:$z/energy_uj"      # readable only by root, like the real ones
done
echo package-0 | sudo tee "$zones/intel-rapl:0/name" > /dev/null
echo dram | sudo tee "$zones/intel-rapl:0:0/name" > /dev/null
sudo mkdir -p /etc/systemd/system/powermeter-energy.service.d
{
    echo "[Service]"
    echo "Environment=POWERMETER_ZONES=$zones/intel-rapl:"
    echo "OpenFile="
    sed -n "s#^OpenFile=/sys/class/powercap#OpenFile=$zones#p" /usr/lib/systemd/system/powermeter-energy.service
} | sudo tee /etc/systemd/system/powermeter-energy.service.d/test.conf
sudo systemctl daemon-reload
sudo systemctl restart powermeter-energy.service
sleep 3
echo 9000000 | sudo tee "$zones/intel-rapl:0/energy_uj" > /dev/null
sleep 3
systemctl status --no-pager powermeter-energy.service || true
ls -ld /run/powermeter/ /run/powermeter/energy.json
cat /run/powermeter/energy.json; echo
python3 -c 'import json; j = json.load(open("/run/powermeter/energy.json"))["joule"]; assert j == {"package-0": 8.0, "dram": 0.0}, j'
pid=$(systemctl show -P MainPID powermeter-energy.service)
sudo grep -E '^(Uid|CapEff|CapBnd|NoNewPrivs|Seccomp):' "/proc/$pid/status"
test "$(sudo awk '/^Uid:/ {print $2}' "/proc/$pid/status")" -ne 0
sudo grep -qE '^CapEff:\s0+$' "/proc/$pid/status"

sudo loginctl enable-linger "$(id -un)"
XDG_RUNTIME_DIR=/run/user/$(id -u); export XDG_RUNTIME_DIR
sleep 5
systemctl --user is-enabled powermeter.service
sleep 1
note 8811e6df2a8e40f58a94cea26f8ebf14 "System returned from sleep operation 'suspend'."
sleep 1
systemctl --user restart powermeter.service
sleep 3
systemctl --user status --no-pager powermeter.service
test "$(stat -c %a "$HOME/.local/state/powermeter")" = 700
test "$(stat -c %a "$HOME/.local/state/powermeter/verbrauch.db")" = 600
python3 -c 'import json, os; s = json.load(open(os.environ["XDG_RUNTIME_DIR"] + "/powermeter/status.json")); print(s)'
python3 - <<'EOF'
import os, sqlite3
rows = sqlite3.connect(os.path.expanduser("~/.local/state/powermeter/verbrauch.db")).execute("SELECT ts, until, kind FROM sleep").fetchall()
print(rows)
assert any(kind == "suspend" and 10 <= until - ts < 60 for ts, until, kind in rows)
EOF
# Settings per power source: this machine has no battery, so the service has to apply what is stored for "ac".
# The user has no desktop session here, where polkit would allow the change without asking, so a rule stands in for it.
echo "polkit.addRule(function(a, s) { if (a.id == 'org.freedesktop.UPower.PowerProfiles.switch-profile' && s.user == '$(id -un)') return polkit.Result.YES; });" |
    sudo tee /etc/polkit-1/rules.d/49-powermeter-test.rules
sudo systemctl restart polkit
profile() { busctl get-property org.freedesktop.UPower.PowerProfiles /org/freedesktop/UPower/PowerProfiles org.freedesktop.UPower.PowerProfiles ActiveProfile; }
profile
mkdir -p "$HOME/.config/powermeter"
echo '{"bat": {"profil": "balanced"}, "ac": {"profil": "power-saver"}}' > "$HOME/.config/powermeter/einstellungen.json"
systemctl --user stop powermeter.service
python3 -c 'import os, sqlite3; d = sqlite3.connect(os.path.expanduser("~/.local/state/powermeter/verbrauch.db")); print(d.execute("SELECT value FROM meta WHERE key = ?", ("quelle",)).fetchall()); d.execute("DELETE FROM meta WHERE key = ?", ("quelle",)); d.commit()'
systemctl --user start powermeter.service
sleep 5
profile | grep power-saver
echo "Everything works."
