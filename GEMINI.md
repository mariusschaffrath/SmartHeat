# SmartHeat – Dielle Pelletofen / Hybridofen

Dieses Projekt steuert den Dielle Pelletofen sowohl lokal über Port 80 (TCP Socket) als auch remote über die Azure Cloud-API.

## Vollständige Projekt-Wissensbasis
Die technischen Spezifikationen, Hex-Befehle, Port 80 JSON-Strings und Sensor-Offsets befinden sich in:
`~/.gemini/knowledge/smartheat.md` (bei Bedarf sofort einlesen).

## Wichtige Schnell-Referenz
- TCP Port 80: Status `["2WL","0"]\n`, Befehl `["2WC","1","<HEX>"]\n`
- Befehle: ON=`05040000`, OFF=`05050000`, Set Temp=`050e01ed<hex4>`
- Tests: `SmartHeatTests/StoveIntegrationTests.swift`
