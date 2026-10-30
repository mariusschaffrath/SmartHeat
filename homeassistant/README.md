# 🔥 SmartHeat – Home Assistant Integration (Dielle & 4Heat)

[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2024.1%2B-blue.svg)](https://www.home-assistant.io)
[![Python](https://img.shields.io/badge/Python-3.11%20%7C%203.12-3776AB.svg)](https://www.python.org)
[![Hardware](https://img.shields.io/badge/Hardware-Dielle%20Ghibli%20Kombi%2010kW-orange.svg)](https://www.dielleitalia.it)
[![Protocol](https://img.shields.io/badge/Protocol-Local%20Port%2080%20%2B%20Cloud%20REST-green.svg)](#-dual-path-architektur)
[![License](https://img.shields.io/badge/License-MIT-lightgrey.svg)](LICENSE)

Vollwertige, hochperformante Home Assistant Custom Component zur Steuerung und lückenlosen Telemetrie-Überwachung von **Dielle & 4Heat** Pellet- und Kombiöfen. Entwickelt mit nativem **Dual-Path** (Lokaler TCP-Port 80 mit Ultra-Low-Latency + 4Heat Azure Cloud REST Fallback) und aktivem **Traffic Guard ESP32-Schutz**.

---

## 🏗️ Dual-Path Architektur & Traffic Guard

```mermaid
graph TD
    HA["Home Assistant (SmartHeat Component)"]
    STOVE["Dielle Pellet Stove (ESP32 Wi-Fi)"]
    CLOUD["4Heat Azure Cloud (REST API)"]
    APP["Offizielle Dielle App (Smartphone)"]

    HA -->|"1. Primär: Ephemerer TCP Socket (Port 80)"| STOVE
    HA -.->|"2. Fallback: REST API (OAuth2 Bearer)"| CLOUD
    CLOUD -.->|"Cloud Sync"| STOVE

    APP -->|"UDP Broadcast Discovery (Port 6666)"| HA
    HA -->|"Traffic Guard: Pausiert Port 80 für 180s"| HA
    APP -->|"Exklusiver Port 80 Zugriff"| STOVE
```

### ⚡ Die Kernvorteile der Architektur
1. **Ephemere Socket-Verbindungen:**  
   Der lokale TCP-Socket auf Port 80 wird **nicht** dauerhaft offen gehalten, sondern ephemer geöffnet: *Connect ➔ `["2WL","0"]` ➔ Telemetrie lesen ➔ Socket sofort sauber schließen*. Dadurch bleibt der Socket-Stack des ESP32-WLAN-Moduls zu über **98 % der Zeit frei**.
2. **2-Sekunden Verbindungs-Abstand (`DEFAULT_MIN_SOCKET_INTERVAL = 2.0s`):**  
   Verhindert das Überlaufen des lwIP TCP-Stacks im ESP32 und stellt sicher, dass TIME_WAIT-Zustände ordnungsgemäß abgebaut werden.
3. **SmartHeat Traffic Guard (UDP 6666 Sniffer):**  
   Die offizielle Dielle Smartphone-App sendet beim Öffnen UDP-Broadcasts auf Port 6666. SmartHeat horcht im Hintergrund auf diesen Port. Sobald die offizielle App aktiv wird, pausiert SmartHeat sofort alle lokalen TCP-Abfragen für 180 Sekunden (`DEFAULT_APP_COOLDOWN_SECONDS`) und schaltet transparent auf Cloud-Polling um. Die Dielle App hat 100 % freien Zugriff auf den Ofen, ohne Verbindungsabbrüche oder Fehler.

---

## 📊 Entitäten-Katalog

### 🌡️ Climate / Thermostat Entity
| Entity ID | Name | Bereich | Beschreibung |
|:---|:---|:---|:---|
| `climate.smartheat_pelletofen` | Dielle Pelletofen Thermostat | 16.0°C – 28.0°C | Vollwertiges Home Assistant Thermostat: Ein/Ausschalten (*heat* / *off*), Zieltemperatur in 0.5°C Schritten, Lüfterstufen (*Aus*, *Stufe 1–5*, *Auto*). |

---

### 📈 Sensoren (`sensor.*`)
| Entity ID | Einheit | Device Class | Beschreibung |
|:---|:---|:---|:---|
| `sensor.smartheat_raumtemperatur` | °C | `temperature` | Gemessene Raumtemperatur des Ofensensors (Index 0, Offset 20). |
| `sensor.smartheat_abgastemperatur` | °C | `temperature` | Abgastemperatur im Rauchgaskanal (Block `12ffff`). |
| `sensor.smartheat_solltemperatur` | °C | `temperature` | Eingestellte Zieltemperatur des Ofenthermostats (Block `0c81`). |
| `sensor.smartheat_betriebsstatus` | – | – | Klartext-Status (*Aus*, *Zündung Phase 1–3*, *Stabilisierung*, *Heizbetrieb*, *Modulation*, *Standby*, *Scheitholzbetrieb*). |
| `sensor.smartheat_leistungsstufe` | P1..P5 | – | Aktuelle Brennleistung (Modulationsstufe 1 bis 5). |
| `sensor.smartheat_geblase_flur_kanal_1` | 0..5 / Auto | – | Drehzahlstufe des Raumluftgebläses für den Flur. |
| `sensor.smartheat_pellet_vorrat` | kg | `mass` | Verbleibende Pellets im Tank (präzise mathematische Verbrauchsberechnung). |
| `sensor.smartheat_pellet_fullstand` | % | – | Füllstand in Prozent (bezogen auf 20 kg Tankvolumen). |
| `sensor.smartheat_pellet_restlaufzeit` | h | `duration` | Restbrenndauer in Stunden basierend auf aktueller Leistungsstufe. |
| `sensor.smartheat_pellet_tagesverbrauch` | kg | `mass` | Gesamtverbrauch des heutigen Kalendertages. |
| `sensor.smartheat_aktiver_alarm` | – | – | Dielle Hardware-Fehlercodes (`Er01` bis `Er42`) mit Fehlerursache und Behebungstext. |

---

### 🛡️ Binäre Sensoren (`binary_sensor.*`)
| Entity ID | Device Class | Beschreibung |
|:---|:---|:---|
| `binary_sensor.smartheat_dielle_app_aktiv` | `running` | **Traffic Guard:** Zeigt an, ob die offizielle Dielle-App aktiv ist. Attribute enthalten Quell-IP, Zeitstempel und verbleibende Schonzeit. |
| `binary_sensor.smartheat_scheitholzbetrieb` | – | Erkennt, wenn Scheitholz verbrannt wird (Status 13 oder Abgastemperatur-Signatur), und pausiert den Pelletverbrauch. |
| `binary_sensor.smartheat_problem` | `problem` | Schlägt Alarm bei Sicherheitsabschaltungen, Kesselüberhitzung oder Zündungsfehlern. |

---

### 🔌 Schalter (`switch.*`)
| Entity ID | Icon | Beschreibung |
|:---|:---|:---|
| `switch.smartheat_power` | `mdi:power` | Schaltet den Ofen direkt ein bzw. leitet den geregelten Ausbrennzyklus ein. |

---

## 🛠️ Eigene Services

In Home Assistant stehen über `smartheat.*` spezialisierte Aktionen zur Verfügung:

```yaml
# 15 kg Pelletsack nachgefüllt
service: smartheat.refill_bag

# Tank komplett auf 20 kg voll befüllt
service: smartheat.refill_full

# Füllstand exakt einstellen
service: smartheat.set_pellet_level
data:
  level: 18.5
```

---

## 🚀 Schnelle Bereitstellung (Automatisches Deployment)

Im Projektverzeichnis befindet sich das fertige Deployment-Script [`scripts/deploy_ha.sh`](file:///Users/mariusschaffrath/Desktop/SmartHeat/scripts/deploy_ha.sh):

```bash
# Überträgt die Custom Component direkt auf deinen Home Assistant Server (192.168.178.131)
./scripts/deploy_ha.sh
```

Das Script führt automatische Vorab-Checks durch, synchronisiert die Dateien per SSH/SCP und initiiert auf Wunsch einen sanften Neustart der Home Assistant Core Instanz.

---

## 🍏 Apple HomeKit & Siri Sprachsteuerung

Durch die native Verknüpfung von `climate.smartheat_pelletofen` mit der **Home Assistant HomeKit Bridge** ist die Steuerung via iPhone, Apple Watch und HomePod nahtlos möglich:
* *„Hey Siri, schalte den Pelletofen ein.“*
* *„Hey Siri, stelle den Pelletofen auf 22 Grad.“*
* *„Hey Siri, wie warm ist der Pelletofen?“*
