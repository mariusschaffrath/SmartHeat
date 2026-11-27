"""DataUpdateCoordinator for SmartHeat Dielle Pellet Stove."""
from __future__ import annotations

import asyncio
import json
import logging
import socket
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    DOMAIN,
    CONF_HOST,
    CONF_PORT,
    DEFAULT_HOST,
    DEFAULT_PORT,
    DEFAULT_BASE_URL,
    DEFAULT_SNIFFER_PORT,
    DEFAULT_APP_COOLDOWN_SECONDS,
    DEFAULT_MIN_SOCKET_INTERVAL,
    SCAN_INTERVAL,
    STATUS_MAPPINGS,
    CONSUMPTION_RATES,
    DEFAULT_TANK_CAPACITY_KG,
    DEFAULT_BAG_WEIGHT_KG,
    CMD_TURN_ON,
    CMD_TURN_OFF,
    CMD_SET_TEMP_PREFIX,
    CMD_SET_FAN_FLUR_PREFIX,
    CMD_SET_FAN_KANAL1_PREFIX,
    CMD_SET_FAN_KANAL2_PREFIX,
    CMD_SET_POWER_PREFIX,
)

_LOGGER = logging.getLogger(__name__)


class DielleUDPDiscoveryProtocol(asyncio.DatagramProtocol):
    """Listens on UDP 6666 for broadcast discovery packets from official Dielle app."""

    def __init__(self, on_packet_callback: Any) -> None:
        self.on_packet_callback = on_packet_callback
        self.transport: Optional[asyncio.DatagramTransport] = None

    def connection_made(self, transport: asyncio.DatagramTransport) -> None:
        self.transport = transport

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        self.on_packet_callback(data, addr)

    def error_received(self, exc: Exception) -> None:
        _LOGGER.debug("Dielle UDP listener error: %s", exc)


def _extract_hex(hex_str: str, start: int, length: int) -> Optional[str]:
    """Safely extracts a substring of hexadecimal characters.

    Args:
        hex_str: Raw hexadecimal telemetry string from stove payload.
        start: Zero-based character start index.
        length: Number of hex characters to extract.

    Returns:
        The extracted hex substring, or None if indices exceed payload length.
    """
    if start + length <= len(hex_str):
        return hex_str[start : start + length]
    return None


def _extract_signed_int16(hex_str: str, start: int) -> Optional[int]:
    """Extracts a two's-complement signed 16-bit integer from a 4-character hex sequence.

    Args:
        hex_str: Raw hexadecimal telemetry string.
        start: Zero-based character start index (reads 4 characters).

    Returns:
        Signed 16-bit integer value (-32768..32767), or None if extraction fails.
    """
    hex_part = _extract_hex(hex_str, start, 4)
    if not hex_part:
        return None
    try:
        unsigned = int(hex_part, 16)
        if unsigned >= 0x8000:
            return unsigned - 0x10000
        return unsigned
    except ValueError:
        return None


class SmartHeatCoordinator(DataUpdateCoordinator[Dict[str, Any]]):
    """Coordinator that polls Dielle Stove (via Local TCP or Cloud API) and decodes SERVIZI2W telemetry."""

    def __init__(
        self,
        hass: HomeAssistant,
        host: Optional[str] = None,
        port: int = DEFAULT_PORT,
        username: Optional[str] = None,
        password: Optional[str] = None,
        device_id: Optional[str] = None,
        base_url: str = DEFAULT_BASE_URL,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL,
        )
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.device_id = device_id
        self.base_url = base_url.rstrip("/")
        self.session = async_get_clientsession(hass)
        self.token: Optional[str] = None

        # Persistent storage for pellet tank tracking (Hürde 3.1)
        self._store = Store(hass, 1, "smartheat_pellet_storage")
        self._store_loaded: bool = False
        self._pellet_level_changed: bool = False

        # Pellet Tank Tracking State
        self.tank_capacity = DEFAULT_TANK_CAPACITY_KG
        self.pellet_level = 15.0  # Sinnvoller Standardwert: 15.0 kg
        self.daily_consumption: float = 0.0
        self.last_consumption_date: Optional[str] = None
        self.last_update_time: Optional[datetime] = None
        
        # 24/7 Betriebsstunden & Brennstunden Tracking (Hürde 3.4)
        self.total_operating_seconds: float = 0.0
        self.heating_seconds: float = 0.0

        # Zündungs-Primer Abzug (Hürde 3.2: 200g bei Zündungsstart)
        self._previous_status_code: Optional[int] = None
        self._ignition_primer_deducted: bool = False

        # Optimistic Confirmation / Pending State (verhindert Zurückspringen alter Werte)
        self.pending_flur_fan: Optional[int] = None
        self.pending_flur_fan_time: Optional[float] = None
        self.pending_target_temp: Optional[float] = None
        self.pending_target_temp_time: Optional[float] = None

        # Traffic Guard & UDP Sniffer State
        self._udp_transport: Optional[asyncio.DatagramTransport] = None
        self._dielle_app_active_until: float = 0.0
        self._last_dielle_app_ip: Optional[str] = None
        self._last_dielle_app_time: Optional[str] = None
        self._last_socket_close_time: float = 0.0

        # Concurrency & rate-limiting lock for stove communications
        self._socket_lock = asyncio.Lock()

    @property
    def is_dielle_app_active(self) -> bool:
        """Return True if official Dielle app was recently detected and cooldown is active."""
        return time.time() < self._dielle_app_active_until

    @property
    def dielle_app_cooldown_remaining(self) -> float:
        """Return remaining seconds of Dielle app protection cooldown."""
        return max(0.0, round(self._dielle_app_active_until - time.time(), 1))

    @property
    def last_dielle_app_ip(self) -> Optional[str]:
        """Return IP address of device that triggered Dielle app detection."""
        return self._last_dielle_app_ip

    @property
    def last_dielle_app_time(self) -> Optional[str]:
        """Return ISO timestamp of last detected Dielle app activity."""
        return self._last_dielle_app_time

    def _handle_dielle_udp_packet(self, data: bytes, addr: tuple[str, int]) -> None:
        """Handle incoming UDP broadcast on port 6666 (Dielle app discovery)."""
        src_ip, src_port = addr
        stove_host = self.host or DEFAULT_HOST
        # Ignore packets from the stove itself, localhost, or unrouted addresses
        if src_ip != stove_host and src_ip != "127.0.0.1" and not src_ip.startswith("0."):
            now = time.time()
            was_active = self.is_dielle_app_active
            self._dielle_app_active_until = now + DEFAULT_APP_COOLDOWN_SECONDS
            self._last_dielle_app_ip = src_ip
            self._last_dielle_app_time = datetime.now(timezone.utc).isoformat()
            if not was_active:
                _LOGGER.warning(
                    "SmartHeat Traffic Guard: Offizielle Dielle-App aktiv (UDP Discovery von %s:%s)! "
                    "Pausiere lokalen TCP-Port 80 für %.0fs und schalte auf Cloud-Schutzmodus um.",
                    src_ip,
                    src_port,
                    DEFAULT_APP_COOLDOWN_SECONDS,
                )
            self.async_update_listeners()

    async def async_start_sniffer(self) -> None:
        """Start native UDP 6666 broadcast listener in Home Assistant event loop."""
        if self._udp_transport is not None:
            return
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, "SO_REUSEPORT"):
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                except OSError:
                    pass
            sock.setblocking(False)
            sock.bind(("0.0.0.0", DEFAULT_SNIFFER_PORT))

            loop = asyncio.get_running_loop()
            transport, _ = await loop.create_datagram_endpoint(
                lambda: DielleUDPDiscoveryProtocol(self._handle_dielle_udp_packet),
                sock=sock,
            )
            self._udp_transport = transport
            _LOGGER.info(
                "SmartHeat Traffic Guard: Nativer UDP-%s Sniffer in Home Assistant gestartet.",
                DEFAULT_SNIFFER_PORT,
            )
        except Exception as ex:
            _LOGGER.warning(
                "SmartHeat Traffic Guard: UDP-%s Sniffer konnte nicht gestartet werden: %s",
                DEFAULT_SNIFFER_PORT,
                ex,
            )

    async def async_stop_sniffer(self) -> None:
        """Stop UDP sniffer upon integration unload."""
        if self._udp_transport:
            try:
                self._udp_transport.close()
            except Exception:
                pass
            self._udp_transport = None

    async def async_close_local_socket(self) -> None:
        """Public method to close local socket / sniffer upon integration unload."""
        await self.async_stop_sniffer()

    async def _async_query_local_socket(self) -> List[str]:
        """Query stove directly using ephemeral connection (Connect -> 2WL -> Receive -> Close).
        
        This guarantees Port 80 remains free 98% of the time, preventing ESP32 socket exhaustion.
        """
        host = self.host or DEFAULT_HOST
        port = self.port or DEFAULT_PORT

        async with self._socket_lock:
            # Enforce minimum cool-down pause between connections
            elapsed = time.time() - self._last_socket_close_time
            if elapsed < DEFAULT_MIN_SOCKET_INTERVAL:
                await asyncio.sleep(DEFAULT_MIN_SOCKET_INTERVAL - elapsed)

            writer: Optional[asyncio.StreamWriter] = None
            try:
                reader, writer = await asyncio.wait_for(
                    asyncio.open_connection(host, port),
                    timeout=3.5,
                )

                # Query command for 2ways live telemetry
                writer.write(b'["2WL","0"]\n')
                await writer.drain()

                rx_buf = b""
                start_time = time.time()
                while time.time() - start_time < 4.5:
                    chunk = await asyncio.wait_for(reader.read(4096), timeout=2.5)
                    if not chunk:
                        break
                    rx_buf += chunk

                    if b"\n" in rx_buf:
                        line_bytes, rx_buf = rx_buf.split(b"\n", 1)
                        line = line_bytes.decode("utf-8", errors="ignore").strip()
                        if not line:
                            continue

                        # Filter Command-Echoes
                        if line.startswith('["2WC"'):
                            continue

                        if line.startswith('["2WL"'):
                            try:
                                data = json.loads(line)
                                if isinstance(data, list) and len(data) >= 3:
                                    return data[2:]
                                elif isinstance(data, list):
                                    return data
                            except json.JSONDecodeError:
                                _LOGGER.warning("Malformed JSON in 2WL telemetry: %s", line)
                                continue

                raise asyncio.TimeoutError("Timeout waiting for 2WL telemetry response")

            except (ConnectionResetError, BrokenPipeError, ConnectionError, OSError, asyncio.TimeoutError) as ex:
                _LOGGER.warning("Ephemeral TCP socket error on %s:%s (%s)", host, port, ex)
                raise
            finally:
                if writer is not None:
                    try:
                        writer.close()
                        await writer.wait_closed()
                    except Exception as close_ex:
                        _LOGGER.debug("Error during ephemeral socket close: %s", close_ex)
                self._last_socket_close_time = time.time()

    async def async_authenticate_cloud(self) -> str:
        """Authenticate with Dielle Azure Cloud and retrieve Bearer token."""
        url = f"{self.base_url}/Token"
        payload = {
            "grant_type": "password",
            "username": self.username,
            "password": self.password,
        }
        headers = {"Content-Type": "application/x-www-form-urlencoded"}

        try:
            async with self.session.post(url, data=payload, headers=headers, timeout=10) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    self.token = data.get("access_token")
                    _LOGGER.info("Successfully authenticated with Dielle Cloud API")
                    return self.token
                elif resp.status in (400, 401):
                    raise UpdateFailed("Ungültige Cloud-Anmeldedaten")
                else:
                    raise UpdateFailed(f"Cloud-Authentifizierung fehlgeschlagen: HTTP {resp.status}")
        except aiohttp.ClientError as err:
            raise UpdateFailed(f"Netzwerkfehler bei Cloud-Authentifizierung: {err}") from err

    async def _async_query_cloud(self) -> List[str]:
        """Fetch telemetry from Dielle Azure Cloud."""
        if not self.token:
            await self.async_authenticate_cloud()

        endpoints = [
            f"{self.base_url}/api/devices/Summary?ids={self.device_id}",
            f"{self.base_url}/api/devices/RealTime?id={self.device_id}",
        ]

        last_error = None
        for _ in range(2):
            for endpoint in endpoints:
                headers = {
                    "Authorization": f"Bearer {self.token}",
                    "Accept": "application/json",
                }
                try:
                    async with self.session.get(endpoint, headers=headers, timeout=10) as resp:
                        if resp.status == 401:
                            await self.async_authenticate_cloud()
                            break
                        if resp.status == 200:
                            json_data = await resp.json()
                            if isinstance(json_data, list) and json_data:
                                item = json_data[0]
                                vals = item.get("Values")
                                if not vals and "LastMessageReceived" in item:
                                    lmr = json.loads(item["LastMessageReceived"])
                                    vals = lmr.get("Values")
                                if vals:
                                    return vals
                            elif isinstance(json_data, dict):
                                vals = json_data.get("Values")
                                if vals:
                                    return vals
                except Exception as ex:
                    last_error = ex
                    continue

        raise UpdateFailed(f"Konnte Telemetrie nicht von Cloud abrufen: {last_error}")

    async def async_load(self) -> None:
        """Load persistent pellet storage from Home Assistant Store (Hürde 3.1)."""
        if self._store_loaded:
            return
        self._store_loaded = True
        try:
            stored = await self._store.async_load()
            if stored and isinstance(stored, dict):
                if "pellet_level_kg" in stored:
                    self.pellet_level = float(stored["pellet_level_kg"])
                elif "pellet_level" in stored:
                    self.pellet_level = float(stored["pellet_level"])
                
                if "heating_seconds" in stored:
                    self.heating_seconds = float(stored["heating_seconds"])
                elif "heating_hours" in stored:
                    self.heating_seconds = float(stored["heating_hours"]) * 3600.0
                
                if "total_operating_seconds" in stored:
                    self.total_operating_seconds = float(stored["total_operating_seconds"])
                elif "total_operating_hours" in stored:
                    self.total_operating_seconds = float(stored["total_operating_hours"]) * 3600.0
                
                # Alte synthetische 1842h-Mock-Basis bereinigen falls noch nicht kalibriert
                if 1842.0 * 3600.0 <= self.total_operating_seconds <= 1850.0 * 3600.0 and not stored.get("calibrated", False):
                    self.total_operating_seconds = 0.0
                    self.heating_seconds = 0.0

                today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
                if stored.get("last_consumption_date") == today_str:
                    self.daily_consumption = float(stored.get("daily_consumption_kg", 0.0))
                else:
                    self.daily_consumption = 0.0
                    self.last_consumption_date = today_str

                _LOGGER.info(
                    "SmartHeat: Persistenter Pellettank-Füllstand erfolgreich geladen: %.2f kg (Brennstunden: %.1f h, Gesamtlaufzeit: %.1f h)",
                    self.pellet_level,
                    self.heating_seconds / 3600.0,
                    self.total_operating_seconds / 3600.0,
                )
            else:
                _LOGGER.info(
                    "SmartHeat: Keine persistenten Pellet-Daten gefunden. Initialisiere mit Standardwert 15.0 kg."
                )
                self.pellet_level = 15.0
                today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
                self.last_consumption_date = today_str
                self.daily_consumption = 0.0
                await self.async_save_pellet_storage()
        except Exception as ex:
            _LOGGER.warning("SmartHeat: Fehler beim Laden des Pellet-Speichers: %s. Verwende 15.0 kg.", ex)
            self.pellet_level = 15.0

    async def async_save_pellet_storage(self) -> None:
        """Save pellet state persistently to Home Assistant storage."""
        if not self._store:
            return
        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        data = {
            "pellet_level_kg": round(self.pellet_level, 2),
            "pellet_level_percent": round((self.pellet_level / self.tank_capacity) * 100.0, 1),
            "daily_consumption_kg": round(self.daily_consumption, 2),
            "last_consumption_date": today_str,
            "last_saved": datetime.now(timezone.utc).isoformat(),
            "heating_seconds": round(self.heating_seconds, 1),
            "total_operating_seconds": round(self.total_operating_seconds, 1),
            "heating_hours": round(self.heating_seconds / 3600.0, 1),
            "total_operating_hours": round(self.total_operating_seconds / 3600.0, 1),
        }
        try:
            await self._store.async_save(data)
            _LOGGER.debug("SmartHeat: Pellet-Füllstand persistent gespeichert: %.2f kg", self.pellet_level)
        except Exception as ex:
            _LOGGER.warning("SmartHeat: Fehler beim Speichern des Pellet-Füllstands: %s", ex)

    async def async_set_pellet_level(self, level: float) -> None:
        """Set current pellet level in kg and write persistently to store (Hürde 3.1)."""
        self.pellet_level = max(0.0, min(self.tank_capacity, float(level)))
        await self.async_save_pellet_storage()
        if self.data:
            self.data["pellet_level_kg"] = round(self.pellet_level, 2)
            self.data["pellet_percent"] = round((self.pellet_level / self.tank_capacity) * 100.0, 1)
            self.async_set_updated_data(self.data)
        else:
            self.async_update_listeners()

    async def _async_update_data(self) -> Dict[str, Any]:
        """Fetch latest telemetry from Local Socket or Cloud and decode hex values."""
        if not self._store_loaded:
            await self.async_load()

        raw_blocks: List[str] = []
        is_online = True

        # Traffic Guard Check: If official Dielle App is active, protect ESP32 and use Cloud!
        if self.is_dielle_app_active:
            _LOGGER.info(
                "SmartHeat Traffic Guard: Dielle-App aktiv (noch %.0fs Schonzeit). "
                "Nutze Cloud-Telemetrie zur Entlastung des ESP32.",
                self.dielle_app_cooldown_remaining,
            )
            if self.username and self.password and self.device_id:
                raw_blocks = await self._async_query_cloud()
            else:
                _LOGGER.warning("Traffic Guard aktiv, aber keine Cloud-Zugangsdaten vorhanden. Überspringe lokalen Poll.")
                if self.data:
                    return self.data
                raise UpdateFailed("Dielle-App aktiv und keine Cloud-Zugangsdaten konfiguriert")
        # Try Local TCP first if host configured
        elif self.host:
            try:
                raw_blocks = await self._async_query_local_socket()
            except Exception as ex:
                _LOGGER.warning("Lokale Socket-Abfrage an %s fehlgeschlagen (%s) -> Verwende Cloud-Fallback...", self.host, ex)
                if self.username and self.password and self.device_id:
                    _LOGGER.info("Verwende Cloud-Fallback...")
                    raw_blocks = await self._async_query_cloud()
                else:
                    raise UpdateFailed(f"Konnte Ofen über {self.host}:{self.port} nicht erreichen: {ex}") from ex
        elif self.username and self.password:
            raw_blocks = await self._async_query_cloud()
        else:
            raise UpdateFailed("Weder lokale IP noch Cloud-Anmeldedaten für SmartHeat konfiguriert")

        if not raw_blocks:
            raise UpdateFailed("Keine gültigen Telemetrieblöcke vom Ofen erhalten")

        parsed = self._decode_telemetry_blocks(raw_blocks, is_online=is_online)
        if self._pellet_level_changed:
            self._pellet_level_changed = False
            await self.async_save_pellet_storage()
        return parsed

    def _decode_telemetry_blocks(self, values: List[str], is_online: bool = True) -> Dict[str, Any]:
        """Decodes SERVIZI2W telemetry hex blocks according to official Dielle specification."""
        room_temp = 0.0
        exhaust_temp = 0.0
        target_temp = 20.0
        status_code = 0
        error_code = 0
        power_level = 1
        fan_flur = 1
        fan_luftzufuhr1 = 1
        fan_luftzufuhr2 = 1
        fan_kanal2 = 1
        is_wood = False

        for idx, block in enumerate(values):
            if not block:
                continue

            # 1. Block 0: 519_MAINVALUES (prefix "10")
            if block.startswith("10") or idx == 0:
                st_hex = _extract_hex(block, 10, 2)
                if st_hex:
                    try:
                        status_code = int(st_hex, 16)
                        if status_code == 13:
                            is_wood = True
                    except ValueError:
                        pass

                err_hex = _extract_hex(block, 12, 2)
                if err_hex:
                    try:
                        error_code = int(err_hex, 16)
                    except ValueError:
                        pass

                mult_temp = 0.1
                if len(block) >= 38:
                    pp_hex = _extract_hex(block, 36, 2)
                    if pp_hex:
                        try:
                            pp = int(pp_hex, 16)
                            mult_temp = {0: 1.0, 1: 0.1, 2: 0.01, 3: 0.001}.get(pp, 0.1)
                        except ValueError:
                            pass

                tp_raw = _extract_signed_int16(block, 20)
                if tp_raw is not None and tp_raw >= -400 and tp_raw <= 1200 and tp_raw != -1270:
                    room_temp = round(float(tp_raw) * mult_temp, 1)

                ts_raw = _extract_signed_int16(block, 6)
                if ts_raw is not None and ts_raw > 0 and exhaust_temp == 0:
                    exhaust_temp = round(float(ts_raw) * mult_temp, 1)

            # 2. Block 1: state_info_81 (prefix "0c81")
            elif block.startswith("0c81"):
                # Power level from ASCII at offset 6..8 (e.g. 0x31 = '1')
                pwr_hex = _extract_hex(block, 6, 2)
                if pwr_hex:
                    try:
                        pwr_char = chr(int(pwr_hex, 16))
                        if pwr_char.isdigit() and 1 <= int(pwr_char) <= 5:
                            power_level = int(pwr_char)
                        elif pwr_char in ("A", "a", "6"):
                            power_level = 1 if status_code == 6 else 6
                    except (ValueError, OverflowError):
                        pass

                mult_target = 0.1
                if len(block) >= 30:
                    pp_hex = _extract_hex(block, 28, 2)
                    if pp_hex:
                        try:
                            pp = int(pp_hex, 16)
                            mult_target = {0: 1.0, 1: 0.1, 2: 0.01, 3: 0.001}.get(pp, 0.1)
                        except ValueError:
                            pass

                tt_hex = _extract_hex(block, 24, 4)
                if tt_hex:
                    try:
                        raw_tt = int(tt_hex, 16)
                        if raw_tt > 0:
                            target_temp = round(float(raw_tt) * mult_target, 1)
                    except ValueError:
                        pass

            # 3. Sensor Blocks (prefix "12")
            elif block.startswith("12"):
                sensor_id = (_extract_hex(block, 2, 4) or "").lower()
                mult = 1.0
                if len(block) >= 22:
                    pp_hex = _extract_hex(block, 20, 2)
                    if pp_hex:
                        try:
                            pp = int(pp_hex, 16)
                            mult = {0: 1.0, 1: 0.1, 2: 0.01, 3: 0.001}.get(pp, 1.0)
                        except ValueError:
                            pass

                raw_val = _extract_signed_int16(block, 6)
                if raw_val is not None and raw_val > 0:
                    if sensor_id == "ffff":  # Exhaust sensor
                        exhaust_temp = round(float(raw_val) * mult, 1)
                    elif sensor_id == "fff7":  # Dedicated room temp sensor
                        room_temp = round(float(raw_val) * mult, 1)

            # 4. Parameter Blocks (prefix "0e")
            elif block.startswith("0e"):
                param_id = (_extract_hex(block, 2, 4) or "").lower()
                mult = 0.1
                if len(block) >= 22:
                    pp_hex = _extract_hex(block, 20, 2)
                    if pp_hex:
                        try:
                            pp = int(pp_hex, 16)
                            mult = {0: 1.0, 1: 0.1, 2: 0.01}.get(pp, 0.1)
                        except ValueError:
                            pass

                raw_val = _extract_signed_int16(block, 6)
                if raw_val is not None:
                    if param_id == "01ed" and raw_val > 0:  # Target room temp
                        target_temp = round(float(raw_val) * mult, 1)
                    elif param_id == "016c" and 1 <= raw_val <= 6:
                        power_level = raw_val
                    elif param_id == "023f":  # Luftheizung Flur (Riscaldamento / Heating Fan)
                        fan_flur = raw_val
                    elif param_id == "0266":  # Luftzufuhr 1 (Brennraum / Canalizzata 1)
                        fan_luftzufuhr1 = raw_val
                    elif param_id == "027e":  # Luftzufuhr 2 (Brennraum / Canalizzata 2)
                        fan_luftzufuhr2 = raw_val
                        fan_kanal2 = raw_val
                    elif param_id == "017d" and fan_flur == 1:
                        fan_flur = raw_val

        wood_detection_source = "hardware_code_13" if is_wood else "none"

        # Check thermal heuristic & Home Assistant helper for automatic Scheitholz detection
        if not is_wood and self.hass:
            auto_switch = self.hass.states.get("input_boolean.automatische_scheitholz_erkennung")
            wood_helper = self.hass.states.get("input_boolean.smartheat_scheitholz_aktiv_status")
            helper_active = wood_helper is not None and wood_helper.state == "on"
            switch_active = auto_switch is None or auto_switch.state == "on"

            if helper_active or (switch_active and exhaust_temp >= 350.0 and status_code in (5, 6)):
                is_wood = True
                wood_detection_source = "helper_active" if helper_active else "thermal_heuristic"
                _LOGGER.info(
                    "SmartHeat: Scheitholzbetrieb aktiv (%s, Abgas: %.1f °C, Status: %s)",
                    wood_detection_source,
                    exhaust_temp,
                    status_code,
                )

        # Determine Soll-Leistungsstufe and Ist-Leistungsstufe (Effective Modulation Level)
        soll_power = power_level  # 1..5 or 6 (Auto)
        is_auto_mode = (soll_power == 6)
        delta_temp = round(max(0.0, target_temp - room_temp), 1)

        if status_code in (0, 7, 8, 9, 11, 12) or is_wood:
            effective_power = 0
            if status_code == 0:
                effective_display = "Aus"
            elif is_wood:
                effective_display = "Scheitholzbetrieb"
            else:
                effective_display = STATUS_MAPPINGS.get(status_code, "Inaktiv")
        elif status_code in (1, 2, 3, 4, 10):
            effective_power = 1
            effective_display = "Zündung (Startphase)"
        elif status_code == 6:  # Modulation (Soll-Temp erreicht, Minimalleistung)
            effective_power = 1
            effective_display = "Stufe 1 (Modulation)"
        elif status_code == 5:  # Heizbetrieb
            if not is_auto_mode and 1 <= soll_power <= 5:
                effective_power = soll_power
                effective_display = f"Stufe {soll_power} (Manuell)"
            else:
                # Auto-Modus:
                # 1. Prüfe hardwareseitige Verbrennungsluft-Rückmeldung (Gebläse 1 und 2)
                comb_fan = max(fan_luftzufuhr1, fan_luftzufuhr2)
                if 1 < comb_fan <= 5:
                    effective_power = comb_fan
                    effective_display = f"Stufe {comb_fan} (Auto / Gebläse)"
                else:
                    # 2. TiEmme thermische Modulationskurve nach Delta T
                    if delta_temp >= 2.0:
                        effective_power = 5
                        effective_display = f"Stufe 5 (Auto / ΔT +{delta_temp}°C)"
                    elif delta_temp >= 1.5:
                        effective_power = 4
                        effective_display = f"Stufe 4 (Auto / ΔT +{delta_temp}°C)"
                    elif delta_temp >= 1.0:
                        effective_power = 3
                        effective_display = f"Stufe 3 (Auto / ΔT +{delta_temp}°C)"
                    elif delta_temp >= 0.5:
                        effective_power = 2
                        effective_display = f"Stufe 2 (Auto / ΔT +{delta_temp}°C)"
                    else:
                        effective_power = 1
                        effective_display = f"Stufe 1 (Auto / ΔT +{delta_temp}°C)"
        else:
            effective_power = 1
            effective_display = f"Stufe 1 ({STATUS_MAPPINGS.get(status_code, 'Betrieb')})"

        # Pellet consumption tracking & Primer deduction (Hürden 3.1 & 3.2)
        now = datetime.now(timezone.utc)
        today_str = now.strftime("%Y-%m-%d")
        if self.last_consumption_date != today_str:
            self.daily_consumption = 0.0
            self.last_consumption_date = today_str

        # Hürde 3.2: Zündungs-Primer Abzug von 200g bei Verbrennungsstart
        # Wenn der Ofenstatus von 0 (Aus) oder 9/11 (Standby) auf 1 (Zündung Start) oder 2 (Zündung Pellets) wechselt
        if status_code in (0, 9, 11):
            self._ignition_primer_deducted = False

        was_off_or_standby = (self._previous_status_code is not None and self._previous_status_code in (0, 9, 11))
        is_ignition_starting = (status_code in (1, 2))

        if was_off_or_standby and is_ignition_starting and not self._ignition_primer_deducted:
            self.pellet_level = max(0.0, self.pellet_level - 0.20)
            self.daily_consumption += 0.20
            self._ignition_primer_deducted = True
            self._pellet_level_changed = True
            _LOGGER.info(
                "SmartHeat: Zündungs-Primer 0.20 kg abgezogen (Statuswechsel %s -> %s). Neuer Füllstand: %.2f kg",
                self._previous_status_code,
                status_code,
                self.pellet_level,
            )

        self._previous_status_code = status_code

        hourly_rate = 0.0
        if self.last_update_time:
            elapsed_seconds = (now - self.last_update_time).total_seconds()
            if 0 < elapsed_seconds < 300:  # reasonable interval
                # 24/7 Akkumulation von Brennstunden und Betriebsstunden
                if status_code in (1, 2, 3, 4, 5, 6, 13):
                    self.heating_seconds += elapsed_seconds
                    self.total_operating_seconds += elapsed_seconds
                    self._pellet_level_changed = True
                
                if not is_wood and status_code in (1, 2, 3, 4, 5, 6) and effective_power > 0:
                    hourly_rate = CONSUMPTION_RATES.get(effective_power, 0.65)
                    consumed_kg = (hourly_rate / 3600.0) * elapsed_seconds
                    if consumed_kg > 0:
                        self.pellet_level = max(0.0, self.pellet_level - consumed_kg)
                        self.daily_consumption += consumed_kg
                        self._pellet_level_changed = True
        elif not is_wood and status_code in (1, 2, 3, 4, 5, 6) and effective_power > 0:
            hourly_rate = CONSUMPTION_RATES.get(effective_power, 0.65)

        self.last_update_time = now

        pellet_percent = round((self.pellet_level / self.tank_capacity) * 100.0, 1)
        remaining_hours = (
            round(self.pellet_level / hourly_rate, 1) if hourly_rate > 0 else 999.0
        )

        # Optimistic Confirmation Check for Flur Fan (verhindert Zurückspringen alter Werte)
        cur_ts = time.time()
        if self.pending_flur_fan is not None:
            if fan_flur == self.pending_flur_fan:
                _LOGGER.info("SYNC: Flur-Gebläse Stufe %s vom Ofen bestätigt!", fan_flur)
                self.pending_flur_fan = None
                self.pending_flur_fan_time = None
            elif self.pending_flur_fan_time and (cur_ts - self.pending_flur_fan_time) < 45.0:
                _LOGGER.debug(
                    "SYNC: Halte optimistische Flur-Gebläsestufe %s (Ofen meldet noch %s)",
                    self.pending_flur_fan,
                    fan_flur,
                )
                fan_flur = self.pending_flur_fan
            else:
                self.pending_flur_fan = None
                self.pending_flur_fan_time = None

        # Optimistic Confirmation Check for Target Temperature
        if self.pending_target_temp is not None:
            if abs(target_temp - self.pending_target_temp) < 0.2:
                _LOGGER.info("SYNC: Zieltemperatur %.1f°C vom Ofen bestätigt!", target_temp)
                self.pending_target_temp = None
                self.pending_target_temp_time = None
            elif self.pending_target_temp_time and (cur_ts - self.pending_target_temp_time) < 45.0:
                _LOGGER.debug(
                    "SYNC: Halte optimistische Zieltemperatur %.1f°C (Ofen meldet noch %.1f°C)",
                    self.pending_target_temp,
                    target_temp,
                )
                target_temp = self.pending_target_temp
            else:
                self.pending_target_temp = None
                self.pending_target_temp_time = None

        status_text = STATUS_MAPPINGS.get(status_code, f"Unbekannt ({status_code})")

        return {
            "is_online": is_online,
            "room_temperature": room_temp,
            "exhaust_temperature": exhaust_temp,
            "target_temperature": target_temp,
            "delta_temp": delta_temp,
            "status_code": status_code,
            "status_text": status_text,
            "error_code": error_code,
            "power_level": power_level,
            "effective_power_level": effective_power,
            "effective_power_display": effective_display,
            "fan_flur": fan_flur,
            "fan_kanal2": fan_kanal2,
            "fan_luftzufuhr1": fan_luftzufuhr1,
            "fan_luftzufuhr2": fan_luftzufuhr2,
            "is_wood_mode": is_wood,
            "wood_detection_source": wood_detection_source,
            "pellet_level_kg": round(self.pellet_level, 2),
            "pellet_percent": pellet_percent,
            "pellet_remaining_hours": remaining_hours,
            "consumption_rate": hourly_rate,
            "daily_consumption": round(self.daily_consumption, 2),
            "heating_hours": round(self.heating_seconds / 3600.0, 1),
            "total_operating_hours": round(self.total_operating_seconds / 3600.0, 1),
        }

    async def _async_send_command_cloud(self, cmd_hex: str, skip_immediate_refresh: bool = False) -> bool:
        """Send a 2WC command string via Dielle Azure Cloud."""
        if not (self.username and self.password and self.device_id):
            return False

        if not self.token:
            await self.async_authenticate_cloud()

        url = f"{self.base_url}/api/devices/command"
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        }
        body = {
            "id": self.device_id,
            "comando": ["2WC", "1", cmd_hex],
        }

        try:
            async with self.session.post(url, json=body, headers=headers, timeout=10) as resp:
                if resp.status == 200:
                    _LOGGER.info("Cloud command %s successfully sent to stove", cmd_hex)
                    if not skip_immediate_refresh:
                        await asyncio.sleep(1.0)
                        await self.async_request_refresh()
                    return True
        except Exception as ex:
            _LOGGER.error("Failed to send cloud command %s: %s", cmd_hex, ex)

        return False

    async def async_send_command(self, cmd_hex: str, skip_immediate_refresh: bool = False) -> bool:
        """Send a 2WC command string via Local TCP socket (ephemeral) or Cloud."""
        # 1. If Dielle App is currently active, protect ESP32 and send via Cloud
        if self.is_dielle_app_active and self.username and self.password and self.device_id:
            _LOGGER.info("Traffic Guard: Dielle-App aktiv -> Sende Befehl %s sicher über Azure Cloud", cmd_hex)
            return await self._async_send_command_cloud(cmd_hex, skip_immediate_refresh)

        # 2. Local socket sending via ephemeral connection
        if self.host:
            payload = f'["2WC","1","{cmd_hex}"]\n'
            async with self._socket_lock:
                elapsed = time.time() - self._last_socket_close_time
                if elapsed < DEFAULT_MIN_SOCKET_INTERVAL:
                    await asyncio.sleep(DEFAULT_MIN_SOCKET_INTERVAL - elapsed)

                writer: Optional[asyncio.StreamWriter] = None
                try:
                    reader, writer = await asyncio.wait_for(
                        asyncio.open_connection(self.host, self.port),
                        timeout=3.5,
                    )
                    writer.write(payload.encode("utf-8"))
                    await writer.drain()

                    # Wait for command echo/ack with line-splitting
                    rx_buf = b""
                    start_t = time.time()
                    while time.time() - start_t < 3.0:
                        chunk = await asyncio.wait_for(reader.read(4096), timeout=2.0)
                        if not chunk:
                            break
                        rx_buf += chunk
                        if b"\n" in rx_buf:
                            line_bytes, rx_buf = rx_buf.split(b"\n", 1)
                            line = line_bytes.decode("utf-8", errors="ignore").strip()
                            if line.startswith('["2WC"') or line.startswith('["2WL"'):
                                _LOGGER.info("Local command %s confirmed by stove: %s", cmd_hex, line)
                                break

                    _LOGGER.info("Local command %s successfully sent to stove", cmd_hex)
                    if not skip_immediate_refresh:
                        await asyncio.sleep(1.0)
                        await self.async_request_refresh()
                    return True
                except Exception as ex:
                    _LOGGER.error("Failed to send local command %s (%s) -> Versuche Cloud-Fallback...", cmd_hex, ex)
                finally:
                    if writer is not None:
                        try:
                            writer.close()
                            await writer.wait_closed()
                        except Exception:
                            pass
                    self._last_socket_close_time = time.time()

        # 3. Cloud sending fallback
        return await self._async_send_command_cloud(cmd_hex, skip_immediate_refresh)

    async def async_send_command_with_burst(self, cmd_hex: str) -> bool:
        """Send command and run burst verification polls (1.5s, 3.5s, 6.0s) like in iOS App."""
        success = await self.async_send_command(cmd_hex, skip_immediate_refresh=True)
        if success:
            async def _burst():
                delays = [1.5, 2.0, 2.5]
                for delay in delays:
                    await asyncio.sleep(delay)
                    await self.async_request_refresh()
                    if self.pending_flur_fan is None and self.pending_target_temp is None:
                        break
            asyncio.create_task(_burst())
        return success

    async def async_set_target_temperature(self, temp: float) -> bool:
        """Set target thermostat temperature with optimistic lock and burst verification."""
        clamped = max(10.0, min(35.0, temp))
        self.pending_target_temp = clamped
        self.pending_target_temp_time = time.time()
        if self.data:
            self.data["target_temperature"] = clamped
            self.async_update_listeners()

        raw_val = int(round(clamped * 10.0))
        cmd = f"{CMD_SET_TEMP_PREFIX}{raw_val:04x}"
        return await self.async_send_command_with_burst(cmd)

    async def async_set_flur_fan(self, speed: int) -> bool:
        """Set Flur Luftheizung fan speed (0=Aus, 1..5=P1..P5, 6=Auto) with optimistic lock and burst verification."""
        speed_clamped = max(0, min(6, speed))
        self.pending_flur_fan = speed_clamped
        self.pending_flur_fan_time = time.time()
        if self.data:
            self.data["fan_flur"] = speed_clamped
            self.async_update_listeners()

        cmd = f"{CMD_SET_FAN_FLUR_PREFIX}{speed_clamped:04x}"
        return await self.async_send_command_with_burst(cmd)

    async def async_set_luftzufuhr1_fan(self, speed: int) -> bool:
        """Set Luftzufuhr 1 (Brennraum / 0266) fan speed (0=Aus, 1..5=P1..P5, 6=Auto)."""
        speed_clamped = max(0, min(6, speed))
        cmd = f"{CMD_SET_FAN_KANAL1_PREFIX}{speed_clamped:04x}"
        return await self.async_send_command(cmd)

    async def async_set_kanal2_fan(self, speed: int) -> bool:
        """Set Luftzufuhr 2 (Brennraum / 027e) fan speed (0=Aus, 1..5=P1..P5, 6=Auto)."""
        speed_clamped = max(0, min(6, speed))
        cmd = f"{CMD_SET_FAN_KANAL2_PREFIX}{speed_clamped:04x}"
        return await self.async_send_command(cmd)

    async def async_set_power_level(self, level: int) -> bool:
        """Set combustion power level (1..5 or 6=Auto)."""
        clamped = max(1, min(6, level))
        cmd = f"{CMD_SET_POWER_PREFIX}{clamped:04x}"
        return await self.async_send_command(cmd)

    async def async_turn_on(self) -> bool:
        """Turn on the stove."""
        return await self.async_send_command(CMD_TURN_ON)

    async def async_turn_off(self) -> bool:
        """Turn off the stove."""
        return await self.async_send_command(CMD_TURN_OFF)

    def refill_bag(self) -> None:
        """Add 1 bag (15kg) of pellets."""
        self.pellet_level = min(self.tank_capacity, self.pellet_level + DEFAULT_BAG_WEIGHT_KG)
        if self.data:
            self.data["pellet_level_kg"] = round(self.pellet_level, 2)
            self.data["pellet_percent"] = round((self.pellet_level / self.tank_capacity) * 100.0, 1)
        self.async_set_updated_data(self.data)
        self.hass.async_create_task(self.async_save_pellet_storage())

    def refill_full(self) -> None:
        """Refill tank to full 20kg."""
        self.pellet_level = self.tank_capacity
        if self.data:
            self.data["pellet_level_kg"] = round(self.pellet_level, 2)
            self.data["pellet_percent"] = 100.0
        self.async_set_updated_data(self.data)
        self.hass.async_create_task(self.async_save_pellet_storage())
