# Spezifikation: P1-Fehlerbehebungen und Strategie „EEG + Solarspitzen“

Stand: 12.12.2026 · Basis: `main` + Branch `claude/prognose-hausverbrauch`

## 1. Ziel

1. Die im Code-Review gefundenen P1-Fehler beheben, damit die Steuerung in allen
   Tageszeiten und Strategien sicher funktioniert.
2. Die EEG-Strategie um eine Planung für negative Börsenpreise erweitern
   (Solarspitzengesetz, gültig für Anlagen mit Inbetriebnahme ab 25.02.2025).
3. Einen neuen Konfigurationsschritt „Anlage & Tarif“ einführen.

Ausgangslage der Referenzanlage: fester Stromtarif, Inbetriebnahme Oktober 2025,
intelligentes Messsystem (iMSys, daher keine 60-%-Einspeisegrenze),
PV-Prognose über Forecast.Solar (zwei Dachflächen), Preise über Nordpool
(Viertelstunden, `raw_today`/`raw_tomorrow` mit Start/Ende).

## 2. P1-Fehlerbehebungen

### 2.1 Zentraler Entladeschutz für alle Strategien
Sungrow wendet das Leistungslimit auch auf das Entladen an. Eine Empfehlung
unterhalb der Mindest-Entladeleistung blockiert daher die Versorgung des Hauses.

- Nach jeder Strategie wird im Dispatcher geprüft: Gibt es **keinen PV-Überschuss**
  und liegt die Empfehlung unter `min_discharge_power`, wird sie auf
  `min_discharge_power` angehoben.
- Mit PV-Überschuss bleibt eine niedrige Empfehlung erlaubt (die PV deckt das Haus).
- Gilt für EEG, Netzdienlich, Eigenverbrauch und alle künftigen Strategien.

### 2.2 Prognose-Check nur tagsüber
Der globale Check „Prognose reicht nicht bis zum Ziel-SOC → Standard-Laden“ läuft
nur noch, wenn PV aktiv ist (≥ 200 W). Abends, nachts und morgens vor PV-Beginn
greifen wieder die eigentlichen Strategie-Zweige (Abend-/Morgenphase).

### 2.3 Fehlende Sensoren
- Pflicht-Sensoren: SOC, PV-Leistung, Hausverbrauch.
- Ist einer davon `unknown`, `unavailable`, nicht vorhanden oder ungültig, gilt
  der Zustand als „Sensoren nicht verfügbar“:
  - Begründung `sensors_unavailable`, Aktion `wait`,
    Empfehlung = `min_discharge_power` (sicherer Wert).
  - **Es wird nichts auf den Wechselrichter geschrieben.**
- Fehlende Prognose- oder Preissensoren sind kein Fehler (Wert 0 bzw. kein Preis).

### 2.4 Sonnenhöchststand statt fester 12:30 Uhr
Die netzdienliche Strategie zentriert das Ladefenster auf den heutigen
Sonnenhöchststand aus `sun.sun` (`next_noon`, ggf. minus ein Tag).
Fallback ohne Wert: 12:30 Uhr Ortszeit. Die Fensterlänge wird mit der
erreichbaren Ladeleistung berechnet: `min(max_power, max(PV-Überschuss, 500 W))`
statt immer mit `max_power`.

### 2.5 Zeitzonen
Alle Zeiten werden mit `homeassistant.util.dt` zeitzonenbehaftet in der in Home
Assistant eingestellten Zeitzone berechnet. Die aktuelle Zeit wird beim Einlesen
einmal bestimmt und dem Energiemodell übergeben (dadurch auch testbar).

### 2.6 Schreiben nur bei Änderung
Die Empfehlung wird nur geschrieben, wenn sie sich vom aktuellen Wert der
`number`-Entität unterscheidet. Der Service-Aufruf läuft mit `blocking=True`,
damit Fehler im Log landen.

## 3. Konfigurationsschritt „Anlage & Tarif“ (neuer Schritt 4)

| Feld | Typ | Pflicht | Bedeutung |
| --- | --- | --- | --- |
| `commissioning_date` | Datum | nein | Inbetriebnahme der PV-Anlage |
| `tariff_type` | Auswahl `fixed` / `dynamic` | ja (Standard `fixed`) | Art des Strombezugstarifs |
| `grid_price` | ct/kWh | nein | Bezugspreis (vorgesehen für spätere Auswertungen) |
| `feed_in_tariff` | ct/kWh | nein | Einspeisevergütung (vorgesehen für spätere Auswertungen) |

Abgeleitet: **Solarspitzen-Regeln aktiv**, wenn `commissioning_date ≥ 2025-02-25`.
Ohne Datum sind die Regeln aus (Verhalten wie bisher). Bestehende Einträge
behalten ihr Verhalten, bis der Schritt einmal ausgefüllt wurde.

`tariff_type` und die Preise haben in dieser Version noch keine Auswirkung auf die
Steuerung. Sie sind die Grundlage für eine spätere Strategie „Dynamischer Tarif“.

Außerdem erhalten die Übersetzungsdateien (`translations/de.json`, `en.json`) die
Texte des Einrichtungs- und Options-Dialogs, die bisher nur in `strings.json`
standen und von Home Assistant für Custom Integrations nicht gelesen werden.

## 4. Strategie „EEG + Solarspitzen“

Gilt nur bei Strategie „EEG-Vergütung optimieren“ **und** aktiven
Solarspitzen-Regeln. Ohne diese Regeln bleibt die EEG-Strategie unverändert.

### 4.1 Datenquellen
- **Preise:** Nordpool-Attribute `raw_today` und `raw_tomorrow`
  (Liste mit `start`, `end`, `value`). Ein Slot gilt als negativ bei `value < 0`.
  Fallback ohne `raw_*`: Liste `today`, gleichmäßig auf den Tag verteilt.
- **Stündliche PV-Prognose:** Über die Energie-Schnittstelle der Prognose-
  Integration (`energy`-Plattform, `async_get_solar_forecast`), die auch das
  Energie-Dashboard nutzt. Die Einträge werden über die konfigurierten
  „PV-Restenergie“-Sensoren gefunden; mehrere Dachflächen werden addiert.
  Funktioniert mit Forecast.Solar und allen Integrationen, die diese Schnittstelle
  anbieten (z. B. Solcast). Forecast.Solar legt die Energie einer Periode unter dem
  Zeitstempel ihres Endes ab, andere Anbieter unter dem Beginn; das wird
  berücksichtigt. Die Energie eines Viertelstunden-Slots wird anteilig aus der
  Stunde berechnet.
- **Hausverbrauch:** Mittelwert der letzten Stunde (aus `claude/prognose-hausverbrauch`).

### 4.2 Planung vor einem negativen Fenster
Wenn heute vor Sonnenuntergang noch negative Slots kommen und PV aktiv ist:

1. Für jeden kommenden negativen Slot den erwarteten Überschuss berechnen:
   `PV-Prognose im Slot − Hausverbrauch im Slot`, mindestens 0,
   höchstens `max_power × Slotdauer`.
2. Summe × Ladewirkungsgrad × Sicherheitsfaktor 0,8 = Reserve in kWh,
   umgerechnet in Prozent der Kapazität.
3. **Geplanter SOC vor dem Fenster** = `target_soc − Reserve`,
   begrenzt auf `[min_soc, target_soc]`.
4. Steuerung bis zum Fensterbeginn:
   - SOC ≥ geplanter SOC → nicht laden, PV wird zum noch positiven Preis
     eingespeist (`solar_peak_hold_for_negative_prices`).
   - SOC < geplanter SOC → gleichmäßig bis zum Fensterbeginn auf den geplanten
     SOC laden (`solar_peak_charge_until_negative`).
5. Ohne stündliche Prognose wird nicht zurückgehalten (keine Schätzung ins Blaue);
   es gilt die bisherige EEG-Logik.

### 4.3 Im negativen Fenster
Bei aktiven Regeln wird bis `target_soc` (statt bis zum Abend-Ziel) mit
`max_power` geladen (`negative_price_max_charge`).

### 4.4 Vorrangregeln (Reihenfolge im Dispatcher)
1. Sensoren nicht verfügbar → sicherer Wert, nicht schreiben.
2. Mindest-SOC-Schutz.
3. Prognose reicht nicht (nur bei aktiver PV) → Standard-Laden. Das ist mit 4.2
   vereinbar: Reicht die PV nicht zum Vollladen, nimmt der Akku ohnehin den
   gesamten Überschuss auf, also auch den im negativen Fenster.
4. Strategie (EEG: negativer Preis jetzt → Solarspitzen-Planung → Abendfenster →
   Abendziel → Abend/Morgen/Tag wie bisher).
5. Zentraler Entladeschutz (2.1).

### 4.5 Neue Sensoren
- `Geplanter SOC vor negativen Preisen` (%; leer, wenn keine Planung aktiv)
- `Nächster negativer Preis` (Zeitstempel des nächsten negativen Slots heute oder morgen; leer, wenn keiner bekannt ist)

## 5. Tests
Das Energiemodell ist reines Python. `EnergyData` wandert dafür nach `models.py`
(ohne Home-Assistant-Importe). Pytest-Tests decken mindestens ab:
Entladeschutz je Strategie, Prognose-Check nachts, fehlende Sensoren,
Sonnenhöchststand, Zurückhalten vor negativem Fenster, Laden im Fenster,
Verhalten ohne Solarspitzen-Regeln.

## 6. Aufräumen im Zuge der Änderungen
- `optimizer.py` (alte, ungenutzte Version) wird entfernt.
- `OptionsFlow` setzt `config_entry` nicht mehr selbst (seit HA 2025.12 Pflicht);
  `hacs.json` verlangt daher mindestens HA 2024.11.

## 7. Nicht Teil dieser Version
Dynamischer Tarif mit Netzladung, Wallbox-/Wärmepumpen-Kopplung, Akkuschonung
im Sommer, §14a. Die P3-Punkte aus dem Review (Geräte-Zuordnung, eindeutige IDs
pro Eintrag, Binärsensor, Manifest) folgen separat.
