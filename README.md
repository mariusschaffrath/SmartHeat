# 🔥 SmartHeat – Dielle & 4Heat Smart Heating System (iOS & Home Assistant)

[![Swift](https://img.shields.io/badge/Swift-6.0-orange.svg)](https://swift.org)
[![iOS](https://img.shields.io/badge/iOS-27.0%2B-blue.svg)](https://developer.apple.com/ios/)
[![macOS](https://img.shields.io/badge/macOS-14.0%2B-lightgrey.svg)](https://developer.apple.com/macos/)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-Custom%20Component-blue.svg)](https://www.home-assistant.io)
[![Protocol](https://img.shields.io/badge/Protocol-Dielle%202ways%20(Local%20%2B%20Cloud)-green.svg)](#-dielle-2ways-protokoll-architektur)
[![License](https://img.shields.io/badge/License-MIT-lightgrey.svg)](LICENSE)

## 📖 1. Overview & Zweck

**SmartHeat** ist ein professionelles, hochoptimiertes Smart-Heating-Ökosystem zur Steuerung und Überwachung von **Dielle & 4Heat** Pellet- und Kombiöfen (*z. B. Dielle Ghibli Kombi 10 kW*). Das Projekt umfasst eine native **SwiftUI iOS & macOS App** (mit Live Activities, Dynamic Island und Siri Intents) sowie eine vollwertige **Home Assistant Custom Component** mit nativem Dual-Path-Betrieb (lokaler TCP Port 80 + Cloud REST API) und automatischem ESP32-Schutz (*Traffic Guard*).

### Kernfunktionen:
- 📊 **Echtzeit-Telemetrie & Dashboard**: Live-Anzeige von Raumtemperatur, Abgastemperatur, Kesseltemperatur, Wasserdruck, Verbrennungsphase und Restbrenndauer.
- 🎛️ **Präzises Thermostat**: Interaktives Thermostat-Wählrad zur Einstellung der Zieltemperatur in 0,5°C-Schritten sowie mehrstufige Raumluftgebläsesteuerung (*Flur / Kanal 1 / Kanal 2*).
- ⏱️ **Optimistic State Machine & No-Jitter**: Beseitigung von Statusflackern beim Ein-/Ausschalten oder Sollwert-Änderungen durch Übergangszustände (`PendingPowerTransition`) und reaktives Schnell-Polling.
- ⏳ **Präzises Wartungsintervall & Brennstunden-Tracking**: Zuverlässige Sekunden-Akkumulation bei aktivem Heizbetrieb mit automatischer Persistenz bei App-Backgrounding sowie lückenloser 24/7-Synchronisation via Home Assistant.
- 🪵 **Automatischer Scheitholzbetrieb**: Erkennt das manuelle Verbrennen von Holzscheiten (Status 13 oder Abgastemperatursprung) und pausiert die Pelletverbrauchsberechnung automatisch.
- 📱 **ActivityKit & Dynamic Island**: Live-Countdown für Zündungs- und Ausbrennphasen auf dem Sperrbildschirm und in der Dynamic Island.
- 🛡️ **Hardware Traffic Guard & Socket Protection**: Verhindert TCP-Kollisionen mit der offiziellen Dielle Smartphone-App und schützt den Single-Socket-Stack des ESP32-WLAN-Moduls.
- 🏠 **Home Assistant Integration**: Vollständige `climate`, `sensor`, `binary_sensor` und `switch` Plattformen inklusive HomeKit Bridge für Siri.

---

## 📝 2. Execution Log & Changelog

- **2026-11-27:**
  - **Bereinigung sämtlicher Mock- & Beispieldaten:**
    - Entfernung der synthetischen Standardwerte (1842h Gesamtlaufzeit, 1420h Heizzeit, 487 Zündungen) in `StoveDiagnostics`, `StoveViewModel` und Home Assistant `coordinator.py`.
    - Vollständige Eliminierung des synthetischen 30-Tage-Temperaturgenerators (`seedInitialDataIfNeeded`, `seedRoomHistory`, `seedExhaustHistory`) in `TemperatureHistoryManager`. Alle Temperaturstatistiken (Min/Max/Peak/Avg) basieren nun ausschließlich auf realen Messwerten.
    - Entfernung von `seedInitialHistoryIfNeeded` in `StoveErrorLogManager` (keine fiktiven Demo-Fehler mehr im Verlauf).
    - Bereinigung von fiktiven Standard-Füllständen (18 kg) in `PelletTankManager`.
  - **Hardware-Wartungssensor-Integration (Block 14 & 15):**
    - Direkte Dekodierung von Block 14 (`SERVICE 4WEB` - Register `0312FFDF`) und Block 15 (`CLEANING 4WEB` - Register `0312FFDE`) sowie Fehlercode Er55 in `CloudService` und `StoveSocketService`.
    - Live-Visualisierung in `StoveDiagnosticsView`: Unabhängig von errechneten Stunden signalisiert die App sofort, wenn die TiEmme-Hauptplatine am Ofen hardwareseitig eine 2.000h-Inspektion oder Reinigung anfordert.
  - **Ofendisplay-Kalibrierung in StoveDiagnosticsView:**
    - Neues modales Sheet „Ofen-Stunden abgleichen“: Ermöglicht das Eintragen der echten, am physikalischen LCD-Display abgelesenen Betriebsstunden (*Ore Lavoro*) mit nahtloser Speicherung und Home Assistant Synchronisation.
  - **Info.plist iPad-Orientierungen:**
    - Ergänzung von `UISupportedInterfaceOrientations~ipad` zur Einhaltung der Apple HIG- und Xcode-Bundle-Validierung nach Entfernung von `UIRequiresFullScreen`.
  - **Zero-Warning & Zero-Issue Gate (27/27 Issues behoben):**
    - `Info.plist`: Entfernung des unter iOS 26+ deprecated Keys `UIRequiresFullScreen` (behebt 3 Target-Warnungen).
    - `Charts`: Migration von deprecated `proxy.plotAreaFrame` auf modernes `proxy.plotFrame` in `RoomTempDetailView` und `ExhaustTempDetailView`.
    - `SwiftUI`: Aktualisierung von deprecated `.onChange(of:perform:)` auf die 2-Parameter-Syntax `.onChange(of: scenePhase) { _, newPhase in` in `ContentView`.
    - `AppIntents`: Modernisierung von `requestConfirmation` auf `try await requestConfirmation(dialog:)` in `StoveIntents`.
    - `Swift 6 Actor Isolation`: DTOs & Models (`CloudStoveData`, `StoveActivityAttributes`, `SafeContinuation`) als `nonisolated` deklariert, um Actor-Isolation-Konflikte bei `-default-isolation=MainActor` und `Task.detached` vollständig aufzulösen.
    - `UDPDiscoveryService`: Unbenutzte Closures bereinigt und Concurrency Captures (`[weak self]`) abgesichert.
    - `Asset Catalog`: Verwaiste Bild-Assets in `AppIcon.appiconset` entfernt.
  - **Xcode Analyze & Build-Status:** 0 Fehler, 0 Warnungen über alle Targets hinweg (`SmartHeat`, `SmartHeatTests`, `SmartHeatUITests`).
  - **Test-Suite Status:** 100% grün auf iOS 27.0 (33/33 Unit-/Integrationstests & 3/3 UI-Stresstests).

- **2026-11-26:**
  - **Optimistic State Machine & No-Jitter:** Implementierung von `PendingPowerTransition` (`.turningOn`, `.turningOff`) und Quittierungs-Fenster in `StoveViewModel`. Eintreffende veraltete Telemetriedaten während der Latenzphase überschreiben den optimistischen UI-Zustand nicht mehr.
  - **Reaktives Fast-Polling:** Automatisches 2-Sekunden-Schnell-Polling nach Schaltbefehlen (Ein/Aus, Solltemperatur, Gebläse) mit Sofort-Stopp bei Bestätigung.
  - **Wartungsintervall & Brennstunden-Persistenz:** Behebung des Zähler-Stopps; Sekunden-Akkumulation wird nun bei App-Backgrounding (`pausePolling`) und periodisch persistent in `UserDefaults` gesichert.
  - **Home Assistant 24/7 Synchronisation:** Erweiterung von `coordinator.py` und `sensor.py` um 24/7-Tracking von `brennstunden` und `gesamtlaufzeit` im persistenten HA-Store (`smartheat_pellet_storage`) sowie automatische Synchronisation mit der iOS-App via `HomeAssistantService`.
  - **Test-Suite:** Neuer Integrationstest `testOptimisticPowerTransitionsAndNoJitter`, 100% grün auf allen 33 Unit-/Integrations- und 3 UI-Stresstests.

---

## 📦 3. Installation & Dependencies

### Voraussetzungen:
- macOS 14.0 (Sonoma) oder neuer
- Xcode 16.0 oder neuer (Swift 6.0 Toolchain)
- iOS 16.0+ Simulator oder physisches Apple-Gerät
- Python 3.11+ für Home Assistant Custom Component

### Build & Ausführung:
```bash
git clone https://github.com/marschaff/SmartHeat.git
cd SmartHeat
xcodebuild -project SmartHeat.xcodeproj -scheme SmartHeat -sdk iphonesimulator build
```

---

## 🏗️ Systemarchitektur

```mermaid
graph TD
    subgraph Clients ["Client & UI Schicht"]
        IOS["iOS / macOS App (SwiftUI)"]
        HA["Home Assistant Core"]
        SIRI["Apple Siri & Shortcuts"]
    end

    subgraph Middleware ["SmartHeat Middleware & State Engine"]
        VM["StoveViewModel / Coordinator"]
        TG["Traffic Guard (UDP 6666 Sniffer)"]
        ST["Store & Diagnostics (brennstunden, pellets)"]
    end

    subgraph NetworkLayers ["Kommunikationspfade"]
        TCP["Lokaler TCP Socket (Port 80)"]
        REST["4Heat Cloud REST API (OAuth2)"]
    end

    subgraph Hardware ["Dielle Pelletofen Hardware"]
        ESP["Wi-Fi Modul (TiEmme / ESP32)"]
        MAIN["Hauptplatine (Dielle Motherboard)"]
    end

    IOS --> VM
    HA --> VM
    SIRI --> IOS
    VM --> TG
    VM --> ST
    TG -->|Primär| TCP
    TG -->|Fallback & Cooldown| REST
    TCP -->|'2WL' / '2WC'| ESP
    REST -->|Azure HTTPS| ESP
    ESP -->|RS485 Bus| MAIN
```

---

## 🛡️ Dielle Traffic Guard: Schutz des Wi-Fi-Moduls

Das Dielle Wi-Fi-Modul basiert auf einem Controller, dessen Socket-Stack **nur eine einzige aktive TCP-Verbindung** zuverlässig verarbeiten kann. Parallele Anfragen der offiziellen Smartphone-App und SmartHeat führen zu Socket-Timeouts oder Abstürzen des Moduls.

SmartHeat löst dieses Problem durch ein **zwei-Stufen Schutzsystem**:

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

## 🔌 4. Parameter, Ports & Home Assistant Entitäten

### Netzwerk-Ports:
- **TCP Port 80**: Lokale TiEmme/WiFi4Heat-Kommunikation (`["2WL","0"]\n`, `["2WC","1","<HEX>"]\n`).
- **UDP Port 6666 / 5555**: Discovery-Broadcast und Dielle Traffic-Sniffer.
- **Port 8123**: Home Assistant REST & Websocket API (`http://192.168.178.131:8123`).

### Wichtige Home Assistant Entitäten (`custom_components/smartheat`):
| Entität | Typ | Beschreibung |
| :--- | :--- | :--- |
| `sensor.smartheat_betriebsstatus` | Sensor | Textueller Status (Aus, Zündung, Heizbetrieb, etc.) |
| `sensor.smartheat_raumtemperatur` | Sensor | Raumtemperatur in °C |
| `sensor.smartheat_abgastemperatur` | Sensor | Rauchgastemperatur in °C |
| `sensor.smartheat_brennstunden` | Sensor | 24/7 akkumulierte Heizbetriebsstunden |
| `sensor.smartheat_gesamtlaufzeit` | Sensor | 24/7 akkumulierte Gesamtlaufzeit in Stunden |
| `sensor.smartheat_pellet_vorrat` | Sensor | Aktueller Pelletstand im Tank in kg |
| `sensor.smartheat_pellet_restlaufzeit` | Sensor | Geschätzte Restlaufzeit in Stunden |
| `binary_sensor.smartheat_scheitholzbetrieb` | Binärsensor | Hybrid-Holzerkennung |

---

## 🛠️ 5. Wartung & Tests

Das Projekt verfügt über eine umfassende Testsuite in `SmartHeatTests/` und `SmartHeatUITests/`:
- **`StoveIntegrationTests.swift`:** Verifiziert 14 reale Ofen-Dumps, Little-Endian Wortkonvertierung, Befehlskodierung, No-Jitter State Transitions und Fehlertabellen.
- **`StoveStressAndChaosTests.swift`:** Stresstests für Socket-Reconnects, Verbindungsabbrüche und Timeout-Szenarien.
- **`StoveSimulator.py`:** Lokaler Python-Simulator (Port 8080 Socket + Port 8000 Cloud REST) zum Testen ohne echten Pelletofen.

### Unit- & Integrations-Tests ausführen:
```bash
xcodebuild test -project SmartHeat.xcodeproj -scheme SmartHeat -destination 'id=26947C8C-0CD6-4FEA-9A03-F3CB904D31C5' -only-testing:SmartHeatTests
```

### UI-Stresstests ausführen:
```bash
xcodebuild test -project SmartHeat.xcodeproj -scheme SmartHeat -destination 'id=26947C8C-0CD6-4FEA-9A03-F3CB904D31C5' -only-testing:SmartHeatUITests
```

### Stove Simulator starten:
```bash
python3 StoveSimulator.py
```

---

## 📄 Lizenz
Dieses Projekt ist unter der **MIT-Lizenz** lizenziert – siehe [LICENSE](file:///Users/mariusschaffrath/Desktop/SmartHeat/LICENSE).
© 2026 Marius Schaffrath. Alle Rechte vorbehalten.
