# IQLight

Lokale Home-Assistant-Integration für **Licht nach Bewegung, Tageszeit und Modus** mit eigener deutscher Seitenleiste und Lovelace-Karte – nach dem gleichen modularen Prinzip wie [IQAlarm](https://github.com/marcohildebrandtmail-hub/IQAlarm).

> **Wichtig:** IQLight greift nach der Installation **nicht** in bestehende Home-Assistant-Automatisierungen ein. Alles läuft vollständig lokal und opt-in.

[Installation](#installation) · [Einrichtung](#einrichtung) · [Aktionen](#aktionen-für-automatisierungen) · [Entitäten](#home-assistant-entitäten) · [Hilfe bei Problemen](#hilfe-bei-problemen) · [Grenzen](#bekannte-grenzen) · [Entfernen](#iqlight-entfernen)

## Gerätelicht für Kühlschrank, Backofen, Kaffeemaschine und Herd

Du legst ein Gerät einmal im Raum an. Pro Modus entscheidest du, wann es Licht braucht und wie hell es wird. Neue Geräte bleiben zunächst in allen Modi inaktiv.

1. Öffne **Räume → ⋯ → Bearbeiten → Geräte mit Sensoren → Gerät anlegen**. Gib dem Gerät einen Namen und füge einen Türkontakt, einen Gerätestatus oder einen Leistungssensor hinzu. Ein Kühlschrankkontakt braucht keinen zusätzlichen Eintrag unter „Fenster / Türen“.
2. Speichere den Raum. Öffne den gewünschten Modus und dort **Leuchten zuweisen → Gerätelicht**. Für den Kühlschrank kannst du beispielsweise den einzelnen Spot über der Tür wählen. Backofen und Kaffeemaschine dürfen denselben Spot nutzen.
3. Öffne **Modus-Regeln → Gerätelicht** unter „Grundlicht“. Klappe das Gerät auf, wähle **Aktiv in diesem Modus** und lege die Reaktion fest. Bestätige mit **Für Modus speichern**.

**Standard** übernimmt eine früher gespeicherte Zuordnung. Ohne eine solche Zuordnung schaltet ein Gerät keine Leuchte. **Alle im Raum** bezieht auch später hinzugefügte Raumleuchten ein.

Bereits in IQLight angelegte Geräte und abweichende Zuordnungen bleiben erhalten. Bei unterschiedlichen Leuchten dient die Auswahl aus „Natürliches Licht“ als Grundeinstellung, sofern es dort eine gibt. Das Löschen eines Geräts im Raum entfernt auch seine Regeln in allen Modi.

| Einstellung | Bedeutung |
| --- | --- |
| Auslöser | Bei einer Tür geht das Licht beim Öffnen an. Beim Gerätestatus wählst du einen oder mehrere Zustände. Beim Stromverbrauch gibt es zwei Grenzen, zum Beispiel an ab 15 W und aus unter 10 W. Bei mehreren Sensoren reicht eine erfüllte Bedingung. |
| Licht | Helligkeit und Weißton, am Anfang 100 % und 6500 K. Ein WLED-Streifen kann stattdessen ein **Preset** laden. |
| Nachlaufzeit | So lange bleibt es nach dem Gerät hell, am Anfang 2 Sekunden. Macht ein Gerät Pausen, zum Beispiel ein Kochfeld, passen 60 Sekunden besser. |
| Maximale Laufzeit | Danach geht das Gerätelicht aus, auch wenn das Gerät weiterläuft. Leer heißt ohne Grenze. |
| Danach | **Aktuelles Raumlicht**: was im Raum inzwischen gilt, zum Beispiel Grundlicht, Licht durch Bewegung oder aus. **Vorheriger Zustand**: was die Leuchte vor dem Gerät gezeigt hat. **Ausschalten**: Die Leuchte geht aus, auch wenn im Raum Grundlicht gilt, und bleibt aus, bis Bewegung oder der Lichtschalter das Licht im Raum wieder einschaltet. |
| Zeitraum oder Sonne | **Zeitraum**: auf Wunsch nur zu bestimmten Uhrzeiten, auch über Mitternacht. Leer heißt immer. **Sonne**: nur wenn die Sonne untergegangen ist oder nur wenn sie aufgegangen ist. |

- **Vorrang:** Das Gerätelicht geht vor Grundlicht, Bewegung und Lichtschalter von IQLight, aber nur für seine eigenen Leuchten. Alle anderen Leuchten im Raum schalten ganz normal weiter. Machst du den Raum beim Kochen am Schalter aus, bleibt nur der Spot über dem Herd hell.
- **Einmal schalten, prüfen, in Ruhe lassen:** IQLight schaltet die Leuchte, wenn das Gerät startet, und prüft danach rund 4 Minuten lang, ob sie gefolgt ist. Nur wenn nicht, sendet es noch einmal. Was du selbst, die Hue-App oder eine Automatisierung danach ändert, bleibt so. Schaltet jemand anderes die Leuchte aus, gehört sie wieder normal zum Raum, bis das Gerät einmal aus war.
- **Alles aus:** Schaltest du oben im Banner **Alle Leuchten** aus, geht auch das Gerätelicht aus. Es kommt erst wieder, nachdem das Gerät einmal aus war.
- **Mehrere Geräte** dürfen dieselbe Leuchte haben. Das zuletzt gestartete bestimmt das Licht, zurückgeschaltet wird erst, wenn das letzte fertig ist.
- **Neustart:** Nach einem Neustart von Home Assistant erkennt IQLight laufende Geräte wieder. Der Spot über dem Herd fällt nicht mehr auf das Grundlicht zurück.
- Mit **Aus** in der Kopfzeile sperrst du das Gerätelicht für diesen Modus. Die Geräte bleiben gespeichert. **In andere Modi kopieren → Nur das Gerätelicht** kopiert das Verhalten und lässt die Leuchtenzuordnungen der Zielmodi bestehen.
- **Licht 10 Sekunden testen** zeigt das Ergebnis sofort, auch vor dem Speichern.
- **Übersicht** und Raumkarte zeigen, welches Gerät gerade Licht hat, im **Protokoll** steht als Auslöser „Gerätelicht“.

IQLight übernimmt keine vorhandenen Home-Assistant-Automatisierungen für das Gerät. Falls eine Automatisierung bereits dieselbe Leuchte für dasselbe Gerät schaltet, deaktiviere sie vor dem Aktivieren der entsprechenden Regel, damit beide Steuerungen einander nicht stören.

## Ausnahme für eine Leuchte bei der Helligkeit (v0.66.0)

**Eine einzelne Leuchte kann sich jetzt von der Helligkeit ausnehmen lassen.** In den Regeln des Raums steht dafür im Kasten **Helligkeit** der Knopf **Ausnahme für eine Leuchte**, unter **Global** genauso wie unter **Eigene**. Alle anderen Leuchten im Raum richten sich weiter nach der Lux-Grenze.

- **Bei Bewegung immer an:** Die Leuchte geht an, egal wie hell es ist. Ist es zu hell, bleiben die anderen aus.
- **Bleibt an:** Wird es hell, während das Licht an ist, gehen nur die anderen aus oder zurück auf ihr Grundlicht. Die Leuchte mit Ausnahme geht erst aus, wenn die Zeit nach der letzten Bewegung vorbei ist.
- **Wird es wieder dunkel**, schaltet die nächste Bewegung die anderen dazu.
- **Lichtgruppen:** Ein Tipp auf eine Gruppe öffnet ihre Leuchten, so geht die Ausnahme auch für eine einzelne Leuchte darin.
- Die Ausnahme gilt je Raum und Modus und erscheint nur, wenn es in dem Raum überhaupt eine Helligkeitsgrenze gibt. Helligkeit und Farbe der Leuchte ändern sich dadurch nicht.

## WLED-Preset beim Gerätelicht und „Ausschalten“ (v0.65.0)

**Ein WLED-Streifen kann beim Gerätelicht jetzt ein Preset laden**, zum Beispiel sobald der Fernseher läuft. Die Auswahl steht beim Gerät unter **Licht**. Andere Leuchten desselben Geräts bekommen weiter Helligkeit und Weißton.

- **Einmal geladen, dann in Ruhe:** IQLight lädt das Preset beim Start des Geräts und prüft nur, ob der Streifen es übernommen hat. Danach darf eine Automatisierung daraus zum Beispiel einen Fortschrittsbalken machen. Weder Bewegung noch Grundlicht oder Lichtschalter ändern den Streifen, bis das Gerät fertig ist. Er zählt dabei als Ganzes, auch wenn ein Preset ihn in Segmente teilt.
- **Neustart:** Startet Home Assistant neu, während das Gerät läuft, lässt IQLight einen leuchtenden Streifen, wie er ist.
- **Danach: Ausschalten** ist neu, auch für normale Leuchten. Die Leuchte geht am Ende aus, auch wenn im Raum Grundlicht gilt. Sie bleibt aus, bis Bewegung oder der Lichtschalter das Licht im Raum wieder einschaltet. Beginnt das Grundlicht erst später am Abend, ist sie dann wieder dabei.
- **Kein Zurückstellen mehr:** Bisher holte IQLight eine Leuchte mit Gerätelicht bis zu fünfmal zurück, wenn eine Automatisierung oder eine App sie geändert hatte. Jetzt gilt dasselbe wie überall: einmal schalten, rund 4 Minuten prüfen, ob sie gefolgt ist, und danach jede Änderung von anderen stehen lassen. Der Lichtschalter über IQLight lässt das Licht über dem Herd weiter an.
- **WLED-Presets werden jetzt überall geprüft**, also auch bei Bewegung, Grundlicht und Modi. Zeigt der Streifen nach dem Schalten weiter das alte Preset, lädt IQLight es noch einmal.

## Gerätelicht nach Sonnenstand (v0.64.0)

**Beim Gerätelicht wählst du jetzt zwischen „Zeitraum“ und „Sonne“.** Mit „Sonne“ geht das Licht nur an, wenn die **Sonne untergegangen** ist, oder nur, wenn sie **aufgegangen** ist. Die Zeiten kommen aus dem Standort in Home Assistant und wandern mit den Jahreszeiten.

- Läuft das Gerät schon und die Sonne geht unter, kommt das Licht in dieser Minute dazu. Geht sie auf, endet es.
- Bestehende Geräte behalten ihren Zeitraum. Er bleibt auch gespeichert, wenn du auf „Sonne“ umstellst.

## Leuchten einer Lichtgruppe einzeln einstellen (v0.63.0)

**Steht im Raum eine Hue-Gruppe, kannst du jetzt auch eine einzelne Leuchte darin anders einstellen.** Das gilt für jeden Hue-Raum, jede Hue-Zone und jede Lichtgruppe aus Home Assistant. Du musst die Leuchten dafür nicht einzeln im Raum anlegen.

- **Unter „Global“:** Bei **„Ausnahme für eine Leuchte“** öffnet ein Tipp auf die Gruppe ihre Leuchten. Dort wählst du eine davon oder **„Ganze Gruppe“**. In der Ausnahme steht dann, woher die Leuchte kommt, zum Beispiel: aus „Ankleide“. Das geht beim Grundlicht, bei den Bewegungsmeldern und bei einem einzelnen Melder.
- **Unter „Eigene“:** Im Kasten der Gruppe steht **„Leuchten der Gruppe einzeln“**. Ohne eigene Einstellung macht eine Leuchte, was für die Gruppe gilt.
- **Schalten:** Hat eine Leuchte der Gruppe eine Ausnahme, schaltet IQLight die anderen einzeln statt über die Gruppe. Bei großen Gruppen können sie dadurch etwas versetzt angehen. Ohne Ausnahme bekommt die Gruppe wie bisher einen einzigen Befehl.
- Ein Abgleich der Helligkeit, den du für die Gruppe eingestellt hast, gilt auch für ihre Leuchten, solange sie keinen eigenen haben.
- Eine Szene für den ganzen Raum bestimmt weiter alle ihre Leuchten.

## Automatisierungen wieder entfernen (v0.61.4)

**In den Modus-Regeln eines Raums hat jede Automatisierung jetzt ein ✕.** Es nimmt sie nur in diesem Modus aus der Liste. Die Automatisierung selbst bleibt in Home Assistant erhalten, IQLight schaltet sie in diesem Modus nur nicht mehr ein oder aus. Die Auswahl „Unverändert lassen“ entfällt, weil ✕ dasselbe tut.

## Testlicht endet von selbst (v0.61.3)

**„Grundlicht testen“ und „Licht bei Bewegung testen“ halten das Testlicht höchstens 30 Sekunden.** Danach läuft der Raum normal weiter. Vorher blieb nach dem Test zum Beispiel 1 % stehen, auch wenn sich jemand bewegte.

- Nach dem Test zeigen die Leuchten wieder, was sie vorher gezeigt haben. War das Licht durch Bewegung an, ist es wieder das Licht bei Bewegung. War es aus, geht es wieder aus.
- Bewegung während des Tests ändert das Testlicht nicht, sie zählt direkt danach.
- Lichtschalter, Fensterregeln und ein neuer Modus beenden den Test sofort.
- Jeder weitere Druck auf einen der beiden Knöpfe startet neue 30 Sekunden.

## RGB oder RGBW direkt bei den Lichtern des Raums (v0.61.1)

Die Auswahl **Farbe weitergeben als RGB | RGBW** steht jetzt auch unter **Räume → ⋯ → Bearbeiten → Lichter, WLED & Presets**, direkt bei jeder Leuchte mit Weißkanal. Seit v0.61.2 liegt um beide ein gemeinsamer Rahmen, denn die Auswahl gilt nur für diese eine Leuchte. Es ist dieselbe Einstellung wie bei den Farben im nächsten Abschnitt. Sie erscheint gleich nach dem Hinzufügen einer Leuchte und gilt sofort. Auf **Speichern** musst du nur tippen, wenn du sonst etwas am Raum geändert hast, zum Beispiel eine neue Leuchte.

## Farbe als RGB oder RGBW weitergeben (v0.61.0)

**Bei Leuchten mit Weißkanal (RGBW) wählst du jetzt direkt unter R, G und B, wie die Farbe bei der Leuchte ankommt.**

- **RGB:** Es kommen genau die drei eingetippten Werte an, der Weißkanal bleibt aus. Das ist richtig, wenn am Controller nur ein RGB-Streifen ohne Weiß angeschlossen ist.
- **RGBW:** Home Assistant nimmt den Weißanteil aus der Farbe und gibt ihn an den Weißkanal. So war es bisher immer, und so bleibt es, bis du umstellst. Aus 255, 91, 20 wird dabei 255, 77, 0 und Weiß 22. Ohne weiße LEDs stimmt dann die Farbe nicht, und reines Weiß bleibt ganz dunkel.

Die Wahl gehört zur Leuchte und gilt sofort und überall, wo IQLight sie schaltet: in jedem Modus, bei Bewegung, beim Grundlicht und auch für Weißtöne und den Tagesverlauf. Ist die Leuchte gerade an, siehst du den Unterschied gleich. Du findest die Auswahl auch unter **Räume → ⋯ → Bearbeiten → Lichter, WLED & Presets** und unter **Räume → Modus-Regeln → Helligkeit je Lampe angleichen**. Szenen und WLED-Presets bringen ihre eigenen Werte mit und ändern sich nicht.

## Farbe als Zahlen eingeben (v0.60.0)

**Neben jedem Farbfeld stehen jetzt R, G und B zum Eintippen**, jeweils von 0 bis 255. Die Helligkeit steht wie bisher als Prozentzahl daneben oder darüber. Das gilt beim Grundlicht und bei den Bewegungsmeldern, dort auch für einzelne Leuchten, außerdem in den Zustandsvarianten und bei „Licht einschalten“ beim Modus-Start. In den Listen mit einzelnen Leuchten beim Modus-Start gibt es weiter nur das Farbfeld.

- Farbfeld und Zahlen zeigen immer dieselbe Farbe. Du kannst also grob antippen und dann die Zahlen anpassen.
- Mit **„Grundlicht testen“** siehst du die Werte 30 Sekunden lang an der Leuchte, auch vor dem Speichern.
- R, G und B legen den Farbton fest, die Helligkeit in Prozent kommt dazu. Für schwaches Licht stellst du deshalb die Prozentzahl herunter, nicht die drei Farbwerte.
- Hat eine Leuchte einen eigenen Weißkanal (RGBW), rechnet Home Assistant den Weißanteil heraus. Seit v0.61.0 kannst du das abschalten, siehe oben.

## Leuchten je Bewegungsmelder einstellen (v0.59.0)

**Jeder Bewegungsmelder kann die Leuchten anders schalten.** Öffne **Räume → Modus-Regeln → Bewegungsmelder** und klappe den Melder auf.

- Unter **„Eigene“** stehen alle Leuchten des Melders einzeln. „Wie im Raum“ heißt: Die Leuchte macht, was unter „Gemeinsame Einstellungen“ steht.
- Unter **„Global“** wählst du nur die Leuchten aus, die eine Ausnahme bekommen. Alle anderen folgen den globalen Vorgaben.
- Zur Wahl stehen **eigene Helligkeit und Farbe**, eine **Szene**, bei WLED ein **Preset** und **„Aus lassen“**. Relais können nur aus bleiben.
- Eine Hue-Szene schaltet immer ihre ganze Zone. Wählst du sie für eine Leuchte, bekommen die anderen Leuchten der Zone sie auch. Gehört eine davon nicht zum Melder, steht die Szene nicht zur Wahl.

**Seit v0.59.1 kennt IQLight die Lampen in Hue-Räumen und Hue-Zonen.** Vorher fehlten deren Szenen bei einzelnen Lampen, und eine ausgenommene Lampe ging trotzdem mit ihrer Hue-Gruppe an.

## Ausnahme für eine Leuchte beim Grundlicht (v0.53.0)

**Ein Raum folgt beim Grundlicht „Global“, und eine einzelne Leuchte ist ausgenommen.** Bisher ging das nur unter „Eigene“, und dort musste man alles neu einstellen. Im Kasten **Grundlicht** gibt es dafür jetzt denselben Knopf wie bei den Bewegungsmeldern:

- **„Ausnahme für eine Leuchte“** antippen, dann die Leuchte. Sie bekommt damit **kein Grundlicht** mehr. Helligkeit, Zeit und Bedingungen kommen weiter aus „Global“, auch wenn du sie dort später änderst.
- Statt „Kein Grundlicht“ kann die Leuchte auch **eine eigene Helligkeit und Farbe** oder **eine eigene Szene** haben.
- Bewegung und Lichtschalter schalten die Leuchte wie immer. Kommt danach das Grundlicht zurück, bleibt sie aus.
- Wechselst du zum ersten Mal zu „Eigene“, sind die Ausnahmen dort schon eingestellt.
- Relais stehen nicht zur Auswahl, weil sie unter „Global“ nie Grundlicht bekommen.

**Ausgenommene Leuchten in einer Lichtgruppe:** Steckt die Leuchte auch in einer Gruppe des Raums, zum Beispiel in der Hue-Gruppe „Küche“, schaltet IQLight die übrigen Leuchten der Gruppe einzeln. Vorher ging die ausgenommene Leuchte mit der Gruppe an. Das gilt auch für die Ausnahmen bei Bewegung.

Die Leuchte wählst du in beiden Kästen jetzt direkt mit einem Tipp statt über eine Liste zum Aufklappen. Haben zwei Leuchten denselben Namen, steht dabei, woher sie kommen, zum Beispiel „Relais“.

## Raumkarte zeigt alle Abweichungen (v0.52.1)

Auf der Raumkarte stand bisher eine Reihe wie „Global | Global | Global | Global“. Modus-Start und Grundlicht fehlten darin, und man sah nicht, welches Wort zu welchem Kasten gehört. Jetzt steht dort **mit Namen, was im aktiven Modus von „Global“ abweicht**:

- **Alles Global**: In diesem Raum ist nichts anders eingestellt.
- **Grundlicht: Eigene | sonst Global**: Nur das Grundlicht hat eigene Werte. Genauso steht dort „Aus“, zum Beispiel „Fenster: Aus“.
- Auch was neben „Global“ gilt, ist genannt: „Bewegungsmelder: Global, 1 Ausnahme“, „1 Variante“, „nur 22:00–06:00 Uhr“ und „Leuchtenzuordnung: angepasst“.

## Ausnahme für eine Leuchte und „Aus“ (v0.52.0)

**Ein Raum folgt „Global“, und eine einzelne Leuchte macht bei Bewegung etwas anderes.** Im Kasten **Bewegungsmelder** gibt es dafür den Knopf **„Ausnahme für eine Leuchte“**, unter „Global“ genauso wie unter „Eigene“. Zeit, Tagesverlauf, Abdunkeln und alle anderen Leuchten bleiben, wie sie sind.

- Eine Leuchte kann **eine eigene Szene**, **eine eigene Helligkeit und Farbe** bekommen oder **aus bleiben**. Relais können nur aus bleiben.
- Zur Auswahl stehen nur Szenen, die nichts außer dieser Leuchte schalten, zum Beispiel aus einer Hue-Zone, in der nur sie ist. Hat eine Leuchte keine, sagt der Kasten das.
- Wie viele Ausnahmen es gibt, steht in der Kopfzeile, zum Beispiel „1 Ausnahme“, und auf der Raumkarte als „Bewegungsmelder: Global, 1 Ausnahme“.
- „Aus lassen“ heißt: Bewegung schaltet diese Leuchte nicht ein. Lichtschalter, Modus-Start und „Alle Leuchten“ erreichen sie weiter.
- Wechselst du von „Eigene“ zu „Global“, bleiben die Ausnahmen. Einzelne Lampen, die du früher unter „Eigene“ eingestellt hattest, kommen erst zurück, wenn du wieder „Eigene“ wählst.
- Schaltet der Raum bei Bewegung eine Szene, bestimmt sie weiter alle Leuchten. Zustandsvarianten und feste Werte einer Tagesphase gehen ebenfalls vor.

**Neben „Global“ und „Eigene“ gibt es jetzt „Aus“.** Damit ist dieser eine Kasten im Raum und Modus abgeschaltet, ohne „Eigene“ zu wählen und Haken wegzunehmen. Deine eigenen Werte bleiben gespeichert, ein Tipp auf „Eigene“ oder „Global“ holt den alten Stand zurück.

| Kasten | „Aus“ bedeutet |
| --- | --- |
| Lichtstimmung beim Modus-Start | Der Start des Modus ändert das Licht in diesem Raum nicht. |
| Grundlicht | Kein Grundlicht in diesem Raum. |
| Bewegungsmelder | Bewegung schaltet kein Licht ein und keins aus. |
| Helligkeit | Licht bei Bewegung geht immer an, egal wie hell es ist. |
| Lichtschalter / Taster | Die Schalter lösen in IQLight nichts aus. |
| Fenster / Türen | Fenster und Türen haben keinen Einfluss auf das Licht. |

Nach dem Update ändert sich nichts von allein.

## Kopfleiste bleibt sichtbar (v0.51.1)

Beim Scrollen auf dem Handy bleibt die Kopfleiste jetzt unter der Statusleiste stehen. Vorher rutschte sie dahinter und ließ sich nicht mehr richtig bedienen.

## Einstellungen ein- und ausklappen (v0.51.0)

In den **Modus-Regeln** eines Raums und in den **Globalen Vorgaben** ist jetzt jeder Kasten einklappbar: Modus-Start, Grundlicht, Bewegungsmelder, Helligkeit, Lichtschalter und Fenster. Beim Öffnen sind alle zu, so passt ein ganzer Raum fast auf einen Handy-Bildschirm.

- Ein Tipp auf die Kopfzeile klappt den Kasten auf und wieder zu. Was offen ist, bleibt offen, auch beim Wechsel des Modus und beim Speichern.
- Zugeklappt steht in der Kopfzeile, was eingestellt ist, zum Beispiel „1 %, Kaltweiß 5700 K“, „Aktiv · 5 min“ oder „Unter 3500 lx“.
- **Global | Eigene** lässt sich auch zugeklappt umschalten. Bei „Eigene“ klappt der Kasten gleich auf.

## Automatische Lichtdauer (v0.50.0)

Statt fester Minuten je Raum kann IQLight **selbst lernen, wie lange das Licht nach Bewegung an bleibt**. Einschalten musst du es nur einmal: **Räume → Globale Vorgaben → Bewegungsmelder → „Automatisch“**. Es gilt für alle Räume, die auf „Global“ stehen, auch für Relais.

- **Kurz durchgegangen:** Das Licht ist bald wieder aus, frühestens nach 1 Minute. **Bleibt jemand da**, bleibt es länger an, höchstens 15 Minuten.
- IQLight schaut, in wie vielen der letzten 10 Minuten Bewegung war: einmal kurz, zweimal, mehrmals oder fast durchgehend. **Mehrere Melder im selben Raum zählen dabei wie einer**, auch wenn sie nacheinander auslösen.
- Für jede dieser Stufen lernt jeder Raum aus seinen bisherigen Bewegungen, nach welcher Zeit meistens niemand mehr kommt. Die Regel ist in allen Räumen dieselbe. Beim Einschalten lernt IQLight sofort aus der Historie von Home Assistant, danach laufend weiter.
- Räume mit eigener fester Zeit stehen unter dem Schalter. Ein Tipp auf den Raum stellt dort nur die Zeit um, seine übrigen eigenen Regeln bleiben.
- Eine eigene Zeit für einen einzelnen Melder und Zustandsvarianten mit eigener Zeit gelten weiter. Licht ohne Bewegungsmelder (nur Tür oder Fenster) behält die eingestellten Minuten. Das Abdunkeln vor dem Ausschalten kommt wie bisher obendrauf.
- Die **Übersicht** zeigt am Timer „automatisch“, die Modus-Regeln eines Raums zeigen, was er gelernt hat. Gespeichert werden nur die Längen der Pausen zwischen Bewegungen, keine Uhrzeiten.

Nach dem Update ist der Schalter aus, es ändert sich also erst etwas, wenn du ihn einschaltest.

## Neue Lichtwerte gelten sofort nach dem Speichern (v0.47.0)

Bisher hast du neue Werte für das Licht bei Bewegung erst gesehen, wenn das Licht einmal aus war und danach wieder anging. Jetzt wechselt **Licht, das gerade durch Bewegung an ist, direkt beim Speichern** auf die neuen Werte. Das gilt für die Modus-Regeln der Räume, die Globalen Vorgaben und den Tagesverlauf.

- Es ändern sich nur Lampen, deren Werte du geändert hast. Speicherst du etwas anderes, zum Beispiel die Ausschaltzeit, bleibt das Licht, wie es ist.
- Maßgeblich ist die **Übersicht**: Steht dort „Per Bewegungsmelder an“ oder „An, solange offen ist“, übernimmt das Licht die neuen Werte. Licht vom Lichtschalter oder vom Modus bleibt, wie es ist.
- Eine Lampe, die du einzeln ausgeschaltet hast, bleibt aus. Nur eine Szene schaltet wie immer alle ihre Lampen.
- Sagt die Regel nur „Licht an“ ohne eigene Werte, bleibt eine Lampe, die schon an ist, wie sie ist.
- Im **Protokoll** steht die Änderung als „Neue Einstellungen“.

## Lampen bei Bewegung einzeln einstellen (v0.46.0)

Beim Grundlicht ging es schon, jetzt geht es auch bei Bewegung: Jede dimmbare Lampe kann eine **eigene Helligkeit und Lichtfarbe** bekommen. Du findest es je Modus unter **Räume → Modus-Regeln → Bewegungsmelder → Ausnahme für eine Leuchte** (seit v0.52.0 auch unter „Global“).

- Wähle eine Lampe und stelle Helligkeit und Lichtfarbe ein. Alle anderen bekommen weiter das normale Licht bei Bewegung.
- Mit der Lichtfarbe **„Wie die anderen Lampen“** ändert sich nur die Helligkeit. Folgt der Raum dem Tagesverlauf, wandert der Weißton weiter mit.
- Im Tagesverlauf hat eine abweichende Lampe zu jeder Tageszeit dieselbe Helligkeit. Feste Werte und Szenen einer einzelnen Tagesphase gehen vor.
- **Licht bei Bewegung testen** zeigt das Ergebnis 30 Sekunden lang, auch vor dem Speichern.
- Schaltet der Raum bei Bewegung eine Szene, bestimmt sie weiter alle ihre Lampen. Relais gehen nur an oder aus.

## Modus „Geburtstag“ (v0.45.2)

- **Der mitgelieferte Partymodus heißt bei neuen Installationen nur noch „Geburtstag“.** Deine vorhandenen Modi behalten Namen und Einstellungen.

## Schneller und sparsamer (v0.45.1)

- **Offene Seiten und Karten bekommen nur noch, was sich geändert hat.** Bisher schickte IQLight bei jeder Bewegung mehrmals den ganzen Stand aller Räume und Modi. Das entlastet vor allem Handys und Wandtablets.
- **Die Datenbank von Home Assistant wächst langsamer.** Die Raumsensoren speichern dort nur noch ihren Zustand und nicht mehr alle Einzelheiten. Die stehen weiter im **Protokoll**.
- **Die Dashboard-Karte lässt sich ohne YAML bearbeiten**, zeichnet sich nur noch neu, wenn sich darauf etwas ändert, und trennt Modusnamen nicht mehr mitten im Wort.
- Beim Bearbeiten eines Modus fehlt die Auswahl „Zusätzliche Blocker-Helfer“, wenn sie keine Wirkung hätte.

## Weniger Meldungen, mehr Hilfe (v0.45.0)

- **Kombi-Leuchten laden wieder**, wenn der Bereich gelöscht wurde, in dem sie liegen. In neueren Versionen von Home Assistant fehlten sie dann ganz.
- **Neue Kombi-Leuchten heißen nur noch so, wie du sie nennst**, zum Beispiel „Tresen“ statt „IQLight Tresen“. Bestehende behalten ihre Entitäts-ID.
- **Eine Lampe, die nicht reagiert, steht nur noch einmal im Systemprotokoll** und noch einmal, wenn sie wieder schaltet. Bisher kam bei jedem Versuch eine neue Zeile.
- **Diagnosedaten herunterladen:** Unter **Einstellungen → Geräte & Dienste → IQLight** bekommst du über die drei Punkte eine Datei mit Räumen, Modi, Zuständen und den letzten Schaltvorgängen für die Fehlersuche. Deine Sonnenzeiten sind darin unkenntlich, Namen von Räumen und Lampen nicht.
- Diese Anleitung beschreibt jetzt auch Aktionen, Grenzen, Hilfe bei Problemen und das Entfernen.

## Klare Rechte und Meldungen (v0.44.2)

- **Wer in Home Assistant nicht schalten darf, darf es auch über IQLight nicht mehr.** Es gelten die Rechte des Benutzers für die Auswahl „Profil“, den Hauptschalter und die Raumschalter von IQLight. Für normale Benutzer und Administratoren ändert sich nichts.
- **Klappt ein Moduswechsel aus einem Dashboard nicht**, steht jetzt der Grund da und nicht nur „Unbekannter Fehler“, zum Beispiel wenn der Hauptschalter aus ist.
- **Jeder Modusname ist nur noch einmal erlaubt.** Hast du schon zwei gleichnamige Modi, bekommt der zweite in der Auswahl eine Nummer.
- **Rückgängig** stellt auch Modi mit mehr als 250 Lampen vollständig wieder her.
- Entfernst du IQLight, werden Protokoll und Hinweise gelöscht. Räume und Modi bleiben gespeichert und sind wieder da, wenn du IQLight neu hinzufügst.

## Taster bleiben verbunden (v0.44.1)

- **Startet Zigbee2MQTT, Z-Wave oder eine andere Taster-Integration später als IQLight** oder wird sie neu geladen, verbindet sich IQLight von selbst wieder. Bisher blieb der Taster dann ohne Funktion, bis du etwas in IQLight gespeichert hast.
- **Taster von Z-Wave und Tasmota lösen jetzt wirklich aus.** Sie ließen sich auswählen, taten aber nichts.
- Löschst du ein Tastergerät, das IQLight noch verwendet, steht das unter **Einstellungen → Reparaturen**.

## IQLight geht bei Umbenennungen mit (v0.44.0)

- **Benennst du eine Lampe, einen Melder oder eine Szene in Home Assistant um** (Entitäts-ID), übernimmt IQLight das sofort in allen Räumen, Modi und Kombi-Leuchten. Bisher blieb die alte ID stehen und die Lampe reagierte nicht mehr.
- **Löschst du ein Gerät, das IQLight noch verwendet**, steht unter **Einstellungen → Reparaturen**, in welchem Raum oder Modus es noch eingetragen ist.
- Benennst du einen Raum in IQLight um, heißen sein Sensor, sein Schalter und seine Szene in Home Assistant gleich mit um. Das gilt auch für die Sperr-Sensoren der Bereiche. Gelöschte Räume und Bereiche hinterlassen keine toten Einträge mehr.

## Schalten ist robuster (v0.43.3)

- **Eine Lampe, die nicht antwortet, hält nicht mehr alles auf.** IQLight wartet höchstens 10 Sekunden auf sie und schaltet dann die übrigen. Der neue Modus gilt sofort und nicht erst nach der letzten Lampe.
- **Kein Licht mehr, das von selbst wieder angeht:** Ging eine Lampe erst später ans Netz und öffnest du genau dann ein Fenster oder schaltest das Licht aus, bleibt sie jetzt aus.
- Speicherst du etwas, während gerade der Modus wechselt, bleibt beides erhalten.
- **Ein beschädigter Eintrag legt IQLight nicht mehr lahm.** Es lässt nur diesen Raum oder Modus aus, sichert den alten Stand und meldet das unter **Einstellungen → Reparaturen**.

## Eingaben gehen nicht mehr verloren (v0.43.2)

- **Zwei offene Fenster überschreiben sich nicht mehr.** Änderst du einen Modus, einen Raum oder den Tagesplan auf dem Handy, während er am Rechner noch offen ist, führt IQLight beide Änderungen zusammen. Nur wenn beide dieselbe Einstellung geändert haben, fragt IQLight vor dem Überschreiben.
- **Der Raumeditor fragt nach**, bevor du ihn mit ungespeicherten Änderungen verlässt. Das gilt auch für die Helligkeit je Lampe und die Zuordnung der Leuchten.
- Wird IQLight neu geladen, zeigen offene Seiten und Karten danach wieder den aktuellen Stand.
- Klappt ein Tippen auf der Dashboard-Karte nicht, erscheint jetzt eine Meldung mit dem Grund.

## Kombi-Leuchten repariert (v0.43.1)

- **Neue Kombi-Leuchten funktionieren wieder in Räumen.** Neuere Versionen von Home Assistant geben ihnen einen anderen Namen, als IQLight im Raum eingetragen hatte. Schon falsch eingetragene Räume und Modi berichtigt IQLight beim nächsten Start selbst.
- Nach Aus und wieder An kommt eine Kombi-Leuchte mit ihrer letzten Farbe und Helligkeit zurück, auch wenn ihre beiden Kanäle nicht gleichzeitig schalten.
- Lässt sich eine Kombi-Leuchte nicht schalten, sehen Automatisierungen und die Oberfläche jetzt den Fehler.
- Ein Modus lässt sich auch dann noch kopieren, wenn eine Kombi-Leuchte mit eigenem Grundlicht gelöscht wurde.

## Helligkeit je Lampe mit zwei Punkten (v0.43.0)

Ein Prozentwert bremst eine Lampe überall gleich stark. Manche Lampe ist aber nur im Dunkeln zu hell und darf bei vollem Licht ruhig voll leuchten. Dafür hat jetzt jede Lampe unter **Räume → Modus-Regeln → Helligkeit je Lampe angleichen** einen Umschalter **Prozent | Zweipunkt**.

- **Zweipunkt:** Du stellst ein, was die Lampe bekommt, wenn der Raum auf 10 % steht (1 bis 20 %), und was bei 100 % (25 bis 100 %). Dazwischen steigt sie gleichmäßig an, unter 10 % geht sie im selben Verhältnis mit herunter, aber nie unter 1 %.
- **Beispiel:** Wandlampe bei 10 % auf 1 % und bei 100 % auf 100 %. Bei 40 % bekommt sie dann 34 %, bei 70 % sind es 67 %.
- Schiebst du einen der beiden Regler, geht das Testlicht des ganzen Raums von selbst auf 10 oder 100 %. Mit 40 und 80 % prüfst du danach die Mitte.
- **Prozent** bleibt die Voreinstellung, gespeicherte Werte gelten weiter. Beim ersten Umschalten beginnt Zweipunkt mit dem bisherigen Licht. Beide Einstellungen bleiben gespeichert, du kannst also hin und her schalten.
- Der Abgleich zwischen Soll und Ist rechnet mit den zwei Punkten. Bei Kombi-Leuchten kommt er außerdem nicht mehr dazwischen, während du ihren Regler schiebst.

## IQLight prüft, ob das Licht wirklich stimmt (v0.42.0)

Nach jedem Schalten vergleicht IQLight, was die Lampen zeigen sollen, mit dem, was sie wirklich zeigen: an oder aus, Helligkeit und Lichtfarbe. Hat eine Lampe den Befehl nicht oder nur zum Teil übernommen, bekommt sie ihn noch einmal. Das gilt für alle Lampen und Relais und für alles, was IQLight schaltet: Bewegung, Schalter, Grundlicht, Tagesverlauf und Modi. Einstellen musst du nichts.

- **Nur bei Abweichung:** Lampen, die folgen, bekommen keinen zweiten Befehl. Verglichen wird kurz nach dem Schalten und danach noch etwa 4 Minuten lang bei jeder neuen Meldung der Lampe.
- **Im Protokoll steht es:** „Abgleich: Stehlampe zeigt 98 %, 4400 K statt 1 %, 2200 K → erneut gesendet“. Nach drei vergeblichen Versuchen steht dort „reagiert nicht“.
- **Von Hand gewinnt:** Schaltet jemand anderes die Lampe, zum Beispiel per App, Sprache, Schalter oder eine andere Automatisierung, lässt IQLight sie in Ruhe. Das gilt auch für die Hue-App und Schalter direkt an der Bridge.
- **Eine Ausnahme:** Hue-Lampen gehen manchmal mit ihrem alten Licht an. Stellt jemand in den ersten 4 Minuten nach dem Einschalten an Home Assistant vorbei bei einer einzelnen Lampe genau dieses alte Licht ein, sieht das genauso aus. Dann sendet IQLight einmal erneut und danach nicht mehr. Nach einem Neustart von Home Assistant kennt es das alte Licht noch nicht, dann gilt das einmal für jedes andere Licht.
- **Hue meldet spät:** Die Hue-Bridge meldet zuerst, was die Lampe zeigen sollte, und bemerkt einen Fehler oft erst nach bis zu 2 Minuten. So lange kann auch die Korrektur dauern.
- **Grenzen:** Szenen verraten ihre Werte nicht. IQLight wiederholt sie deshalb nur, wenn eine Lampe auf ihr altes Licht zurückfällt. Bei WLED-Presets prüft es seit v0.65.0, ob der Streifen das Preset geladen hat.
- Kombi-Leuchten hinter einem Vorschalt-Schalter bekamen warmes Licht bisher mehrfach hintereinander gesendet, wenn sie so warm gar nicht leuchten können. Das ist behoben.

## Helligkeit je Lampe angleichen (v0.41.0)

Leuchten manche LED-Streifen bei gleicher Einstellung heller als andere, gleichst du sie im Raum an: **Räume → Modus-Regeln → Helligkeit je Lampe angleichen**. Dort hat jede Lampe ihre eigenen Regler.

- **Testlicht für den ganzen Raum:** Alle Lampen gehen auf dieselbe Helligkeit (10, 40 oder 80 %) und denselben Weißton. Schiebst du einen Regler, ohne dass es an ist, geht es von selbst an. Die Lampe ändert sich beim Schieben sofort mit.
- Regle am besten die hellere Lampe herunter. Über 100 % hilft nur bei gedimmtem Licht.
- Lampen hinter einem Vorschalt-Schalter bekommen Strom und kommen nach, sobald sie erreichbar sind.
- Der Tagesverlauf wartet während des Vergleichs und bis 2 Minuten danach. Dann bekommt Licht, das per Bewegung an ist, wieder seine normalen Werte.
- Die Korrektur gilt in jedem Modus, wenn IQLight die Helligkeit vorgibt. Hue-Szenen und WLED-Presets bleiben, wie sie sind. Es sind dieselben Werte wie bei „Korrektur & Live-Abgleich“ unter **Kombi-Leuchten**, vorhandene Korrekturen bleiben erhalten.

## Licht in 5 Sekunden aus (v0.40.0)

In der **Übersicht** steht neben „Per Bewegungsmelder an“ ein kleiner Knopf mit durchgestrichenem Bewegungsmelder. Ein Tipp verkürzt den laufenden Timer auf **5 Sekunden**, danach geht das Licht aus oder zurück auf das Grundlicht.

- Das gilt nur für dieses eine Mal, die eingestellte Zeit bleibt. Bei neuer Bewegung, auch während der 5 Sekunden, bleibt das Licht an und die normale Zeit gilt wieder.
- Sieht der Melder beim Tippen noch jemanden, beginnen die 5 Sekunden, sobald er niemanden mehr sieht.
- Das Abdunkeln vor dem Ausschalten entfällt dabei. Hat ein Raum mehrere Lichtgruppen, wirkt der Knopf nur auf seine eigene.

## „Licht aus“ wartet, bis niemand mehr da ist (v0.39.0)

Schaltest du das Licht am Lichtschalter **aus**, sind die Bewegungsmelder nicht mehr nur eine feste Zeit gesperrt. Sie schalten erst wieder, wenn sie **X Minuten am Stück niemanden gesehen haben**. Jede Bewegung startet die Zeit neu. Wer im Raum bleibt, behält es also dunkel, und wer später wieder hereinkommt, bekommt Licht.

- Nach **„Licht an“** bleibt das manuell eingeschaltete Licht ebenfalls so lange unter Schalterkontrolle, bis für die eingestellte Zeit keine Bewegung erkannt wurde. Danach übernimmt die normale Bewegungsautomatik. Beide Zeiten stellst du getrennt ein: **Räume → Modus-Regeln → Lichtschalter / Taster**, je Raum oder je Schalter, und in den Globalen Vorgaben. `0` schaltet die Sperre ab.
- Nach dem Update gilt für „Licht aus“ dieselbe Minutenzahl, die bisher als Pause eingestellt war.
- Es zählen die Melder, die diese Lampen schalten und im Modus nicht abgeschaltet sind. Verliert ein Melder die Verbindung, läuft die Zeit weiter, damit der Raum nicht für immer gesperrt bleibt.
- Die Raumkarte zeigt „Nach „Aus“ gesperrt, noch Bewegung“ oder die Uhrzeit, ab der die Melder wieder schalten. **Fortsetzen** hebt die Sperre sofort auf, ebenso ein Moduswechsel oder ein Neustart von Home Assistant.
- Der Schalter **Alle Leuchten** und Apps sperren weiterhin nichts.

## Großes Bild in der Übersicht (v0.38.2)

Das große Banner mit dem Bild steht jetzt auf dem Reiter **Übersicht**. **Modi** hat wie alle anderen Reiter das flache Banner.

## Aufgeräumtes Banner (v0.38.1)

Im Banner stehen nur noch der Modus und **Alle Leuchten**. Der Status der externen Automatik, die Uhrzeit der letzten Schaltung und der Knopf „Rückgängig“ sind dort weg. Den vorherigen Zustand stellst du über die Lovelace-Karte oder die Aktion `iqlight.restore_previous` wieder her. Wann was geschaltet wurde, steht im **Protokoll**.

## Licht an, solange offen ist (v0.38.0)

Für Fenster und Türen gibt es jetzt **„Auf: Licht an, Zu: Licht aus“**, zum Beispiel für die Dachbodenluke oder die Tür zur Abstellkammer. Du findest es unter **Räume → Modus-Regeln → Fenster / Türen**, für den ganzen Raum oder für einen einzelnen Kontakt, und in den Globalen Vorgaben.

- Das Licht bleibt an, bis wieder geschlossen ist. Der Raum braucht keinen Bewegungsmelder, und Nachlaufzeit, Zeitfenster und Helligkeitsgrenze der Bewegungsregeln gelten hier nicht. Wie das Licht aussieht, kommt wie bei Bewegung aus dem Raum (Tagesverlauf, Szene) oder aus einer eigenen Szene für den Kontakt.
- Bei mehreren solchen Kontakten geht das Licht aus, wenn der letzte geschlossen ist. Hat der Raum ein Grundlicht, kommt danach das Grundlicht.
- Sieht ein Bewegungsmelder im Raum beim Schließen noch jemanden, bleibt das Licht an und geht dann wie bei Bewegung aus. Licht, das der Modus selbst eingeschaltet hat, bleibt ebenfalls an.
- Verliert der Kontakt die Verbindung, während offen ist, bleibt das Licht an.

Die bisherige Auswahl „Beim Öffnen Licht an (wie Bewegung)“ heißt jetzt **„Auf: Licht an, aus nach Zeit“** und arbeitet wie vorher. Unter der Auswahl steht, nach wie vielen Minuten das Licht ausgeht.

## Grundlicht in den Globalen Vorgaben (v0.37.0)

Das Grundlicht lässt sich jetzt auch einmal für alle Räume einstellen: **Räume → Globale Vorgaben → Grundlicht**, je Modus. Pro Raum wählst du in den Modus-Regeln **„Global“** oder **„Eigene“** wie bei den anderen Einstellungen.

- Global gelten Helligkeit, Lichtfarbe, Zeit, Bedingungen und Pause. Szenen, einzelne Lampen, ein eigenes Licht bei Bewegung und Melder zum Zurückholen gibt es nur unter „Eigene“.
- Die globale Vorgabe gilt nur für dimmbare Lampen. Relais wären voll an und bleiben deshalb aus.
- „Eigene“ beginnt mit den globalen Werten. Wechselst du zurück auf „Global“, merkt sich der Raum seine eigenen.
- Soll ein Raum kein Grundlicht haben, stelle ihn auf „Aus“.

Nach dem Update ist die globale Vorgabe ausgeschaltet. Räume, in denen das Grundlicht schon an ist, stehen auf „Eigene“ und behalten es.

## Grundlicht: schwaches Licht statt ganz aus (v0.36.0)

Räume können jetzt ein **Grundlicht** haben, zum Beispiel volles Warmweiß bei 1 %. Für IQLight zählt es als „aus“: Bewegungsmelder und Lichtschalter machen das Licht an wie immer, und überall, wo IQLight es sonst ausschalten würde, kommt das Grundlicht zurück. Du findest es pro Raum und Modus unter **Räume → Modus-Regeln → Grundlicht**. Nach dem Update ist es überall aus.

- **Licht:** Helligkeit und Weißton oder Farbe für alle Lampen, für einzelne Lampen auf Wunsch abweichend. Oder Szenen, bei mehreren Hue-Zonen eine je Zone. Reine Relais werden einfach eingeschaltet.
- **Zeit:** Von Sonnenuntergang bis Sonnenaufgang, auf Wunsch mit Versatz oder festen Uhrzeiten, oder **Immer, auch am Tag**.
- **Lichtschalter:** Bei Grundlicht macht der erste Druck hell, der nächste schaltet ganz aus, auch das Grundlicht. Es kommt zurück, sobald das nächste Mal Licht an war, zum Beispiel durch Bewegung. Mit **Erst am nächsten Abend wieder einschalten** bleibt es bis dahin aus. Bei Relais schaltet schon der erste Druck aus.
- **Erweitert:** Bedingungen („nur, wenn jemand zu Hause ist“), eine Pause („solange ein Partylicht läuft“), ein eigenes Licht bei Bewegung und Melder, die das Grundlicht sofort zurückholen.
- Setzt ein Modus beim Start schon ein eigenes Licht im Raum, bleibt das Grundlicht dort aus.
- Die Übersicht nennt oben alle Räume, in denen das Grundlicht an ist. Ist dort noch anderes Licht an, hat der Raum darunter zusätzlich seine Karte (v0.40.1). Im Protokoll steht als Auslöser „Grundlicht“.

## Modus in Automatisierungen auswählen (v0.35.0)

Die Aktion **„IQLight: Modus aktivieren“** (bisher „Profil aktivieren“) zeigt im Automatisierungs-Editor jetzt ein **Dropdown mit allen Modi** statt eines Textfelds für die ID. Neue, umbenannte und gelöschte Modi erscheinen dort von allein. Bei **„Bewegungsmelder im Raum pausieren / fortsetzen“** wählst du genauso den Raum aus.

In YAML gehen ID und Name, Groß-/Kleinschreibung und Leerzeichen spielen dabei keine Rolle. Die Auswahl im Dropdown speichert die ID und bleibt deshalb auch nach dem Umbenennen richtig; bei einem von Hand eingetragenen Namen musst du ihn dann anpassen.

## Modi sortieren (v0.34.0)

Unter **Modi** lassen sich die Karten jetzt wie bei den Räumen sortieren: das **Symbol** eines Modus anfassen, an die neue Stelle ziehen und loslassen. Die Reihenfolge wird sofort gespeichert und gilt überall, wo IQLight Modi auflistet, auch auf der Dashboard-Karte und in der Auswahl-Entität. Neue und duplizierte Modi stehen am Ende.

## Modus-Karten zeigen, was der Start bewirkt (v0.34.0)

Unter dem Namen eines Modus steht jetzt, was er beim Aktivieren global mit dem Licht macht, zum Beispiel **„Alle Lichter aus“**. Folgen nicht alle Räume, weil sie eine eigene Einstellung haben oder bei ausgeschaltetem Hauptschalter ihr Raumschalter aus ist, steht dort zum Beispiel **„Licht aus in 2 von 4 Räumen“**. Modi ohne Vorgabe zeigen **„Ändert beim Aktivieren kein Licht“** statt „Keine Lichter hinterlegt“.

## Beim Modus-Start global schalten (v0.33.0)

In den **Globalen Vorgaben** eines Modus steht jetzt ganz oben **„Beim Aktivieren des Modus“**: *Nichts ändern*, *Licht ausschalten* oder *Licht einschalten* (Helligkeit, dazu auf Wunsch ein Weißton oder eine Farbe). Die Vorgabe gilt für alle Räume, die dort auf **„Global“** stehen. Unter **„Eigene“** legst du für einzelne Räume etwas anderes fest, wie bisher auch eine Szene oder eine feste Lichtstimmung.

Nach dem Update ändert sich nichts von allein: Räume, für die schon etwas eingestellt war, stehen auf „Eigene“ und behalten es. Alle anderen stehen auf „Global“, und die Vorgabe ist zunächst „Nichts ändern“.

## „Freies Design“ löschbar (v0.33.0)

Der Modus **Freies Design** lässt sich jetzt wie jeder andere Modus löschen: **Modi → ⋯ → Löschen**. Dabei verschwindet auch der Schalter `switch.iqlight_freies_design`; Automatisierungen, die ihn nutzen, musst du anpassen. War der Modus gerade aktiv, gilt danach „Natürliches Licht“. Nur dieser Standardmodus bleibt vor dem Löschen geschützt.

## Bewegungslicht bei ausreichender Helligkeit ausschalten (v0.32.2)

Unter **Helligkeit** lässt sich global oder pro Raum festlegen, wie viele Sekunden der Lux-Wert über dem Einschaltgrenzwert liegen muss, bevor das Bewegungslicht ausgeht. IQLight verwendet denselben Sensor und Grenzwert wie beim Einschalten. Sinkt der Wert zwischendurch oder ist der Sensor nicht verfügbar, beginnt die Wartezeit von vorn. Ein leeres Feld deaktiviert die Abschaltung.

## Fehlerkorrektur für Bewegungszeitfenster (v0.32.1)

Außerhalb des eingestellten Bewegungszeitfensters übernimmt IQLight bereits eingeschaltetes Licht nicht mehr. Der Tagesverlauf passt bewegungsgesteuertes Licht nur innerhalb des Zeitfensters an. Ein laufender Ausschalt-Timer kann wie gewohnt auslaufen.

## Vorwärmen und „Strom aus“ für Vorschalt-Schalter (v0.32.0)

Manche LED-Controller hängen hinter einer geschalteten Steckdose und brauchen nach dem Einschalten 6–11 Sekunden. Ordne die Schalter unter **Raum bearbeiten → Vorschalt-Schalter** zu. Vorwärmen, Sperren und Abschaltzeit stellst du unter **Modus-Regeln → Vorschalt-Schalter** je Modus ein.

- **Vorwärmen bei Bewegung in:** Bewegung in anderen Räumen oder an einzelnen Meldern schaltet nur den Strom ein, kein Licht. Wer dann den Raum betritt, hat sofort Licht. Controller, die mit Strom von selbst leuchten, schaltet IQLight dabei wieder aus.
- **Nicht vorwärmen, wenn:** Bedingungen (Zustand einer Entität, z. B. Alarm `armed_night`) und ein Zeitfenster. Ist beides eingetragen, muss beides zutreffen. Bewegung oder ein Taster im Raum selbst schalten den Strom immer ein.
- **Strom aus nach X Minuten ohne Licht im Raum:** Die Zeit beginnt von vorn, wenn jemand vorwärmt, und läuft nicht ab, solange ein Melder zum Vorwärmen noch Bewegung meldet. Versorgt ein Schalter mehrere Räume, bleibt er an, bis alle dunkel sind. Leer = bleibt an, wie bisher.
- Die Regeln gelten in jedem Modus, aber nur, solange IQLight den Raum steuert (Haupt- oder Raumschalter AN). Die Raumkarte zeigt „Strom an bis …“, das Protokoll nennt den Auslöser „Vorschalt-Strom“.

**Licht nachholen:** „Warte auf X Geräte“ liefert das Licht nach, sobald eine Lampe erreichbar wird. Neu gilt das auch, wenn Home Assistant nach dem Einschalten noch den alten Zustand der Lampe zeigt, wenn der Strom kurz vorher schon anging und für einzelne Lampen einer Lichtgruppe. IQLight prüft dafür bis zu 15 Sekunden nach.

**Taster „Hell / zurück auf normal“:** Der erste Druck schaltet hell, der zweite holt das normale Licht zurück (Tagesverlauf, Szene oder Modus-Licht), statt auszuschalten. Danach sind die Bewegungsmelder wieder zuständig und schalten das Licht nach der eingestellten Zeit aus.

## Einzelne Schalter-Konfiguration bei mehreren Tasten (v0.31.2)

Hat ein Raum mehrere Lichtschalter oder Taster (z. B. ein Mehrfach-Wandtaster), zeigt IQLight unter **Eigene** jede Taste direkt als eigene Karte mit ihrem zugewiesenen Ziel-Licht und allen Aktionen an. Der gemeinsame Raum-Standard bleibt darunter einklappbar für Tasten ohne eigene Auswahl.

## Sofort-Zustandsvarianten (v0.31.0)

In den **Zustandsvarianten** eines Raums gibt es jetzt die Option **Sofort bei Zustandswechsel umschalten** (`apply_immediately`). Damit reagiert IQLight auch ohne neue Bewegung direkt auf den Zustandswechsel der Bedingung:

- **Bedingung wird wahr** (z. B. ein Spiegelschalter geht an): IQLight schaltet sofort die konfigurierte Szene/Farbe der Variante ein (unabhängig vom Lux-Grenzwert) und übernimmt die Nachlaufzeit der Variante.
- **Bedingung wird wieder falsch** (z. B. Spiegelschalter geht aus): Solange das Licht noch durch Bewegung/Variante an ist, schaltet IQLight sofort zurück auf die normale Raum-Szene (bzw. den Tagesverlauf) und stellt die normale Nachlaufzeit wieder her.
- Wurde das Licht bereits über einen Wandtaster oder extern ausgeschaltet, bleibt es aus.

## Szene „Natürliches Licht“ für Automatisierungen (v0.30.0)

Jeder IQLight-Raum mit Leuchten hat eine eigene Szene `scene.iqlight_naturliches_licht_<raum>`. Damit lässt sich der Tagesverlauf überall aufrufen: in Automatisierungen, Skripten, auf dem Dashboard oder per Sprache.

```yaml
action: scene.turn_on
target:
  entity_id: scene.iqlight_naturliches_licht_kuche
data:
  transition: 2 # optional, Überblendzeit in Sekunden
```

- Alle Leuchten des Raums gehen auf Helligkeit und Farbtemperatur von jetzt, mit den Anpassungen des Raums (eigene Werte, eigene Szene je Phase, feste Werte je Lampe). Nutzt der aktive Modus dort keinen Tagesverlauf, gelten die Anpassungen aus dem Modus „Natürliches Licht“.
- Danach folgt das Licht dem Tagesverlauf, bis es jemand ausschaltet. Wird eine einzelne Leuchte von Hand, per App oder Automatisierung anders eingestellt, bleibt sie so, die anderen folgen weiter. Ein erneuter Aufruf holt alle zurück. Abschaltbar im Reiter „Tagesverlauf“ (Nachführen).
- Die Szene funktioniert in jedem Modus und auch bei Hauptschalter oder Raumschalter AUS. Das Nachführen endet, wenn du IQLight für den Raum ausschaltest, in gesteuerten Räumen auch beim Moduswechsel, und bei einem Neustart von Home Assistant. Dann die Szene einfach neu aufrufen.
- Bewegungsmelder bleiben zuständig: Bei der nächsten Bewegung übernehmen sie das Licht wie jedes andere, das schon an war, und schalten es nach der eingestellten Zeit aus. Soll es anbleiben, die Melder vorher mit `iqlight.pause_room` pausieren.
- Das Protokoll nennt die Automatisierung, die die Szene aufgerufen hat.

## Licht-Hauptschalter im Banner (v0.29.0)

Oben im Banner schaltet **Alle Leuchten** auf jedem Reiter das Licht im ganzen Haus. Darunter steht, wie viele Leuchten gerade an sind.

- Ist irgendwo Licht an, schaltet ein Tipp **alles aus**. Ist alles aus, schaltet er **alles an**: in Räumen mit Tagesverlauf mit der Helligkeit und Farbtemperatur von jetzt, sonst mit dem letzten Wert der Lampe.
- Geschaltet werden alle Leuchten, die einem IQLight-Raum zugeordnet sind, auch bei Hauptschalter AUS. „Alles aus“ beendet auch jedes Gerätelicht. Vorschalt-Schalter schaltet er nicht mit aus.
- Bewegungsmelder bleiben aktiv: Nach „alles aus“ geht das Licht bei der nächsten Bewegung wieder an. Nach „alles an“ bleibt es wie nach einem Lichtschalter-Druck an, bis es jemand ausschaltet.
- Der Schalter oben rechts in der Kopfzeile ist weiterhin der **Hauptschalter** für IQLight selbst.

## Fehlerbehebungen nach kompletter Durchsicht (v0.28.1)

- **Licht geht zuverlässig wieder aus:** auch wenn eine Zustandsvariante (z. B. „Im Bett“) beginnt oder endet, während das Licht an ist, wenn die Leuchten eines Raums bearbeitet werden, wenn der aktive Modus gelöscht wird oder wenn „Modus-Licht wiederherstellen“ gewählt ist, der Modus für den Raum aber kein Licht vorgibt.
- **Modus-Licht bleibt an:** Nach einer Pause der Bewegungsmelder oder nach „Rückgängig“ schaltet die Bewegungsautomatik das vom Modus gesetzte Licht nicht mehr aus.
- **WLED-Presets** werden auch gesendet, wenn am WLED gerade kein Preset aktiv ist.
- **Licht-Korrekturen** gelten jetzt überall gleich (Taster mit Farbtemperatur, Soll-Ist-Abgleich beim Modusstart) und werden bei „Rückgängig“ und „Aktuelles Licht übernehmen“ nicht mehr doppelt angewendet.
- **Automatisch zurück auf Normal** reagiert nur noch auf einen echten Wechsel der Entität, nicht auf Attribut-Änderungen oder einen Neustart.
- **Taster:** Das Loslassen nach langem Druck (Zigbee2MQTT) zählt nicht mehr als zweiter Druck. Ein Fenster ohne Aktion schaltet beim Schließen kein Licht mehr ein.
- **Panel und Karte** verbinden sich nach einem Neustart von Home Assistant selbst wieder. Die Übersicht zeigt auch Lampen sofort, die per App oder Sprache geschaltet werden.

## Protokoll der letzten 7 Tage (v0.28.0)

Der Reiter **Protokoll** zeigt jede Schaltaktion von IQLight mit Uhrzeit, Raum, Auslöser (Melder, Taster, Fenster, Gerät, Modus, Tagesverlauf, Bedienung im Panel), aktivem Modus und allen geschalteten Geräten samt Helligkeit, Kelvin oder Farbe. Nicht erreichbare Geräte und Fehler sind rot markiert.

- Filter nach Raum, Auslöser und Tag, dazu eine Suche nach Lampe, Melder oder Raum.
- Einträge bleiben 7 Tage gespeichert, auch über einen Neustart von Home Assistant hinweg. Ältere werden automatisch gelöscht. Gespeichert wird lokal in `.storage`, gebündelt höchstens alle 30 Sekunden.
- Nicht enthalten sind Lampen, die Home Assistant, eine App oder ein Schalter ohne IQLight schaltet (Ausnahme: Kombi-Leuchten, weil IQLight deren Kanäle steuert), und Bewegungen, bei denen IQLight nichts geschaltet hat.

## Stufenloser Tagesverlauf nach Sonnenstand (v0.17.0)

- Die Phase **Tag** folgt jetzt der Sonnenhöhe (aus Breiten-/Längengrad von Home Assistant): mittags der Höchstwert (100 %, 4600 K), zum Horizont hin der Horizontwert (80 %, 3100 K). Mittags wird immer der Höchstwert erreicht, im Winter wie im Sommer. Jede Phase kann „Fest“ oder „Nach Sonnenstand“ sein.
- Feste Phasen gleiten weich bis zur nächsten Phase (z. B. 21:00 genau zwischen Abend und Spätabend). Die Nacht hält ihren Wert und springt um 06:00 auf Morgens; je Phase abschaltbar.
- Per Bewegung eingeschaltete Lichter werden alle 5 Minuten nachgeführt (einstellbar), aber nur bei spürbarer Änderung (ab 2 % oder 50 K).
- Der Reiter „Tagesverlauf“ zeigt die exakten Werte von jetzt und die Sonnenhöhe.

## Tagesverlauf „Natürliches Licht“ (v0.16.0)

IQLight führt Helligkeit und Farbtemperatur selbst über den Tag, für jede Lampe mit Kelvin (Hue, Kombi-Leuchten, WLED, Dimmer). Der Hue-Szene muss niemand mehr hinterherlaufen.

- **Reiter „Tagesverlauf“:** ein globaler Tagesplan mit Phasen (Standard: Morgens 06:00, Tag 09:00, Nachmittag = Sonnenuntergang + 4 min, Abend = Sonnenuntergang + 34 min aber frühestens 20:00, Spätabend 22:00, Nacht 00:00). Start per Uhrzeit, Sonnenauf-/untergang ± Minuten (optional frühestens/spätestens) oder `input_datetime`-Helfer. Je Phase Helligkeit + Kelvin, Anzeige der aktiven Phase und Test-Knopf.
- **Je Modus und Raum:** „Bei Bewegung → Tagesverlauf“ (auch in den Globalen Vorgaben). Dann schaltet Bewegung alle Lampen auf die aktive Phase. Pro Raum anpassbar: Helligkeit gegenüber Plan (%), eigene Helligkeit/Kelvin je Phase, eigene Szene je Phase (z. B. Garderobe) und feste Werte je Lampe (WLED-Preset, RGBW-Farbe).
- **Nachführen:** Lichter, die per Bewegung an sind, folgen beim Phasenwechsel sanft (Überblendzeit einstellbar). Nach einem Lichtschalter-Druck bleibt das Licht, wie es ist.
- **Kombi-Leuchten:** neue Kanal-Mischung „volle Helligkeit“ (Standard): 90 % bei 4600 K = 90 % Warm + 90 % Kalt. Die alte „konstante Leistung“ ist je Leuchte wählbar.

## Räume sortieren (v0.15.0)

Am schnellsten geht es, das Raumsymbol auf der Karte anzufassen und an die neue Stelle zu ziehen. Alternativ unter **Räume → Räume sortieren** einen Raum auswählen und anschließend auf die gewünschte Einfügeposition tippen. Mit **Reihenfolge speichern** gilt die Reihenfolge dauerhaft. Über **Abbrechen** bleiben die bisherigen Positionen erhalten.

## Leuchten pro Bewegungsmelder, Taste und Gerät zuweisen

Unter **Raum bearbeiten** ordnest du die Geräte und Sensoren dem Raum zu. Öffne danach **Modus-Regeln → Leuchten zuweisen**, wähle die Leuchten pro Auslöser und tippe auf **Für Modus speichern**. In der Ansicht **Modi** findest du dieselbe Einstellung beim jeweiligen Raum.

Beispiel für einen Hauswirtschaftsraum mit drei Leuchten:

| Auslöser | Zugewiesene Leuchten |
|---|---|
| Bewegungsmelder | Deckenleuchte |
| Taste 1 | Deckenleuchte |
| Taste 2 | Beide Nischenleuchten |

Der Nachlauf der Deckenleuchte lässt die Nischen an. Ein Tastendruck pausiert die Bewegungsautomatik nur für die gemeinsam gesteuerten Leuchten. Steuern zwei Melder dieselbe Leuchte, beginnt ihr Nachlauf erst, wenn beide keine Bewegung mehr melden.

- Für Melder und Taster ist **Alle im Raum** die Voreinstellung. Für neue Geräte ist **Keine Leuchte** voreingestellt. Ein Klick auf eine einzelne Leuchte startet die eigene Auswahl. Erneutes Anklicken entfernt die Leuchte. Bei **Keine Leuchte** schaltet dieser Auslöser nichts.
- Zur Auswahl stehen Lichtentitäten und als Licht verwendete Schalter. Eine Home-Assistant-Lichtgruppe schaltet alle ihre Mitglieder. Für einzelne Lampen füge diese separat hinzu. Vorschalt-Schalter, Fensterregeln und der Modusstart bleiben raumweit.
- Home-Assistant-Szenen lassen sich nur vollständig aufrufen. Bei begrenzter Auswahl führt IQLight eine Szene nur aus, wenn ihre gemeldeten Mitglieder auf die betroffenen Leuchten beschränkt sind. Andernfalls schaltet es bei Bewegung oder Tastendruck direkt ein und bei der Aus-Aktion „Szene“ direkt aus. Beim Wiederherstellen werden nur passende Modus-Einträge übernommen und unpassende Szenen übersprungen.

## Bedienung ab v0.13.0

- Unter **Modi** siehst du den aktiven Modus. Die Suche filtert nach Name und Beschreibung.
- **Aktivieren** wendet einen Modus direkt an. Über das **Dreipunktmenü** einer Karte kannst du den Modus bearbeiten, duplizieren oder eigene Modi löschen.
- Unter **Räume** öffnet **Modus-Regeln** die Regeln des Raums. Zum Bearbeiten oder Löschen des Raums öffnest du das Dreipunktmenü.
- Auf jeder Raumkarte steht, was im aktiven Modus von „Global“ abweicht, z. B. **Grundlicht: Eigene | sonst Global**. Weicht nichts ab, steht dort **Alles Global**.
- Der **Hauptschalter** bleibt beim Scrollen oben rechts erreichbar. Ist er aus, kannst du über **Raumschalter** einzelne Räume freigeben.
- Auf schmalen Bildschirmen heißen die Tabs für Tagesverlauf und Kombi-Leuchten **Tag** und **Kombi**.

## Funktionen

### Globale Vorgaben & Global / Eigene je Kategorie

Jeder Modus definiert jetzt klar vier **Globale Vorgaben**: **Bewegungsmelder**, **Helligkeit** (inkl. globalem Helligkeitssensor für alle Räume), **Lichtschalter / Taster** und **Fenster / Türen**.

In den Raum-Regeln gibt es keinen versteckten „Eigene Raum-Regeln“-Haken mehr: Jede Kategorie steht direkt in ihrem eigenen Kasten mit einem klaren **`Global | Eigene | Aus`**-Schalter – inklusive 1-Klick-Button, falls Bewegungsmelder im gewählten Modus global aus sind.

### Smart Delivery (ohne blinde Wartezeiten)

Statt starrer `delay`-Timer schaltet IQLight **event-gesteuert**:

- **Sofort schalten (0 ms):** Alles, was bereits erreichbar ist, reagiert sofort – Vorschalt-Schalter gehen parallel an, ohne andere Lampen auszubremsen.
- **Event-Nachlieferung:** Geräte, die noch `unavailable` sind (z. B. WLED/Shelly nach Kaltstart), werden im Event-Bus beobachtet und **sofort** in dem Moment nachgeliefert, in dem sie online kommen.
- **Kein Geisterlicht (Last Write Wins):** Ein neuer Befehl, Aus-Schalten, Bewegungsende oder Moduswechsel verwirft offene Nachlieferungen sofort.
- **Soll/Ist-Prüfung & sanftes Aufwecken:** Springt ein frisch gebootetes Gerät kurz auf seinen Einschalt-Standard zurück, korrigiert IQLight gezielt nur dieses Gerät. Bleibt ein Gerät hinter einem Vorschalt-Schalter offline, stößt IQLight `homeassistant.update_entity` an.
- **Sauberer Abbruch & Live-Status:** Dauerhaft nicht erreichbare Geräte werden nach 60 s übersprungen; solange ein Raum wartet, zeigt die Raum-Karte das Live-Badge *„Warte auf X Gerät(e)“*.

### Vorschalt-Schalter (Strom vor Licht)

Viele Lampen oder LED-Controller hängen hinter einem Relais oder einer schaltbaren Steckdose (z. B. `switch.pergola`). Dafür gibt es im Raum-Editor den eigenen Slot **Vorschalt-Schalter**: Sie werden beim Einschalten von Licht, Szene oder Modus automatisch **vorher** eingeschaltet, bleiben aber bei „Licht aus“ (Bewegungsende, Schalter-Aus, Fenster oder Modus „Aus“) **an**. Mit **Strom aus nach X Minuten ohne Licht im Raum** gehen sie später von selbst aus, mit **Vorwärmen** schon vorher an (siehe oben, v0.32.0).

### Bei Bewegung → Bei keiner Bewegung (z. B. Szene A → Szene B)

In jedem Modus und Raum (und optional pro einzelnem Bewegungsmelder) kannst du jetzt getrennt festlegen, was **bei Bewegung** passiert und was **bei keiner Bewegung** folgt:

- **Lichter ausschalten** (klassisches An → Aus)
- **Szene aktivieren** (z. B. `Haus Vorne`: `Hell` → `Gedimmt` – funktioniert auch, wenn die Grundszene schon an ist)
- **Modus-Licht wiederherstellen** (kurz aufhellen, danach zurück auf die feste Stimmung/Szene des Modus; gibt der Modus für den Raum kein Licht vor, geht es aus)
- **An lassen (nichts ändern)**

### Hauptschalter (An / Aus)

Mit dem **Hauptschalter** (oben im IQLight-Panel, auf der Lovelace-Karte und als `switch.iqlight_hauptschalter` in Home Assistant) schaltest du IQLight komplett **AN** oder **AUS** – perfekt, um erst alles in Ruhe zu konfigurieren, zwischendurch zu testen und bei Bedarf sofort wieder stillzulegen. Wenn der Hauptschalter **AUS** ist, werden keine Bewegungsmelder, Lichtschalter, Fenster oder Modi automatisch ausgeführt und keine externen Automatisierungen gesperrt; der Einzel-Raum-„Live testen“-Button bleibt verfügbar.

### Raumschalter (Umbauphase)

Zu jedem Raum gibt es einen **Raumschalter** (im Panel unter dem Hauptschalter-Hinweis und an jeder Raum-Karte, auf der Lovelace-Karte und als `switch.iqlight_raumschalter_<raum>`).

- **Hauptschalter AN:** IQLight steuert alle Räume, die Raumschalter verschwinden (die HA-Entitäten sind dann „nicht verfügbar“).
- **Hauptschalter AUS:** Jeder Raumschalter wirkt einzeln. Räume mit Raumschalter **AN** reagieren auf Bewegungsmelder, Lichtschalter und Fenster nach dem aktiven Modus, alle anderen bleiben bei deinen alten Automationen. So stellst du Raum für Raum um. Modi kannst du auch jetzt aktivieren (Teilbetrieb): Sie schalten dann nur Lampen in Räumen mit Raumschalter AN, externe Blocker-Helfer werden dabei nicht angefasst.

### Modi statt hunderter Automationen

IQLight ist die eine Stelle, die entscheidet, was das Licht in jedem Raum tut. Statt einer Automation pro Bewegungsmelder plus Blocker-Helfern wählst du einen **Modus**:

| Modus | Standardverhalten |
|---|---|
| **Natürliches Licht** | Alltag: Bewegungsmelder schalten pro Raum die hinterlegte (Hue-)Szene, Lichtschalter schalten hell und pausieren die Bewegung 10 min |
| **Besuch abends** | Feste Lichtstimmung, Bewegungsmelder und Schalter ruhen |
| **Besuch draußen** | Garten/Terrasse fest, innen läuft die Bewegung weiter |
| **Halloween**, **Weihnachten**, **Geburtstag**, **Silvester** | Feste Lichtstimmung pro Raum, keine Bewegungsmelder, Schalter gesperrt |
| **Freies Design** | Nichts wird geschaltet, Schalter schalten an/aus |

Alle Modi sind frei bearbeitbar und bis auf **Natürliches Licht** löschbar, eigene Modi kommen über **„Neuer Modus“** oder die Aktion `iqlight.capture_profile` dazu.

### Räume

Im Tab **Räume** bekommt jeder Raum einen eigenen farbig markierten Kasten mit:

- **Lichtern & Presets** (Hue-Gruppen, Hue-Einzellampen, WLED inkl. Presets, Shelly, Matter, andere Lampen) – mit Live-Suche, Bereichs- und Geräte-Typ-Filtern
- **Vorschalt-Schaltern** (Strom-Relais/Steckdosen vor Lampen oder LED-Controllern – gehen vor dem Licht an und bleiben an, wenn kein „Strom aus nach“ eingestellt ist)
- **Lichtschaltern / Tastern** (Hue-Dimmer-`event`-Entitäten, Shelly-Inputs, Homematic, Zigbee2MQTT-`*_action`-Sensoren, Taster …)
- **Bewegungsmeldern** (auch Gruppen ohne `device_class`), **Fenstern / Türen** und optional einem **Helligkeitssensor**

„Aus HA-Bereichen anlegen“ erstellt die Räume automatisch aus deinen Home-Assistant-Bereichen – ohne Smart-Plugs oder System-Events mitzunehmen, und WLED/Shelly/Matter bleiben neben einer Hue-Gruppe erhalten.

Über **„Modus-Regeln“** direkt an jeder Raum-Karte kannst du einen Raum über alle Modi hinweg einstellen, ohne zwischen Tabs zu springen.

### Pro Modus und Raum einstellbar

- **Beim Aktivieren des Modus:** global für alle Räume oder je Raum eigen: nichts ändern, Licht aus, Licht an (Helligkeit, Weißton oder Farbe), je Raum zusätzlich Szene aktivieren oder eine feste Lichtstimmung (Helligkeit, RGB-Farbe, Kelvin + W/N/K-Schnelltasten, Effekte, WLED-Presets & Szenen – mit **Live-Test** und 1-Klick-Übernahme des aktuellen Raumlichts)
- **Bewegungsmeldern:** an/aus, Szene bei Bewegung oder **eigene Helligkeit und Lichtfarbe je Lampe**, Aktion bei **keiner** Bewegung (aus, Szene B, Modus-Licht wiederherstellen oder an lassen) nach X Minuten, **nur bei Dunkelheit** (`sun.sun`), **Zeitfenster** (auch über Mitternacht), nur unter X Lux – und **jeder einzelne Melder** abschaltbar oder mit eigener Szene, Aus-Aktion/-Szene, Nachlaufzeit, Lux-Grenze und Dunkelheitsregel
- **Lichtschalter:** nichts tun (gesperrt), an/aus, hell (nochmal = aus), aus, Szene (nochmal = aus) oder Modus-Licht wiederherstellen; nach „Licht an“ und „Licht aus“ die Bewegungsmelder erst nach der jeweils eingestellten Ruhezeit freigeben – **jeder Schalter einzeln** sperr- und konfigurierbar (mit eigenem Debounce pro Taste und korrekter Filterung von Release-/Repeat-Events)
- **Gerätelicht:** ausgewählte Leuchten hell, solange ein Gerät läuft oder seine Tür offen ist, mit Vorrang vor allem anderen im Raum
- **Fenster / Türen offen:** keine Auswirkung, Bewegungsmelder ignorieren, Licht aus, **Licht aus & Bewegung sperren** oder Licht an (solange offen oder für eine feste Zeit) – auch **jedes Fenster einzeln** einstellbar
- Jeder Modus hat **Standardregeln für alle Räume**, einzelne Räume können **eigene Regeln** bekommen; bestehende Modi lassen sich mit **„Duplizieren“** schnell als Vorlage nutzen

> Hinweis: Schalter, die direkt mit ihren Lampen gekoppelt sind (z. B. Hue-Dimmer in der Hue-App), kann IQLight nicht physisch sperren. Dafür gibt es die Aktion „Licht des Modus wiederherstellen“, die das Partylicht sofort zurückholt.

### Weiterhin enthalten

- **Licht übernehmen:** Lichter frei einstellen und in den Regeln eines Raums als feste Lichtstimmung übernehmen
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
| `scene.iqlight_naturliches_licht_<raum>` | Schaltet den Raum auf den Tagesverlauf „Natürliches Licht“, z. B. aus einer Automatisierung |
| `switch.iqlight_hauptschalter` | Hauptschalter (AN/AUS): pausiert alle Reaktionen & Sperren, während du konfigurierst oder pausierst |
| `switch.iqlight_raumschalter_<raum>` | Raumschalter pro Raum: nur bei Hauptschalter AUS verfügbar, schaltet IQLight für diesen einen Raum an |
| `switch.iqlight_freies_design` | 1-Klick-Schalter für *Freies Design* (Automatik sperren ohne Lichtwechsel), nur solange es den Modus gibt |

## Installation

IQLight braucht Home Assistant 2025.12 oder neuer. Nach der Installation arbeitet es ohne Konto und ohne Internetverbindung.

**Mit dem Marketplace von Home Assistant** (ab 2026.12):

1. **Einstellungen → Marketplace** öffnen und oben rechts **Über Link hinzufügen** wählen
2. `https://github.com/marcohildebrandtmail-hub/IQLight` einfügen, **IQLight** installieren und Home Assistant neu starten. Der Marketplace verlangt dafür einmalig eine Verbindung mit GitHub
3. Unter **Einstellungen → Geräte & Dienste → Integration hinzufügen** nach **IQLight** suchen und hinzufügen

**Mit HACS:** Unter **HACS → Benutzerdefinierte Repositories** dieselbe Adresse mit der Kategorie **Integration** hinzufügen, danach weiter wie oben.

Beim Hinzufügen fragt IQLight nichts ab. Danach steht **IQLight** in der Seitenleiste. Nur Administratoren sehen die Seite. Die Dashboard-Karte dürfen alle benutzen, die in Home Assistant schalten dürfen.

## Einrichtung

Alles wird auf der Seite **IQLight** eingestellt, YAML ist nicht nötig.

1. **Räume:** Räume anlegen oder mit **Aus HA-Bereichen anlegen** übernehmen, dann Lampen, Bewegungsmelder, Schalter und Fenster zuordnen.
2. **Modi:** Im Modus **Natürliches Licht** in den Globalen Vorgaben festlegen, was Bewegungsmelder, Helligkeit, Schalter und Fenster tun. Ein Raum folgt ihnen (**Global**), bekommt je Kasten **Eigene** Regeln oder keine (**Aus**).
3. **Tagesverlauf:** Helligkeit und Farbtemperatur für die Tageszeiten einstellen.
4. **Alte Automatisierungen ausschalten:** Schalte die alte Bewegungsmelder-Automatisierung eines Raums aus, sobald IQLight ihn übernimmt. Mit dem [Raumschalter](#raumschalter-umbauphase) geht das Raum für Raum.
5. **Weitere Modi**, zum Beispiel für eine Party, mit **Neuer Modus** anlegen. In den Regeln eines Raums übernimmt **Aktuelles Licht des Raums übernehmen** das Licht, wie es gerade ist.

Die Karte **IQLight Lichtprofile** steht beim Bearbeiten eines Dashboards unter **Karte hinzufügen**. In YAML:

```yaml
type: custom:iqlight-card
title: Lichtprofile
```

## Aktionen für Automatisierungen

Raum und Modus wählst du in der Oberfläche aus einer Liste. In YAML gehen Name oder ID.

| Aktion | Felder | Was sie tut |
|---|---|---|
| `iqlight.activate_profile` | `profile_id` (nötig), `transition` in Sekunden, 0 bis 30 | Startet einen Modus |
| `iqlight.reset_normal` | `restore_previous`, normal aus | Geht zurück zu **Natürliches Licht**, auf Wunsch mit dem Licht von vorher |
| `iqlight.restore_previous` | keine | Stellt das Licht von vor dem letzten Moduswechsel wieder her |
| `iqlight.pause_room` | `room_id` (nötig), `minutes`, 1 bis 720, normal 30 | Bewegungsmelder des Raums ruhen so lange |
| `iqlight.resume_room` | `room_id` (nötig) | Beendet die Pause sofort |
| `iqlight.capture_profile` | `name` (nötig), `profile_id` zum Überschreiben, `areas`, `include_off` (normal aus), `include_presets` (normal an), `lock_automations` | Speichert das Licht, wie es gerade ist, als Modus |

Beispiel: Freitags um 20 Uhr startet ein Modus, aber nur, wenn jemand zu Hause ist.

```yaml
alias: Filmabend am Freitag
triggers:
  - trigger: time
    at: "20:00:00"
conditions:
  - condition: time
    weekday: fri
  - condition: numeric_state
    entity_id: zone.home
    above: 0
actions:
  - action: iqlight.activate_profile
    data:
      profile_id: Filmabend
      transition: 5
```

## Woher IQLight seine Werte hat

IQLight fragt keine Geräte ab. Home Assistant meldet jede Änderung an Lampen, Meldern, Schaltern und Fenstern, und IQLight reagiert sofort darauf. Nur der Tagesverlauf wird jede Minute neu berechnet. IQLight arbeitet mit jeder Lampe, die in Home Assistant eine `light`- oder `switch`-Entität hat, zum Beispiel Hue, WLED, Shelly, Matter oder Zigbee.

## Hilfe bei Problemen

**Das Licht geht bei Bewegung nicht an.** Die Raumkarte in der **Übersicht** zeigt, was der Raum gerade tut und was zuletzt passiert ist. Häufige Gründe: Der Hauptschalter ist aus, der Raum ist pausiert, ein Fenster ist offen, es ist zu hell oder der Modus sperrt die Bewegungsmelder.

**Das Licht geht an oder aus und niemand weiß, warum.** Im **Protokoll** steht jede Schaltung der letzten 7 Tage mit Auslöser. Steht sie dort nicht, war es nicht IQLight, sondern zum Beispiel eine alte Automatisierung.

**Eine Lampe folgt nicht.** Steht sie in Home Assistant auf **Nicht verfügbar**, schaltet IQLight sie nach, sobald sie innerhalb einer Minute wieder da ist. Unter **Einstellungen → Reparaturen** steht, wenn IQLight etwas verwendet, das es nicht mehr gibt.

**Eine Hue-Szene lässt andere Lampen mit angehen.** Hue-Szenen gelten immer für ihre ganze Hue-Zone. Lege in der Hue-App eine Zone nur mit den gewünschten Lampen an.

**Nach einem Update sieht die Seite alt aus.** Die App einmal ganz schließen und neu öffnen, im Browser mit Strg + F5 neu laden.

Hilft das nicht, lade unter **Einstellungen → Geräte & Dienste → IQLight** über die drei Punkte die **Diagnosedaten herunter** und [melde das Problem](https://github.com/marcohildebrandtmail-hub/IQLight/issues). In der Datei stehen die Namen deiner Räume, Lampen und Modi. Sieh sie dir vorher an, denn Meldungen auf GitHub sind öffentlich.

## Bekannte Grenzen

- Schalter, die direkt mit ihrer Lampe verbunden sind, zum Beispiel ein Hue-Dimmer in der Hue-App, kann IQLight nicht sperren.
- Die Helligkeit je Lampe gilt nicht für Hue-Szenen und WLED-Voreinstellungen, weil dort die Lampe selbst die Werte kennt.
- Ist eine Lampe schon an, wenn Home Assistant neu startet, geht sie erst nach der nächsten Bewegung wieder von selbst aus.
- Eine Szene für den ganzen Raum schaltet auch einen Streifen, der gerade das Preset eines Geräts zeigt. IQLight lädt danach wieder das Preset, das er vorher gezeigt hat. Hatte eine Automatisierung ihn ohne Preset verändert, ist es das Preset des Geräts.
- IQLight lässt sich nur einmal hinzufügen.

## IQLight entfernen

1. Unter **Einstellungen → Geräte & Dienste → IQLight** die drei Punkte öffnen und **Löschen** wählen. Kam IQLight aus dem Marketplace, fragt Home Assistant gleich, ob es auch deinstalliert werden soll
2. Kam es aus HACS, dort entfernen. Danach Home Assistant neu starten
3. Die Karte `custom:iqlight-card` aus deinen Dashboards nehmen und Automatisierungen mit `iqlight.`-Aktionen anpassen

Räume und Modi bleiben gespeichert, damit sie nach einem neuen Hinzufügen wieder da sind. Willst du auch sie löschen, entferne die Dateien `iqlight.configuration` und, falls vorhanden, `iqlight.configuration_backup` aus dem Ordner `.storage` deiner Home-Assistant-Konfiguration.

## Anzeigeraum je Leuchte

Unter **Räume → Menü des Raums → Anzeigeraum je Leuchte** können Administratoren eine Leuchte
oder ein WLED-Gerät in der Übersicht einem anderen Raum zuordnen. Das geht auch für
Automatisierungsräume. Jede Auswahl wird direkt gespeichert. „Automatisch“ hebt sie auf.

Beispielsweise erscheint das Torlicht im Hof, während die Innenbeleuchtung in der Garage bleibt.
Bewegungsmelder, Schalter, Profile und Zeitsteuerung bleiben im bisherigen Raum.
IQAlarm ab 2.24.1 und IQHome ab 0.6.1 übernehmen die Anzeigezuordnung.
