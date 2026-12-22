"""Driver per wallbox Tuya controllate tramite il cloud (proprietà `x_*`).

Usa `tinytuya` (chiamate sincrone, eseguite in un executor): rinnova da solo il token.
Le chiamate replicano quelle già in uso con AppDaemon: lettura delle proprietà dello shadow
e scrittura con `shadow/properties/issue`.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Callable
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from ..core import WallboxConfig
from .base import CannotConnect, InvalidAuth, WallboxDriver, WallboxState

_LOGGER = logging.getLogger(__name__)

PROPERTIES_URL = "/v2.0/cloud/thing/{device_id}/shadow/properties"
ISSUE_URL = "/v2.0/cloud/thing/{device_id}/shadow/properties/issue"
DEVICE_URL = "/v1.0/devices/{device_id}"
WORKING = 300
CONNECTED_FROM = 200

# DP locali = abilityId del modello cloud (confermato dal produttore per il 140).
# Il 141 è il reset di fabbrica: non compare qui e non può essere scritto.
LOCAL_DPS = {
    "x_work_state": 101,
    "x_metrics": 102,
    "x_work_st_debug": 109,
    "x_do_charge": 140,
    "x_do_reboot": 142,
    "x_charge_current": 150,
}
LOCAL_RETRY_S = 300  # dopo un errore in LAN, prossimo tentativo tra 5 minuti
LOCAL_WRITABLE = {"x_do_charge", "x_do_reboot", "x_charge_current"}


def parse_properties(result: dict[str, Any]) -> WallboxState:
    """Converte la risposta dello shadow in uno stato (funzione pura, testabile)."""
    if not result.get("success", False):
        raise CannotConnect(f"Risposta Tuya non riuscita: {result}")
    properties = result.get("result", {}).get("properties", [])
    if not properties:
        raise CannotConnect("Proprietà Tuya vuote")
    parsed = {item["code"]: item["value"] for item in properties}
    times = [
        item["time"]
        for item in properties
        if item.get("code") in ("x_work_state", "x_metrics", "x_work_st_debug")
        and isinstance(item.get("time"), int | float)
    ]
    reported_at = dt_util.utc_from_timestamp(max(times) / 1000) if times else None
    return parse_values(parsed, reported_at)


def parse_values(parsed: dict[str, Any], reported_at: Any = None) -> WallboxState:
    """Stato dai valori per codice (`x_*`), che arrivino dal cloud o dalla LAN."""
    work_state = int(parsed.get("x_work_state", 0))
    try:
        metrics = json.loads(parsed.get("x_metrics", "{}"))
    except (TypeError, ValueError):
        metrics = {}
    l1 = metrics.get("L1", [0, 0, 0])
    voltage = float(l1[0]) / 10 if len(l1) > 0 else 0.0
    current = float(l1[1]) / 10 if len(l1) > 1 else 0.0
    power = float(metrics.get("p", 0)) * 100
    return WallboxState(
        work_state=work_state,
        debug=str(parsed.get("x_work_st_debug", "")),
        connected=work_state >= CONNECTED_FROM,
        charging=work_state == WORKING or power > 100,
        setpoint_a=int(parsed.get("x_charge_current", 6)),
        do_charge=bool(parsed.get("x_do_charge", False)),
        power_w=power,
        voltage_v=voltage,
        current_a=current,
        reported_at=reported_at,
    )


class WallboxOffline(CannotConnect):
    """Il cloud Tuya non vede la wallbox: i comandi non possono arrivare."""


class TuyaWallbox(WallboxDriver):
    def __init__(
        self,
        hass: HomeAssistant,
        *,
        region: str,
        api_key: str,
        api_secret: str,
        device_id: str,
        wallbox_cfg: Callable[[], WallboxConfig],
        local_host: str | None = None,
        local_key: str | None = None,
        local_version: float = 3.5,
    ) -> None:
        self._hass = hass
        self._local_host = (local_host or "").strip() or None
        self._local_key = (local_key or "").strip() or None
        self._local_version = float(local_version)
        self._local_failed = False
        self._local_retry_at: float | None = None
        self._region = region
        self._key = api_key
        self._secret = api_secret
        self._device_id = device_id
        self._cfg = wallbox_cfg
        self._cloud: Any = None
        self._lock = asyncio.Lock()
        self._start_task: asyncio.Task[None] | None = None
        self._stop_check_task: asyncio.Task[None] | None = None
        self._last_stop_reboot: float | None = None

    # ------------------------------------------------------------------ cloud

    def _connect_sync(self) -> Any:
        import tinytuya  # import tardivo: la libreria stampa avvisi all'importazione

        try:
            cloud = tinytuya.Cloud(
                apiRegion=self._region,
                apiKey=self._key,
                apiSecret=self._secret,
                apiDeviceID=self._device_id,
            )
        except TypeError as err:
            raise InvalidAuth(str(err)) from err
        if not cloud.token:
            error = getattr(cloud, "error", None) or {}
            text = json.dumps(error) if error else "token non ottenuto"
            lowered = text.lower()
            if "sign" in lowered or "clientid" in lowered or "secret" in lowered:
                raise InvalidAuth(text)
            raise CannotConnect(text)
        return cloud

    def _request_sync(self, url: str, post: dict[str, Any] | None = None) -> dict[str, Any]:
        if self._cloud is None:
            self._cloud = self._connect_sync()
        try:
            # stessa chiamata degli script AppDaemon: action esplicita, corpo {"properties": ...}
            result = (
                self._cloud.cloudrequest(url, action="POST", post=post)
                if post
                else self._cloud.cloudrequest(url)
            )
        except Exception as err:  # errori di rete della libreria
            self._cloud = None
            raise CannotConnect(str(err)) from err
        if not isinstance(result, dict):
            self._cloud = None
            raise CannotConnect(f"Nessuna risposta da Tuya: {result!r}")
        return result

    async def _request(self, url: str, post: dict[str, Any] | None = None) -> dict[str, Any]:
        async with self._lock:
            return await self._hass.async_add_executor_job(self._request_sync, url, post)

    # ------------------------------------------------------------------ LAN

    @property
    def local(self) -> bool:
        """LAN configurata e non in pausa dopo un errore (non si insiste su una wallbox giù)."""
        if not (self._local_host and self._local_key):
            return False
        return self._local_retry_at is None or time.monotonic() >= self._local_retry_at

    def _local_sync(self, values: dict[int, Any] | None = None) -> dict[str, Any]:
        import tinytuya

        dev = tinytuya.Device(
            self._device_id,
            address=self._local_host,
            local_key=self._local_key,
            version=self._local_version,
            persist=False,
        )
        dev.set_socketTimeout(5)
        dev.set_socketRetryLimit(2)
        try:
            if values is None:
                result = dev.status()
            elif len(values) == 1:
                ((dp, value),) = values.items()
                result = dev.set_value(dp, value)
            else:
                result = dev.set_multiple_values(values)
        finally:
            dev.close()
        if not isinstance(result, dict) or "Error" in result:
            raise CannotConnect(f"Wallbox non raggiungibile in LAN: {result!r}")
        return result

    async def _local(self, values: dict[int, Any] | None = None) -> dict[str, Any]:
        async with self._lock:
            result = await self._hass.async_add_executor_job(self._local_sync, values)
        if self._local_failed:
            _LOGGER.info("Wallbox di nuovo raggiungibile in LAN")
            self._local_failed = False
        self._local_retry_at = None
        return result

    def _local_down(self, err: Exception) -> None:
        if not self._local_failed:
            _LOGGER.warning("LAN non disponibile, uso il cloud: %s", err)
        self._local_failed = True
        self._local_retry_at = time.monotonic() + LOCAL_RETRY_S

    async def _issue(self, properties: dict[str, Any]) -> None:
        if self.local:
            if not set(properties) <= LOCAL_WRITABLE:
                raise CannotConnect(f"Proprietà non scrivibili in LAN: {sorted(properties)}")
            values = {LOCAL_DPS[code]: value for code, value in properties.items()}
            try:
                result = await self._local(values)
                _LOGGER.info("Comando LAN %s: %s", values, result)
                return
            except CannotConnect as err:
                self._local_down(err)
        await self._issue_cloud(properties)

    async def _issue_cloud(self, properties: dict[str, Any]) -> None:
        url = ISSUE_URL.format(device_id=self._device_id)
        result = await self._request(url, {"properties": properties})
        _LOGGER.info("Comando %s: %s", properties, result)
        if result.get("success", False):
            return
        # formato alternativo, già usato dal vecchio driver
        alternative = [{"code": code, "value": value} for code, value in properties.items()]
        result = await self._request(url, {"properties": alternative})
        _LOGGER.info("Comando %s (formato alternativo): %s", alternative, result)
        if not result.get("success", False):
            await self._raise_if_offline()
            raise CannotConnect(f"Comando rifiutato da Tuya: {result}")

    async def _raise_if_offline(self) -> None:
        """Dopo un rifiuto: se il cloud dice che la wallbox è offline, lo si dice chiaramente.

        Le letture dello shadow restano disponibili anche offline (sono l'ultima copia nel
        cloud), quindi l'integrazione può credere che la wallbox carichi ancora.
        """
        try:
            info = await self._request(DEVICE_URL.format(device_id=self._device_id))
        except CannotConnect:
            return
        if not info.get("success", False) or info.get("result", {}).get("online") is not False:
            return
        seen = info["result"].get("update_time")
        when = (
            f" (ultimo contatto {dt_util.as_local(dt_util.utc_from_timestamp(seen)):%d/%m %H:%M})"
            if isinstance(seen, int | float)
            else ""
        )
        raise WallboxOffline(
            f"Wallbox offline nel cloud Tuya{when}: il comando non può arrivare. "
            "Controlla il Wi-Fi della wallbox"
        )

    # ------------------------------------------------------------------ interfaccia

    async def async_read(self) -> WallboxState:
        if self.local:
            try:
                dps = (await self._local()).get("dps", {})
                if str(LOCAL_DPS["x_work_state"]) in dps:
                    return parse_values(
                        {code: dps[str(dp)] for code, dp in LOCAL_DPS.items() if str(dp) in dps},
                        dt_util.utcnow(),
                    )
                # la wallbox a volte risponde solo con i DP cambiati: si legge dal cloud
            except CannotConnect as err:
                self._local_down(err)
        result = await self._request(PROPERTIES_URL.format(device_id=self._device_id))
        return parse_properties(result)

    async def async_set_current(self, amps: int) -> None:
        cfg = self._cfg()
        amps = max(cfg.min_current_a, min(cfg.max_current_a, int(amps)))
        await self._issue({"x_charge_current": amps})

    async def async_start(self, amps: int) -> None:
        await self._cancel_start()
        await self._cancel_stop_check()
        self._start_task = self._hass.async_create_background_task(
            self._start_sequence(amps), name="solar_surplus_start"
        )

    async def _start_sequence(self, amps: int) -> None:
        cfg = self._cfg()
        try:
            await self.async_set_current(amps)
            await asyncio.sleep(cfg.start_command_delay_s)
            state = await self.async_read()
            if state.work_state != WORKING and cfg.reboot_before_start:
                _LOGGER.info(
                    "Riavvio della wallbox prima dell'avvio (attesa %ss)", cfg.reboot_delay_s
                )
                await self.async_reboot()
                await asyncio.sleep(cfg.reboot_delay_s)
            await self._issue({"x_do_charge": True})
        except asyncio.CancelledError:
            raise
        except Exception:
            _LOGGER.exception("Avvio della ricarica non riuscito")

    async def async_stop(self) -> str | None:
        """Ferma la ricarica; se Tuya rifiuta lo stop, riprova e poi riavvia la wallbox.

        Il cloud a volte risponde 501 a `x_do_charge: false` (lo stesso capita all'avvio, per
        questo esiste il riavvio prima dell'avvio). Il riavvio apre il contattore e interrompe
        la ricarica; dopo il riavvio si verifica lo stato e si ripete lo stop.
        """
        await self._cancel_start()
        cfg = self._cfg()
        try:
            await self._issue({"x_do_charge": False})
            return None
        except WallboxOffline:
            raise  # né ripetere né riavviare può funzionare finché è offline
        except CannotConnect as first:
            _LOGGER.warning(
                "Stop rifiutato, nuovo tentativo tra %ss: %s", cfg.stop_retry_delay_s, first
            )
            error = first
        await asyncio.sleep(cfg.stop_retry_delay_s)
        try:
            await self._issue({"x_do_charge": False})
            return "Stop riuscito al secondo tentativo"
        except WallboxOffline:
            raise
        except CannotConnect as second:
            error = second
        if not cfg.reboot_on_stop_failure:
            raise error
        now = time.monotonic()
        cooldown = cfg.stop_reboot_cooldown_min * 60
        if self._last_stop_reboot is not None and now - self._last_stop_reboot < cooldown:
            raise CannotConnect(
                f"{error} (riavvio di emergenza già fatto da meno di "
                f"{cfg.stop_reboot_cooldown_min:.0f} min)"
            )
        try:
            await self.async_reboot()
        except CannotConnect as reboot_error:
            raise CannotConnect(
                f"{error}; anche il riavvio è stato rifiutato: {reboot_error}"
            ) from None
        self._last_stop_reboot = now
        await self._cancel_stop_check()
        self._stop_check_task = self._hass.async_create_background_task(
            self._after_stop_reboot(), name="solar_surplus_stop_check"
        )
        return "Stop rifiutato da Tuya: wallbox riavviata per interrompere la ricarica"

    async def _after_stop_reboot(self) -> None:
        cfg = self._cfg()
        try:
            await asyncio.sleep(cfg.reboot_delay_s)
            state = await self.async_read()
            # x_do_charge nello shadow non si aggiorna mai (la wallbox non lo riporta): conta
            # solo lo stato di lavoro e la potenza
            if state.charging:
                _LOGGER.warning("Dopo il riavvio la wallbox carica ancora: ripeto lo stop")
                await self._issue({"x_do_charge": False})
        except asyncio.CancelledError:
            raise
        except Exception:
            _LOGGER.exception("Verifica dopo il riavvio di emergenza non riuscita")

    async def async_reboot(self) -> None:
        await self._issue({"x_do_reboot": True})

    async def async_shutdown(self) -> None:
        await self._cancel_start()
        await self._cancel_stop_check()

    async def _cancel_stop_check(self) -> None:
        task, self._stop_check_task = self._stop_check_task, None
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _cancel_start(self) -> None:
        task, self._start_task = self._start_task, None
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    @property
    def start_latency_s(self) -> float:
        cfg = self._cfg()
        return cfg.start_command_delay_s + (cfg.reboot_delay_s if cfg.reboot_before_start else 0)

    async def async_validate(self) -> WallboxState:
        """Controllo usato dal config flow: connessione e una lettura."""
        return await self.async_read()
