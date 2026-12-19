# IQLight

Lokale Home-Assistant-Integration für **Lichtprofile, Live-Snapshots und Automatik-Sperren** mit eigener deutscher Seitenleiste und Lovelace-Karte – nach dem gleichen modularen Prinzip wie [IQAlarm](https://github.com/marcohildebrandtmail-hub/IQAlarm).

> **Wichtig:** IQLight greift nach der Installation **nicht** in bestehende Home-Assistant-Automatisierungen ein. Alles läuft vollständig lokal und opt-in.

## Funktionen (v0.1.0 – Stufe 1)

- **1-Klick-Lichtprofile** (`Normal / Automatik`, `Freies Design` + beliebig viele eigene Profile wie *Party*, *Halloween*, *Weihnachten*, *Kino*, *Gemütlich*)
- **Live-Snapshot-Aufnahme:** Lichter im Haus frei einstellen (Hue, Shellys, WLED-Presets) → Bereiche wählen → Vorschau prüfen → mit 1 Klick als Profil speichern
- **Gestaffelte Ausführung:** Schaltet zuerst Strom-Schalter (`switch.*`), wartet optional kurz, setzt danach Szenen (`scene.*`) und WLED-/Preset-Auswahlfelder (`select.*` / `input_select.*`) und stellt abschließend Einzellichter (`light.*`) mit exakter Helligkeit, Farbtemperatur oder RGB ein
- **Automatisches Undo-Backup:** Merkt sich vor jedem Profilwechsel den vorherigen Zustand der betroffenen Entitäten → 1 Klick „Rückgängig“
- **Optionale Blocker-Synchronisation (Standard: AUS):** Auf Wunsch lassen sich bestehende `input_boolean`-Helfer (z. B. `input_boolean.houseparty`) automatisch mit dem Profil-Sperrzustand synchronisieren
- **Optionaler Auto-Reset:** Schaltet z. B. beim Aktivieren von „Im Bett“ automatisch zurück auf `Normal / Automatik`
- **Raumgenaue Sperren:** Im Profil-Editor wählbar, welche Bereiche gesperrt werden, dazu profilbezogene Blocker-Helfer und der Auslösezustand für den Auto-Reset
- **RGBW/RGBWW-Lampen:** Der Weißkanal wird im Snapshot mitgespeichert und wiederhergestellt
- **Deutsche Seitenleiste (`IQLight`) + Dashboard-Karte (`custom:iqlight-card`)**

## Home-Assistant-Entitäten

| Entität | Funktion |
|---|---|
| `select.iqlight_profil` | Aktives Lichtprofil auswählen / umschalten |
| `binary_sensor.iqlight_automatik_gesperrt` | `on`, wenn das aktive Profil Bewegungs-/Automatiklicht pausieren soll |
| `binary_sensor.iqlight_automatik_gesperrt_<raum>` | Ein Sensor pro Home-Assistant-Bereich: `on`, wenn das aktive Profil diesen Raum sperrt (keine gesperrten Bereiche gewählt = ganzes Haus). Neue Bereiche bekommen automatisch einen Sensor |
| `sensor.iqlight_aktives_profil` | Zeigt das aktive Profil mit Attributen (`profile_id`, `locked_areas`, `item_count`, `undo_available`) |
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

## Roadmap (Stufe 2 – geplant)

- Schrittweise Übernahme von Raum-Bewegungslicht, Tagesphasen, Lux-Grenzwerten und manuellen Taster-Sperren direkt in IQLight (analog zu IQAlarm).
