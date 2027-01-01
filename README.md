<p align="center">
  <img src="docs/icon.svg" width="88" alt="">
</p>

<h1 align="center">Powermeter</h1>

<p align="center">
  See which app and which component drains your Linux laptop's battery.
</p>

<p align="center">
  <a href="https://github.com/sloppy-501/powermeter-linux/actions/workflows/ci.yml"><img src="https://github.com/sloppy-501/powermeter-linux/actions/workflows/ci.yml/badge.svg" alt="Tests"></a>
  <a href="https://github.com/sloppy-501/powermeter-linux/releases/latest"><img src="https://img.shields.io/github/v/release/sloppy-501/powermeter-linux" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-GPL--3.0--or--later-blue" alt="License: GPL-3.0-or-later"></a>
</p>

<p align="center">
  <a href="README.de.md">Deutsch</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/main-dark.png">
  <img src="docs/main.png" alt="Powermeter window: apps on the left, hardware on the right, connected by bands that show how much energy each app used in each component">
</picture>

Phones have shown battery usage per app for years. Powermeter does the same for Linux laptops, and also shows which part of the hardware the energy went into. Apps are on the left, hardware is on the right, and the width of each band shows how much each app used in each component.

> [!NOTE]
> **How this app was made:** Powermeter was written entirely by AI (Claude), based on my ideas and feedback. I have not reviewed the source code myself. So far it works surprisingly well on my laptop, but please use it at your own risk. None of its code runs as root, see [Privacy and security](#privacy-and-security). Code reviews, bug reports and improvements are very welcome.

## Features

- **Apps and hardware in one picture.** Click an app, a component or a bar to see only that part.
- **Watts, watt-hours or shares.** Average power in watts makes different periods comparable.
- **Several periods.** Last 5 minutes, last hour, since full charge, 7 days, or any range from the past 90 days.
- **Battery loss while asleep.** A timeline shows the battery level with every standby and hibernation phase, and how much each of them cost.
- **Power settings where you need them.** The wrench next to a component opens its settings, and the dialog shows what a change saves. See [Settings](#settings).
- **Remaining runtime** based on what the laptop has actually been using.
- **Calibration.** Display, Wi-Fi, SSD, webcam and other parts have no power sensor. Powermeter switches them off and on and measures the difference.
- **Transparent numbers.** The info window explains where each value comes from and how accurate it is.
- **Compare two days** or export the history as a CSV table.
- **Light and dark**, in English and German.

<table>
  <tr>
    <td width="50%"><img src="docs/info.png" alt="Info window with the source of each value and the calibration results"></td>
    <td width="50%"><img src="docs/compare.png" alt="Two days compared by app and by component"></td>
  </tr>
  <tr>
    <td>Where each number comes from, and the calibration results</td>
    <td>Two days side by side</td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/settings-display.png" alt="Display settings with brightness, dimming and timeout, and the watts saved by the change"></td>
    <td width="50%"><img src="docs/settings-sleep.png" alt="Battery and sleep settings with lid action, idle time, standby and charge limit"></td>
  </tr>
  <tr>
    <td>Settings of a component, with the effect of the change</td>
    <td>What happens when the lid closes, and what a night costs</td>
  </tr>
</table>

<sub>All screenshots show sample data.</sub>

## Install

Download the `.deb` from the [latest release](https://github.com/sloppy-501/powermeter-linux/releases/latest) and install it:

```sh
sudo apt install ./powermeter_*_all.deb
```

Unplug the charger and open **Powermeter** from the menu. The first values appear after about a minute.

For better numbers, run **Options → Calibrate components** once. It takes about half an hour on battery, during which you should leave the laptop alone.

To remove the app, run `sudo apt purge powermeter`. The history and the calibration are in your home folder and stay there. To delete them as well:

```sh
rm -r ~/.local/state/powermeter ~/.config/powermeter
```

## Requirements

| | |
|---|---|
| **System** | Debian-based distribution with systemd 253 or later, for example Ubuntu 24.04, Linux Mint 22 or Debian 13, and GTK 3 |
| **Laptop** | A battery that reports its power or current |
| **Processor** | Intel with RAPL energy counters. AMD is untested. |
| **Display calibration** | Cinnamon, because the app switches the screen off through its window manager |
| **Display timeout and sleep settings** | Cinnamon, because they are settings of this desktop. The others work without it. |

So far, Powermeter has only been used on one laptop: a Dell XPS 15 9560 with Linux Mint 27 and Cinnamon on Wayland. Reports from other devices are very welcome, please [open an issue](https://github.com/sloppy-501/powermeter-linux/issues/new/choose).

## How it works

The battery reports the total power. Powermeter divides this total between components and apps, so the parts always add up to what the battery delivered.

| Component | Source |
|---|---|
| Processor, graphics, memory | Energy counters in the processor (RAPL), divided between apps by CPU and GPU time |
| Display, Wi-Fi, SSD, other devices | Calibrated on your laptop, or estimated until then |
| Other | The remainder, such as chipset, fans and conversion losses |

**Base usage** is what the laptop needs without any open programs. It mostly consists of the display and belongs to no app.

The measuring service sees disk and graphics activity only for your own programs. Disk activity that none of them caused counts as **system services**.

The values per app are estimates. No laptop has a power sensor for each program.

### Standby and hibernation

The timeline compares the battery level before and after each sleep phase. The phases come from the system journal. With suspend-then-hibernate, the level at the moment of the change is usually unknown. The loss of the two parts is then estimated and marked with ≈, only their sum is measured.

On the first start, the past week is filled in from the history of UPower, if there is one. Reading the journal requires membership in the group `adm` or `systemd-journal`, which the first user account usually has. Without it, the timeline shows when the laptop slept, but not how.

## Privacy and security

- **Once installed, no code of this app runs as root.** The window and the measuring service run with the rights of your user account.
- Only root may read the energy counters of the processor. systemd therefore opens these files read-only and hands them to a [small program](package/usr/lib/powermeter/energy.py), which runs as an unprivileged throwaway user without network access.
- That program publishes the counters every two seconds, readable for all users of the laptop. Much faster readings [could reveal secrets](https://platypusattack.com/), which is why Linux restricts the counters in the first place.
- The history stays on your laptop for 90 days, in your home folder, where other user accounts cannot read it.
- Changing settings needs no password and no extra rights either. The app asks the services of the system (logind, power-profiles-daemon, NetworkManager, UPower) and the desktop, which allow these changes to the person at the laptop anyway.
- Nothing is sent to anyone. Only the Wi-Fi calibration uses the network: it sends empty packets to your own router.

## Settings

Click the wrench next to a component, or in the sleep section. Changes apply immediately. **Undo** brings back what was set when the dialog opened, **Default** what the system presets.

| Component | Settings |
|---|---|
| Processor | Power profile \* |
| Display | Brightness \*, dim when inactive \*, turn off after \* |
| Wi-Fi and SSD | Wi-Fi power saving of the connected network |
| Other devices | Keyboard light, Bluetooth |
| Battery and sleep | Lid action \*, sleep when inactive \*, standby only or hibernate later, charge limit |

\* separately for battery and mains. Linux has only one power profile and one brightness, so Powermeter remembers both values and the measuring service switches them when you plug the charger in or out. As long as both are the same, it changes nothing.

Only what your laptop supports is shown. Settings that would need root rights, such as limiting the clock speed, are left out.

### Measuring

The defaults suit most cases. Interval and initial estimates are in `/etc/powermeter.conf`. Restart the service after a change:

```sh
systemctl --user restart powermeter
```

## Development

```sh
make test   # run the tests
make demo   # open the window with sample data, without service or battery
make deb    # build the package in dist/
```

| Path | Content |
|---|---|
| `package/usr/lib/powermeter/collector.py` | Measuring service |
| `package/usr/lib/powermeter/energy.py` | Passes on the energy counters of the processor |
| `package/usr/lib/powermeter/timeline.py` | Sleep phases from the system journal |
| `package/usr/lib/powermeter/apps.py` | Assigns processes to apps |
| `package/usr/lib/powermeter/gui.py` | Window |
| `package/usr/lib/powermeter/panel.py`, `settings.py` | Power settings: dialogs and access to the system |
| `package/usr/lib/powermeter/model.py` | Reads and summarises the history |
| `package/usr/lib/powermeter/measure.py`, `devices.py`, `loads.py` | Calibration |
| `package/usr/lib/powermeter/i18n.py` | Translations |
| `packaging/` | Debian package files |

Code comments are in German. Contributions in English or German are welcome.

## License

[GPL-3.0-or-later](LICENSE)
