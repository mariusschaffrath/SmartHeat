# 🔥 SmartHeat – Dielle & 4Heat Smart Heating System (iOS & Home Assistant)

[![Swift](https://img.shields.io/badge/Swift-6.0-orange.svg)](https://swift.org)
[![iOS](https://img.shields.io/badge/iOS-16.0%2B-blue.svg)](https://developer.apple.com/ios/)
[![macOS](https://img.shields.io/badge/macOS-14.0%2B-lightgrey.svg)](https://developer.apple.com/macos/)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-Custom%20Component-blue.svg)](https://www.home-assistant.io)
[![Protocol](https://img.shields.io/badge/Protocol-Dielle%202ways%20(Local%20%2B%20Cloud)-green.svg)](#-dielle-2ways-protokoll-architektur)
[![License](https://img.shields.io/badge/License-MIT-lightgrey.svg)](LICENSE)

**SmartHeat** ist ein professionelles, hochoptimiertes Smart-Heating-Ökosystem zur Steuerung und Überwachung von **Dielle & 4Heat** Pellet- und Kombiöfen (*z. B. Dielle Ghibli Kombi 10 kW*). Das Projekt umfasst eine native **SwiftUI iOS & macOS App** (mit Live Activities, Dynamic Island und Siri Intents) sowie eine vollwertige **Home Assistant Custom Component** mit nativem Dual-Path-Betrieb und automatischem ESP32-Schutz (*Traffic Guard*).

---

## 🌟 Kernfunktionen (Overview)

- 📊 **Echtzeit-Telemetrie:** Kontinuierliche Überwachung von Raumtemperatur, Abgastemperatur, Kesseltemperatur, Wasserdruck, Verbrennungsphase und Restbrenndauer.
- 🎛️ **Präzise Steuerung:** Digitales Thermostat-Wählrad (0,5°C Schritte), mehrstufige Raumluftgebläsesteuerung (*Flur / Kanal 1 / Kanal 2*) und Brennstufenmodulation (P1–P5 / Auto).
- 🪵 **Automatischer Scheitholzbetrieb:** Erkennt das manuelle Verbrennen von Holzscheiten (Status 13 oder Abgastemperatursprung) und pausiert die Pelletverbrauchsberechnung automatisch.
- 📱 **ActivityKit & Dynamic Island:** Live-Countdown für Zündungs- und Ausbrennphasen auf dem Sperrbildschirm und in der Dynamic Island.
- 🛡️ **Hardware Traffic Guard & Socket Protection:** Verhindert TCP-Kollisionen mit der offiziellen Dielle Smartphone-App und schützt den Single-Socket-Stack des ESP32-WLAN-Moduls.
- 🏠 **Home Assistant Integration:** Vollständige `climate`, `sensor`, `binary_sensor` und `switch` Plattformen inklusive HomeKit Bridge für Siri.

---

## 🏗️ Systemarchitektur

```mermaid
graph TD
    subgraph Clients ["Client & UI Schicht"]
        IOS["iOS / macOS App (SwiftUI)"]
        WATCH["Apple Watch (Complications)"]
        SIRI["Apple Siri (App Intents)"]
        HA_UI["Home Assistant Dashboard"]
    end

    subgraph CoreLayer ["Core Controller & Vermittler"]
        VM["StoveViewModel (Swift)"]
        HAC["SmartHeatCoordinator (Python)"]
        TG["Traffic Guard (UDP 6666 Sniffer)"]
    end

    subgraph HardwareConnection ["Dual-Path Schnittstellen"]
        LOCAL["Lokaler TCP Socket (Port 80)"]
        CLOUD["4Heat Azure Cloud API (REST)"]
    end

    subgraph StoveHardware ["Dielle Ofen Hardware"]
        ESP["ESP32 Wi-Fi Modul (lwIP Stack)"]
        MAINBOARD["Dielle Motherboard (SERVIZI2W)"]
    end

    IOS --> VM
    WATCH --> VM
    SIRI --> VM
    HA_UI --> HAC

    VM --> LOCAL
    VM --> CLOUD
    HAC --> LOCAL
    HAC --> CLOUD
    TG -.->|"Pausiert Port 80 bei Dielle-App Aktivität"| HAC

    LOCAL -->|"[\"2WL\",\"0\"] / [\"2WC\",\"1\",HEX]"| ESP
    CLOUD -->|"POST /api/devices/command"| ESP
    ESP <-->|"Serielle Schnittstelle (Little-Endian Words)"| MAINBOARD
```

---

## 🔌 Dielle 2ways Protokoll-Architektur

SmartHeat implementiert das offizielle **Dielle 2ways Little-Endian Word-Protokoll** für lokale TCP-Sockets und die Azure Cloud REST API:

### 1. Lokaler TCP-Socket (Port 80)
- **Verbindungsmodus:** Ephemere TCP-Verbindungen (`Connect` ➔ `Payload` ➔ `Response` ➔ `Close`).
- **Telegramm-Format:** Newline-terminierte JSON-Strings (`\n`).
- **Telemetrie-Abfrage:** `["2WL","0"]\n`
- **Befehl senden:** `["2WC","1","<HEX-PAYLOAD>"]\n`

### 2. Hex-Befehlsspezifikation
| Aktion | Hex-Befehl | Beschreibung |
|:---|:---|:---|
| **Einschalten** | `05040000` | Startet den automatischen Zündzyklus (Phasen 1–3). |
| **Ausschalten** | `05050000` | Leitet den geregelten Ausbrenn- und Reinigungsvorgang ein. |
| **Soll-Temperatur** | `050e01ed<HEX4>` | Zieltemperatur × 10 in Hex (z. B. 21,5°C = 215 = `00d7` ➔ `050e01ed00d7`). |
| **Gebläse Flur** | `050e023f<HEX4>` | Luftheizung Flur (`0000`=Aus, `0001`..`0005`=Stufe 1–5, `0006`=Auto). |
| **Brennstufe** | `050e016c<HEX4>` | Leistungsstufe (`0001`..`0005`=P1..P5, `0006`=Auto). |

---

## 📡 Telemetrie-Dekodierung (`SERVIZI2W`)

Die Antwort des Ofens besteht aus 25 hexadezimalen Datenblöcken:

```
Index 0:  1000010000[STATUS:2]00071354[ROOM_TEMP:4]04000000018801  (Haupt-Status & Raumtemp)
Index 1:  0c81013000010b0605010000[TARGET_TEMP:4]01                (Thermostat-Solltemperatur)
Index 2:  12ffff[EXHAUST_TEMP:4]000000000100000000000000           (Abgastemperatur Sensor)
Index 3:  12fff7[ROOM_TEMP_CAL:4]000000000101000000000000          (Kalibrierter Raumfühler)
Index 12: 0e0180[EXHAUST_PAR:4]000102580000000101800000           (Abgas-Sollwert & Grenzdaten)
Index 13: 0e017d[POWER_PAR:4]0000000000000001017d0000             (Aktive Leistungsstufe)
```

### Betriebsstatus-Mapping:
| Status | Klartext | Beschreibung |
|:---:|:---|:---|
| `0` | **Aus** | Ofen ist ausgeschaltet und abgekühlt. |
| `1` | **Zündung Phase 1** | Vorwärmen der Brennschale und Check-Up. |
| `2` | **Zündung Phase 2** | Pelletszufuhr und Zündwiderstand aktiv. |
| `3` | **Zündung Phase 3** | Flammenerkennung im Brennraum. |
| `4` | **Stabilisierung** | Stabilisierung des Glutbetts vor dem Übergang in Vollbrand. |
| `5` | **Heizbetrieb** | Geregelter Heizbetrieb auf Zieltemperatur. |
| `6` | **Modulation** | Solltemperatur erreicht; Ofen drosselt Leistung auf Minimum. |
| `7` | **Ausschalten** | Kontrolliertes Ausbrennen und Abgaslüfter-Nachlauf. |
| `8` | **Sicherheit** | Notabschaltung bei Übertemperatur oder Druckabfall. |
| `9` | **Blockiert** | Sicherheitsquittierung erforderlich. |
| `11` | **Standby** | Ofen wartet auf Wärmeanforderung. |
| `13` | **Scheitholzbetrieb** | Hybridbetrieb: Scheitholz wird verbrannt. |

---

## 🛡️ SmartHeat Traffic Guard & Socket Protection

Das Dielle Wi-Fi-Modul basiert auf einem ESP32-Chip mit begrenztem lwIP-TCP-Stack. Zwei wesentliche Schutzmaßnahmen verhindern Verbindungsabbrüche und Hardware-Hänger:

1. **Ephemere Sockets mit Cooldown:**  
   Verbindungen werden unmittelbar nach Empfang des Telemetrie-Pakets geschlossen (`DEFAULT_MIN_SOCKET_INTERVAL = 2.0s`). Dadurch bleibt der Port 80 zu **über 98 % frei**.
2. **Nativer UDP 6666 Sniffer:**  
   Die offizielle Dielle-App sendet UDP-Discovery-Broadcasts auf Port 6666. Sobald der Sniffer ein solches Paket erkennt, wechselt SmartHeat für **180 Sekunden (`DEFAULT_APP_COOLDOWN_SECONDS`)** in den passiven Cloud-Modus. Die Dielle-App erhält uneingeschränkten, exklusiven Zugriff auf den Ofen.

---

## 🚨 Fehlerdiagnose-System (`ERR-101` bis `ERR-302`)

| Code | Titel | Ursache | Empfohlene Maßnahme |
|:---|:---|:---|:---|
| **`ERR-101`** | **Anmeldefehler (Cloud)** | Ungültige E-Mail oder Passwort. | Zugangsdaten in den Einstellungen prüfen. |
| **`ERR-102`** | **Keine Cloud-Verbindung** | Server nicht erreichbar oder kein Internet. | Internetverbindung & Routing prüfen. |
| **`ERR-103`** | **Kein Ofen gefunden** | Keine verknüpfte GUID im Account. | Ofen in der 4Heat Cloud registrieren. |
| **`ERR-201`** | **WLAN-Verbindung fehlgeschlagen** | TCP Port 80 verweigert oder Timeout. | Prüfen, ob iPhone im selben Subnetz wie der Ofen ist. |
| **`ERR-202`** | **Keine Antwort vom Ofen** | Ofen reagiert nicht auf `2WL`. | Wi-Fi-Modul des Ofens kurz neu starten. |
| **`ERR-301`** | **Schaltbefehl fehlgeschlagen** | Befehl wurde nicht quittiert. | Ofenstatus & Verbindung verifizieren. |
| **`ERR-302`** | **Sitzung abgelaufen** | OAuth2 Token abgelaufen. | Automatische Neuanmeldung wird initiiert. |

---

## 🧪 Tests & Qualitätssicherung

Das Projekt verfügt über eine umfangreiche Testsuite in `SmartHeatTests/`:
- **`StoveIntegrationTests.swift`:** Verifiziert 14 reale Ofen-Dumps, Little-Endian Wortkonvertierung, Befehlskodierung und Fehlertabellen.
- **`StoveStressAndChaosTests.swift`:** Stresstests für Socket-Reconnects, Verbindungsabbrüche und Timeout-Szenarien.
- **`StoveSimulator.py`:** Lokaler Python-Simulator (Port 8080 Socket + Port 8000 Cloud REST) zum Testen ohne echten Pelletofen.

```bash
# Stove Simulator starten:
python3 StoveSimulator.py
```

---

## 📄 Lizenz
Dieses Projekt ist unter der **MIT-Lizenz** lizenziert – siehe [LICENSE](file:///Users/mariusschaffrath/Desktop/SmartHeat/LICENSE).
