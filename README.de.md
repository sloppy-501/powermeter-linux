<p align="center">
  <img src="docs/icon.svg" width="88" alt="">
</p>

<h1 align="center">Powermeter</h1>

<p align="center">
  Zeigt, welche App und welches Bauteil den Akku deines Linux-Laptops leert.
</p>

<p align="center">
  <a href="README.md">English</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/main-dark.png">
  <img src="docs/main.png" alt="Fenster von Powermeter: links Apps, rechts Hardware, dazwischen Bänder für die Energie">
</picture>

Auf dem Handy sieht man seit Jahren, welche App wie viel Akku verbraucht. Powermeter zeigt das für Linux-Laptops, und dazu, in welches Bauteil die Energie geflossen ist. Links stehen die Apps, rechts die Hardware. Je breiter ein Band, desto höher der Verbrauch.

> [!NOTE]
> **Wie diese App entstanden ist:** Powermeter wurde vollständig von einer KI (Claude) geschrieben, nach meinen Ideen und Rückmeldungen. Ich habe den Quellcode nicht selbst geprüft. Bisher läuft die App auf meinem Laptop überraschend gut, die Nutzung erfolgt aber auf eigene Gefahr. Kein Code der App läuft als root, siehe [Datenschutz und Sicherheit](#datenschutz-und-sicherheit). Code-Reviews, Fehlermeldungen und Verbesserungen sind sehr willkommen.

## Funktionen

- **Apps und Hardware in einem Bild.** Ein Klick auf App, Bauteil oder Balken zeigt nur diesen Teil.
- **Watt, Wattstunden oder Anteile.** Die mittlere Leistung in Watt macht verschiedene Zeiträume vergleichbar.
- **Mehrere Zeiträume.** Letzte 5 Minuten, letzte Stunde, seit Vollladung, 7 Tage oder ein beliebiger Zeitraum der letzten 90 Tage.
- **Akkuverlust im Schlaf.** Eine Zeitleiste zeigt den Akkustand mit allen Standby- und Ruhezustand-Phasen und was jede davon gekostet hat.
- **Energieeinstellungen direkt am Bauteil.** Der Schraubenschlüssel neben einem Bauteil öffnet seine Einstellungen, und der Dialog zeigt, was eine Änderung bringt: Energieprofil, Helligkeit, Bildschirm aus, WLAN-Energiesparen, Tastaturlicht, Bluetooth, Verhalten beim Zuklappen, Ruhezustand und Ladegrenze. Energieprofil und Helligkeit können auf Akku und am Netz verschieden sein.
- **Restlaufzeit** nach dem tatsächlichen Verbrauch.
- **Messreihe.** Bildschirm, WLAN, SSD, Webcam und andere Teile haben keinen Stromsensor. Powermeter schaltet sie aus und ein und misst den Unterschied.
- **Nachvollziehbare Zahlen.** Das Info-Fenster erklärt, woher jeder Wert kommt und wie genau er ist.
- **Zwei Tage vergleichen** oder den Verlauf als CSV-Tabelle speichern.
- **Hell und dunkel**, auf Deutsch und Englisch.

Alle Bildschirmfotos zeigen Beispieldaten.

## Installation

Lade die `.deb`-Datei der [neuesten Version](https://github.com/sloppy-501/powermeter-linux/releases/latest) herunter und installiere sie:

```sh
sudo apt install ./powermeter_*_all.deb
```

Zieh das Netzteil ab und öffne **Powermeter** im Menü. Nach etwa einer Minute erscheinen die ersten Werte.

Genauer wird es, wenn du einmal **Optionen → Bauteile einmessen** ausführst. Das dauert etwa eine halbe Stunde im Akkubetrieb, lass den Laptop dabei in Ruhe.

`sudo apt purge powermeter` entfernt die App. Verlauf und Messwerte liegen in deinem persönlichen Ordner und bleiben dort. So löschst du auch sie:

```sh
rm -r ~/.local/state/powermeter ~/.config/powermeter
```

## Voraussetzungen

- Debian-basierte Distribution mit systemd ab 253, zum Beispiel Ubuntu 24.04, Linux Mint 22 oder Debian 13, und GTK 3
- Laptop, dessen Akku Leistung oder Strom meldet
- Intel-Prozessor mit RAPL-Energiezählern, AMD ist ungetestet
- Cinnamon für das Einmessen des Bildschirms und für die Einstellungen zu Bildschirm aus, Zuklappen und Schlaf

Bisher lief Powermeter nur auf einem Laptop: einem Dell XPS 15 9560 mit Linux Mint 27 und Cinnamon unter Wayland. [Rückmeldungen](https://github.com/sloppy-501/powermeter-linux/issues/new/choose) von anderen Geräten sind sehr willkommen.

## Datenschutz und Sicherheit

- **Nach der Installation läuft kein Code dieser App als root.** Fenster und Messdienst laufen mit den Rechten deines Benutzerkontos.
- Die Energiezähler des Prozessors darf nur root lesen. Deshalb öffnet systemd diese Dateien nur zum Lesen und reicht sie an ein [kleines Programm](package/usr/lib/powermeter/energy.py) weiter, das als Wegwerf-Benutzer ohne besondere Rechte und ohne Netzwerkzugang läuft.
- Dieses Programm gibt die Zählerstände alle zwei Sekunden weiter, lesbar für alle Benutzer des Laptops. Viel schnellere Messungen [könnten Geheimnisse verraten](https://platypusattack.com/), deshalb schützt Linux die Zähler überhaupt.
- Der Verlauf bleibt 90 Tage auf dem Laptop, in deinem persönlichen Ordner, den andere Benutzerkonten nicht lesen können.
- Auch das Ändern von Einstellungen braucht kein Passwort und keine besonderen Rechte. Die App fragt die Dienste des Systems und den Desktop, die das der Person am Laptop ohnehin erlauben.
- Es wird nichts verschickt. Nur die WLAN-Messung nutzt das Netz: Sie schickt leere Pakete an den eigenen Router.

Wie die Zahlen entstehen und wie das Projekt aufgebaut ist, steht in der [englischen README](README.md#how-it-works).

## Lizenz

[GPL-3.0-or-later](LICENSE)
