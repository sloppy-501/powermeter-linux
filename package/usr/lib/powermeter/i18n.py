# SPDX-License-Identifier: GPL-3.0-or-later
"""Deutsch bei deutscher Anmeldesprache, sonst Englisch. Die deutschen Texte im Code sind die Schluessel."""
import os


def language():
    for key in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        v = os.environ.get(key)
        if v:
            return v.split(":")[0]
    return "C"


GERMAN = language().lower().startswith("de")

EN = {
    # Einstellungen
    "{name} einstellen": "{name} settings", "Akku und Schlaf": "Battery and sleep", "Auf Akku": "On battery", "Auf Akku und am Netz gleich:": "Same on battery and plugged in:",
    "Standard": "Default", "So, wie das System es vorgibt": "As preset by the system", "Rückgängig": "Undo", "jetzt {w}": "now {w}", "Nie": "Never",
    "In der letzten halben Minute: {was}": "In the last half minute: {was}",
    "Energieprofil": "Power profile", "Sparsam": "Power saver", "Ausgewogen": "Balanced",
    "Der Laptop bleibt kühler, große Aufgaben dauern länger.": "The laptop stays cooler, heavy tasks take longer.",
    "Volle Leistung nur dann, wenn sie gebraucht wird.": "Full speed only when it is needed.",
    "Am schnellsten, aber mit mehr Verbrauch, Wärme und Lüfter.": "Fastest, but with more power usage, heat and fan noise.",
    "WLAN-Energiesparen": "Wi-Fi power saving",
    "Kann Verbindungen im Heimnetz träger machen, zum Beispiel zu einem NAS. Gilt für das verbundene WLAN. Beim Umschalten ist es ein paar Sekunden weg.":
        "Can make connections in your home network slower to respond, for example to a NAS. Applies to the connected Wi-Fi, which drops for a few seconds when you switch this.",
    "Aus": "Off", "Schwach": "Dim", "Hell": "Bright", "Helligkeit": "Brightness", "Bei Untätigkeit abdunkeln": "Dim when inactive", "Bildschirm aus nach": "Turn display off after",
    "Beim Zuklappen": "When closing the lid", "Nichts": "Nothing", "Sperren": "Lock", "Ausschalten": "Shut down", "Fragen": "Ask",
    "Läuft zugeklappt weiter, kann in der Tasche heiß werden.": "Keeps running with the lid closed and can get hot in a bag.",
    "Sofort wieder da, verbraucht aber die ganze Zeit etwas.": "Ready again at once, but uses some power all the time.",
    "Braucht fast nichts, das Aufwachen dauert länger.": "Uses almost nothing, but takes longer to wake up.",
    "Nicht gespeicherte Arbeit geht verloren.": "Unsaved work is lost.",
    "Ohne Eingabe schlafen nach": "Sleep when inactive for", "Im Standby": "During standby", "Nur Standby": "Standby only", "Später Ruhezustand": "Hibernate later", "Hybrid": "Hybrid",
    "Der Laptop bleibt im Standby, bis du ihn aufweckst.": "The laptop stays in standby until you wake it.",
    "Nach einer Weile im Standby folgt der Ruhezustand.": "After a while in standby, the laptop hibernates.",
    "Standby, der Stand liegt zusätzlich auf der SSD.": "Standby, with a copy of the session on the SSD.",
    "Nur bis {p} % laden": "Charge to {p} % only", "Schont den Akku, wenn der Laptop oft am Netz hängt.": "Protects the battery if the laptop is often plugged in.",
    "Änderungen wirken sofort.": "Changes apply immediately.", "Die Änderung wirkt sofort.": "The change applies immediately.",
    "Messen lässt sich die Wirkung nur auf Akku.": "The effect can only be measured on battery.",
    "Gilt, sobald das Netzteil steckt.": "Applies once the charger is connected.", "Gilt, sobald der Laptop auf Akku läuft.": "Applies once the laptop runs on battery.",
    "Das hat nicht geklappt.": "That did not work.", "Das System hat die Änderung abgelehnt.": "The system refused the change.",
    "Wirkung wird gemessen …": "Measuring the effect …", "Je eine Minute gemessen. Es zählt mit, was gerade läuft.": "Measured for one minute each. Whatever is running counts too.",
    "Das WLAN verbindet sich kurz neu.": "The Wi-Fi is reconnecting.", "Spart {w}": "Saves {w}", "Braucht {w} mehr": "Uses {w} more",
    "Kaum Einfluss auf die Laufzeit.": "Hardly any effect on the runtime.",
    "Der Akku hält etwa {t} länger.": "The battery lasts about {t} longer.", "Der Akku hält etwa {t} kürzer.": "The battery lasts about {t} less.",
    "Zugeklappt verbraucht der Laptop weiter Strom.": "The laptop keeps using power with the lid closed.",
    "8 Stunden Schlaf kosten {p} Akku.": "8 hours of sleep cost {p} of battery.", "Berechnet aus deinen letzten Schlafphasen.": "Calculated from your recent sleep phases.",
    "Vorher {p}, berechnet aus deinen letzten Schlafphasen.": "Before {p}, calculated from your recent sleep phases.",
    # Fenster
    "Letzte 24 Stunden": "Last 24 hours", "Standby": "Standby", "Ruhezustand": "Hibernation", "Schlafmodus": "Sleep", "Ausgeschaltet": "Switched off",
    "Am Netz": "Plugged in", "kein Verlust": "no loss", "Akkustand und Schlafphasen": "Battery level and sleep",
    "Im Schlaf {p} % Akku verloren": "Lost {p} % of battery while asleep", "Im Schlaf kein Akku verloren": "No battery lost while asleep",
    "In diesem Zeitraum hat der Laptop nicht geschlafen.": "The laptop did not sleep during this period.",
    "{n} Schlafphasen, zusammen {t}": "Asleep {n} times, {t} in total", "Alle {n} anzeigen": "Show all {n}", "Weniger anzeigen": "Show fewer",
    "Schlafphasen": "Sleep phases", "Verglichen wird der Akkustand vor und nach dem Schlaf. Beim Wechsel vom Standby in den Ruhezustand ist er meist unbekannt. Dann ist nur die Summe gemessen und die Aufteilung mit ≈ geschätzt.":
        "The battery level before and after sleeping is compared. When standby changes to hibernation, the level is usually unknown. Then only the sum is measured, and the split is estimated and marked with ≈.",
    "am Netz": "plugged in", ", am Netz": ", plugged in", ", davon {n} am Netz": ", {n} of them plugged in",
    "Im Schlaf etwa {p} % Akku verloren": "Lost about {p} % of battery while asleep", "Im Schlaf kaum Akku verloren": "Hardly any battery lost while asleep",
    "Akkustand nicht aufgezeichnet": "Battery level not recorded", "Dauer": "Duration", "Verlust": "Loss", "Leistung": "Power", "Voller Akku hielte": "Full battery would last", "{n} Tage": "{n} days",
    "Stromverbrauch": "Power Usage", "Letzte 5 Minuten": "Last 5 minutes", "Letzte Stunde": "Last hour",
    "Seit Vollladung": "Since full charge", "7 Tage": "7 days", "Anteil": "Share", "geschätzt": "estimated",
    "Prozessor": "Processor", "Grafik (Intel)": "Graphics (Intel)", "Arbeitsspeicher": "Memory",
    "WLAN und SSD": "Wi-Fi and SSD", "Bildschirm": "Display", "Übriges": "Other", "Weitere Geräte": "Other devices",
    "gemessen": "measured", "berechneter Rest": "calculated remainder", "Tastaturlicht, Funk, Ton": "Keyboard light, radio, sound",
    "eingemessen": "calibrated", "nicht eingemessen": "not calibrated", "kein Messwert": "no reading",
    "Ohne App": "Base usage", "Systemdienste": "System services", "Weitere Apps": "Other apps",
    "keiner App zuzuordnen": "belongs to no app",
    "nicht auf Akku": "not on battery", "höchster Tag": "highest day", "höchster Balken": "highest bar", "jetzt {w} W, {note}": "now {w} W, {note}",
    "Verbrauch in Wattstunden, je Tag": "Energy in watt-hours, per day", "Leistung in Watt, je {step}": "Power in watts, per {step}",
    "10 Sekunden": "10 seconds", "{n} Minuten": "{n} minutes", "Stunde": "hour", "{n} Stunden": "{n} hours", "Tag": "day",
    "Der Messdienst hat noch nichts gespeichert.": "The measuring service has not stored anything yet.",
    "Noch keine Daten": "No data yet",
    "Gemessen wird nur im Akkubetrieb. Zieh das Netzteil ab, nach etwa einer Minute erscheinen die ersten Werte.":
        "Measuring only happens on battery. Unplug the charger and the first values appear after about a minute.",
    "Es wurde kein Akku gefunden.": "No battery was found.",
    "{p} vom Gesamtverbrauch, größter Posten: {name} ({q})": "{p} of total usage, largest item: {name} ({q})",
    "{p} vom Gesamtverbrauch, größter Anteil: {name} ({q})": "{p} of total usage, largest share: {name} ({q})",
    "{name} zieht am meisten Strom": "{name} uses the most power",
    "App, Hardware oder Balken anklicken, um nur diesen Teil zu sehen.": "Click an app, a component or a bar to see only that part.",
    "Nur {t}. Balken noch einmal anklicken für den ganzen Zeitraum.": "Only {t}. Click the bar again for the whole period.",
    "Optionen": "Options",
    # Verlauf und Ergebnis
    "Verlauf auswerten …": "Analyze history …", "Verlauf auswerten": "Analyze history", "Info …": "Info …",
    "Ergebnis der Messreihe": "Calibration results", "Ergebnis kopieren": "Copy results", "Kopiert": "Copied", "Messreihe vom {t}": "Calibration from {t}",
    "± und der blaue Strich zeigen, wie weit der Wert durch Schwankungen während der Messung danebenliegen kann.":
        "± and the blue line show how far off the value may be because of fluctuations during measuring.",
    "Der Prozessor brauchte dabei {a} bis {b}, das ist herausgerechnet.": "The processor used {a} to {b} meanwhile, which has been removed.",
    "volle Helligkeit": "full brightness", "halbe Helligkeit": "half brightness", "ganz dunkel": "minimum", "eingeschaltet": "switched on",
    "ohne Datenverkehr": "no traffic", "zusätzlich bei {mb} MB/s": "extra at {mb} MB/s", "zusätzlich bei voller Arbeit": "extra under full load",
    "So entstehen die Zahlen": "Where the numbers come from",
    "Der Akku meldet den Gesamtverbrauch. Die App teilt ihn auf Bauteile und Apps auf, die Summe stimmt deshalb immer.":
        "The battery reports the total usage. The app divides it between components and apps, so the sum is always right.",
    "Bauteile": "Components", "Annahmen": "Assumptions",
    "Energiezähler im Prozessor. Davon gelten zurzeit {w} als Leerlauf, der Rest wird nach Rechenzeit auf die Apps verteilt.":
        "Energy counter in the processor. Currently {w} counts as idle, the rest is divided between apps by CPU time.",
    "Eigener Energiezähler, verteilt nach der Zeit, die jede App die Grafik nutzt.": "Its own energy counter, divided by the time each app uses the graphics unit.",
    "Eigener Energiezähler. Der Anteil je App ist eine Näherung über die Rechenzeit.": "Its own energy counter. The share per app is approximated by CPU time.",
    "WLAN {a} im Leerlauf und {b} J je MB, SSD {c} im Leerlauf (Annahme) und {d} bei voller Arbeit. SSD-Zugriffe zählen zur App, WLAN-Verkehr lässt sich keiner App zuordnen.":
        "Wi-Fi {a} when idle and {b} J per MB, SSD {c} when idle (assumed) and {d} under full load. SSD access counts towards the app, Wi-Fi traffic cannot be assigned to an app.",
    "Tastaturlicht, Bluetooth, Webcam und Ton zählen mit ihrem gemessenen Wert, solange sie eingeschaltet sind.":
        "Keyboard light, Bluetooth, webcam and sound count with their measured value while they are switched on.",
    "Grundlast {a}, bei voller Helligkeit {b}. Dazwischen rechnet die App mit der eingestellten Helligkeit.":
        "Base load {a}, {b} at full brightness. In between, the app uses the current brightness setting.",
    "Was der Akku liefert und keinem Bauteil zugeordnet werden kann, zum Beispiel Chipsatz und Lüfter.":
        "What the battery delivers and cannot be assigned to a component, such as chipset and fans.",
    "Verluste": "Losses", "Messung": "Measuring", "Verlauf": "History", "NVIDIA-Grafik": "NVIDIA graphics",
    "Auf Prozessor, Grafik und Arbeitsspeicher kommen {p} % für die Stromversorgung dazu (gemessen).":
        "Processor, graphics and memory get {p} % added for the power supply (measured).",
    "Verluste der Stromversorgung sind noch nicht gemessen und stecken in „Übriges“.": "Power supply losses have not been measured yet and are part of “Other”.",
    "Akkustand geteilt durch den mittleren Verbrauch der letzten 10 Minuten. Eine andere Helligkeit wirkt sofort.": "Battery charge divided by the average usage of the last 10 minutes. A brightness change counts immediately.",
    "Was der Laptop auch ohne offene Programme braucht: Bildschirm, WLAN, SSD im Leerlauf, weitere Geräte, Übriges und der Leerlauf des Prozessors (höchstens {w}). Das Betriebssystem selbst steht unter „Systemdienste“ und beim Namen des Desktops, zum Beispiel „Cinnamon“.":
        "What the laptop needs even without open programs: display, Wi-Fi, idle SSD, other devices, “Other” and the idle processor (at most {w}). The operating system itself is listed under “System services” and the name of the desktop, such as “Cinnamon”.",
    "Alle {n} Sekunden, nur im Akkubetrieb. Zeit im Standby zählt nicht mit.": "Every {n} seconds, only on battery. Time in standby is not counted.",
    "5-Minuten-Werte, 90 Tage lang, nur auf diesem Rechner und nur für dein Benutzerkonto lesbar.":
        "5-minute values for 90 days, only on this computer and readable only by your user account.",
    "Hat hier keinen lesbaren Zähler. Ist sie aktiv, steckt ihr Verbrauch in „Übriges“.": "Has no readable counter here. While active, its usage is part of “Other”.",
    "Beide Tage vergleichen": "Compare both days", "{a} und {b} im Vergleich": "{a} and {b} compared",
    "Mittlere Leistung in Watt, damit unterschiedlich lange Akkuzeiten vergleichbar sind.": "Average power in watts, so that different times on battery can be compared.",
    "{wh} Wh in {t} auf Akku": "{wh} Wh in {t} on battery",
    "Es gibt noch kein Ergebnis. Starte zuerst „Bauteile einmessen“.": "There is no result yet. Run “Calibrate components” first.",
    "Prozessor während der Messung: {a} bis {b} W, herausgerechnet": "Processor during measuring: {a} to {b} W, removed from the results",
    "Von": "From", "Bis": "To", "Anzeigen": "Show", "Als Tabelle speichern …": "Save as table …", "{n} Zeilen gespeichert.": "{n} rows saved.",
    "Gespeichert ist der Verlauf ab {t}, in Schritten von 5 Minuten und für 90 Tage. Tage mit Werten sind fett.":
        "History is stored from {t}, in steps of 5 minutes and for 90 days. Days with values are bold.",
    "Es ist noch kein Verlauf gespeichert.": "No history has been stored yet.", "In diesem Zeitraum gibt es keine Werte.": "There are no values in this period.",
    "„Von“ liegt nach „Bis“.": "“From” is after “To”.", "Zeit": "Time", "Bauteil": "Component",
    "verbraucht": "used", "im Schnitt": "on average", "auf Akku": "on battery", "Restlaufzeit": "time left",
    "Akku {p} %": "Battery {p} %", ", voll ca. {t}": ", full approx. {t}", "noch {t}": "{t} left", "am Netz": "plugged in",
    "NVIDIA-Grafik: im Ruhezustand": "NVIDIA graphics: suspended", "NVIDIA-Grafik: aktiv, zählt zu „Übriges“": "NVIDIA graphics: active, counted as “Other”",
    "Messdienst läuft nicht": "Measuring service is not running", "Aktualisiert sich von selbst": "Updates automatically",
    "Am Netz pausiert die Messung": "Measuring pauses while plugged in",
    # Messreihe
    "Bauteile einmessen …": "Calibrate components …", "Bauteile einmessen": "Calibrate components", "Schließen": "Close", "Starten": "Start",
    "Abbrechen": "Cancel", "Noch einmal messen": "Measure again", "Messreihe läuft": "Calibration running", "noch etwa {t}": "about {t} left",
    "Dein Tastaturlicht geht nach {t} Sekunden von selbst aus, das ist zu kurz zum Messen. Mit diesem Befehl im Terminal bleibt es 5 Minuten an, danach dieses Fenster neu öffnen:":
        "Your keyboard light switches itself off after {t} seconds, which is too short for measuring. This command in a terminal keeps it on for 5 minutes. Then reopen this window:",
    "Ohne den Befehl stimmt nur der Wert für das Tastaturlicht nicht.": "Without the command, only the keyboard light value will be wrong.",
    "Die App schaltet nacheinander Tastaturlicht, Bildschirm, WLAN, Bluetooth, SSD, Webcam und Ton an und aus und misst jedes Mal den Unterschied am Akku. Das dauert knapp 30 Minuten.":
        "The app switches the keyboard light, display, Wi-Fi, Bluetooth, SSD, webcam and sound on and off in turn and measures the difference at the battery each time. This takes just under 30 minutes.",
    "• Zieh das Netzteil ab, der Akku sollte über 40 % haben.": "• Unplug the charger. The battery should be above 40 %.",
    "• Schließ alle anderen Programme.": "• Close all other programs.",
    "• Drück direkt vor dem Start eine Taste und lass den Laptop dann in Ruhe.": "• Press a key right before starting, then leave the laptop alone.",
    "Zwischendurch wird der Bildschirm zweimal für eine halbe Minute schwarz, WLAN und Bluetooth sind zeitweise weg, und ein leiser Ton ist zu hören. Beim WLAN-Test gehen leere Datenpakete an deinen Router, nichts davon ins Internet. Am Ende stellt die App alles wieder so ein wie vorher.":
        "The screen goes black twice for half a minute, Wi-Fi and Bluetooth are off at times, and you will hear a quiet tone. The Wi-Fi test sends empty data packets to your router, none of them to the internet. At the end the app restores all settings.",
    "Der Laptop hängt noch am Netzteil. Zieh es ab, warte ein paar Sekunden und drück dann noch einmal auf Starten.":
        "The laptop is still plugged in. Unplug it, wait a few seconds and press Start again.",
    "Der Akku hat nur noch {p} %. Lade ihn zuerst auf mindestens 40 %.": "The battery is at only {p} %. Charge it to at least 40 % first.",
    "Der Messdienst läuft nicht. Ohne ihn lassen sich die Schwankungen des Prozessors nicht herausrechnen.":
        "The measuring service is not running. Without it, processor fluctuations cannot be removed from the result.",
    "Messreihe läuft: {name}": "Calibration running: {name}",
    "Bitte nichts anfassen, auch wenn der Bildschirm kurz schwarz wird.": "Please do not touch anything, even if the screen goes black briefly.",
    "Die Messreihe wurde beendet, bisherige Werte bleiben unverändert.": "The calibration was stopped, existing values stay unchanged.",
    "Ab jetzt rechnet die App mit diesen Werten.": "From now on the app uses these values.",
    "Das Ergebnis konnte nicht gespeichert werden: {e}": "The result could not be saved: {e}",
    "Fertig. Alles ist wieder eingestellt wie vorher.": "Done. All settings are back to what they were.",
    "Das Netzteil wurde angeschlossen. Gemessen werden kann nur im Akkubetrieb.": "The charger was connected. Measuring only works on battery.",
    "Der Akku ist zu leer für die Messreihe.": "The battery is too low for the calibration.",
    "Tastaturlicht": "Keyboard light", "Verluste der Stromversorgung": "Power supply losses", "WLAN": "Wi-Fi", "Lautsprecher": "Speakers",
    "Bluetooth": "Bluetooth", "SSD": "SSD", "Webcam": "Webcam",
    "ließ sich nicht schalten": "could not be switched", "hat nicht reagiert": "did not respond", "nicht fertig gemessen": "not measured completely",
    "zu klein zum Messen": "too small to measure", "nicht eindeutig messbar": "no clear result",
    "{p} % zusätzlich zu Prozessor, Grafik und Arbeitsspeicher": "{p} % on top of processor, graphics and memory",
    "{a} W ganz dunkel, {b} W bei halber und {c} W bei voller Helligkeit": "{a} W at minimum, {b} W at half and {c} W at full brightness",
    "{w} W bei voller Helligkeit": "{w} W at full brightness", "{w} W eingeschaltet": "{w} W switched on",
    "im Leerlauf zu klein zum Messen": "too small to measure when idle",
    ", {w} W mehr beim Senden mit {mb} MB/s": ", {w} W more when sending at {mb} MB/s", "{w} W mehr bei voller Arbeit": "{w} W more under full load",
    "(Wert für {key} verworfen, er liegt außerhalb des plausiblen Bereichs)": "(value for {key} discarded, it is outside the plausible range)",
}


# In der Datenbank heisst dieser Posten weiter "Ohne App", angezeigt wird der verstaendlichere Name.
DE = {"Ohne App": "Grundverbrauch"}


def T(text, **values):
    s = DE.get(text, text) if GERMAN else EN.get(text, text)
    return s.format(**values) if values else s


def num(v, digits=1):
    s = f"{v:.{digits}f}"
    return s.replace(".", ",") if GERMAN else s
