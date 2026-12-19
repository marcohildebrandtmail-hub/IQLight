# IQLight

Lokale Home-Assistant-Integration für **Lichtprofile, Live-Snapshots und Automatik-Sperren** mit eigener deutscher Seitenleiste und Lovelace-Karte – nach dem gleichen modularen Prinzip wie [IQAlarm](https://github.com/marcohildebrandtmail-hub/IQAlarm).

> **Wichtig:** IQLight greift nach der Installation **nicht** in bestehende Home-Assistant-Automatisierungen ein. Alles läuft vollständig lokal und opt-in.

## Funktionen (v0.2.0)

### Modi statt hunderter Automationen

IQLight ist die eine Stelle, die entscheidet, was das Licht in jedem Raum tut. Statt einer Automation pro Bewegungsmelder plus Blocker-Helfern wählst du einen **Modus**:

| Modus | Standardverhalten |
|---|---|
| **Natürliches Licht** | Alltag: Bewegungsmelder schalten pro Raum die hinterlegte (Hue-)Szene, Lichtschalter schalten hell und pausieren die Bewegung 10 min |
| **Besuch abends** | Feste Lichtstimmung, Bewegungsmelder und Schalter ruhen |
| **Besuch draußen** | Garten/Terrasse fest, innen läuft die Bewegung weiter |
| **Halloween**, **Weihnachten**, **Geburtstag Sophie**, **Silvester** | Feste Lichtstimmung pro Raum, keine Bewegungsmelder, Schalter gesperrt |
| **Freies Design** | Nichts wird geschaltet, Schalter schalten an/aus |

Alle Modi sind frei bearbeitbar, eigene Modi kommen über **„Neuer Modus“** oder den **Live-Snapshot** dazu.

### Räume

Im Tab **Räume** bekommt jeder Raum einen eigenen Kasten mit:

- **Lichtern** (Hue-Gruppen, Einzellampen, WLED, Shelly, Schalt-Steckdosen …)
- **Lichtschaltern / Tastern** (Hue-Dimmer-`event`-Entitäten, Zigbee2MQTT-`*_action`-Sensoren, Taster, Helfer …)
- **Bewegungsmeldern**, **Fenstern / Türen** und optional einem **Helligkeitssensor**

„Aus HA-Bereichen anlegen“ erstellt die Räume automatisch aus deinen Home-Assistant-Bereichen.

### Pro Modus und Raum einstellbar

- **Beim Aktivieren des Modus:** nichts ändern, Licht aus, Szene aktivieren oder eine feste Lichtstimmung (Helligkeit/Farbe pro Lampe, mit 1 Klick aus dem aktuellen Licht übernehmen)
- **Bewegungsmelder:** an/aus, Szene bei Bewegung, Licht aus nach X Minuten, nur unter X Lux, **jeder Melder einzeln** abschaltbar oder mit eigener Szene
- **Lichtschalter:** nichts tun (gesperrt), an/aus, hell (nochmal = aus), Szene (nochmal = aus) oder Modus-Licht wiederherstellen; danach Bewegungsmelder X Minuten pausieren
- **Fenster offen:** keine Auswirkung, Bewegungsmelder ignorieren oder Licht aus
- Jeder Modus hat **Standardregeln für alle Räume**, einzelne Räume können **eigene Regeln** bekommen

> Hinweis: Schalter, die direkt mit ihren Lampen gekoppelt sind (z. B. Hue-Dimmer in der Hue-App), kann IQLight nicht physisch sperren. Dafür gibt es die Aktion „Licht des Modus wiederherstellen“, die das Partylicht sofort zurückholt.

### Weiterhin enthalten

- **Live-Snapshot:** Lichter frei einstellen und als Modus speichern
- **Gestaffelte Ausführung** (Strom-Schalter → Szenen/WLED-Presets → Einzellichter), **Undo-Backup**, **Auto-Reset** (z. B. bei „Im Bett“)
- Optionale **Blocker-Synchronisation** und `binary_sensor`-Sperren für bestehende Automationen, die du noch nicht umgestellt hast

## Home-Assistant-Entitäten

| Entität | Funktion |
|---|---|
| `select.iqlight_profil` | Aktives Lichtprofil auswählen / umschalten |
| `binary_sensor.iqlight_automatik_gesperrt` | `on`, wenn das aktive Profil Bewegungs-/Automatiklicht pausieren soll |
| `binary_sensor.iqlight_automatik_gesperrt_<raum>` | Ein Sensor pro Home-Assistant-Bereich: `on`, wenn das aktive Profil diesen Raum sperrt (keine gesperrten Bereiche gewählt = ganzes Haus). Neue Bereiche bekommen automatisch einen Sensor |
| `sensor.iqlight_aktives_profil` | Zeigt das aktive Profil mit Attributen (`profile_id`, `locked_areas`, `item_count`, `undo_available`) |
| `sensor.iqlight_raum_<raum>` | Pro Raum: *Bewegungsmelder aktiv*, *Pausiert*, *Fenster offen* oder *Modus-Licht*, mit letztem Ereignis als Attribut |
| `switch.iqlight_freies_design` | 1-Klick-Schalter für *Freies Design* (Automatik sperren ohne Lichtwechsel) |

## Installation über HACS

1. In Home Assistant **HACS → Benutzerdefinierte Repositories** öffnen
2. Repository hinzufügen: `https://github.com/marcohildebrandtmail-hub/IQLight` (Kategorie: **Integration**)
3. **IQLight** herunterladen und Home Assistant neu starten
4. Unter **Einstellungen → Geräte & Dienste → Integration hinzufügen** nach **IQLight** suchen und hinzufügen

## Dashboard-Karte

```yaml
type: custom:iqlight-card
title: Lichtprofile
```

## Dienste

- `iqlight.activate_profile` – Modus aktivieren
- `iqlight.pause_room` / `iqlight.resume_room` – Bewegungsmelder eines Raums pausieren / fortsetzen
- `iqlight.reset_normal`, `iqlight.restore_previous`, `iqlight.capture_profile`

## Umstieg von bestehenden Automationen

1. Räume anlegen und im Modus **Natürliches Licht** pro Raum die Szene bei Bewegung wählen
2. Pro Raum die alte Bewegungsmelder-Automation in Home Assistant deaktivieren
3. Party-/Feiertags-Modi mit fester Lichtstimmung füllen – Blocker-Helfer werden überflüssig
