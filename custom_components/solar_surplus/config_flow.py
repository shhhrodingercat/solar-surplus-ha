"""Config flow guidato: credenziali Tuya, schema di misura, sensori, soglie facoltative.

Passi: credenziali → schema di misura → sensori dello schema → opzioni (sole, batteria,
calendario, file YAML facoltativo) → «vuoi impostare le soglie?» → soglie (facoltativo).
Le opzioni dell'integrazione ripetono gli stessi passi, senza credenziali e soglie.
"""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
    TimeSelector,
)

from .const import (
    API_REGIONS,
    CONF_API_KEY,
    CONF_API_REGION,
    CONF_API_SECRET,
    CONF_CONFIG_PATH,
    CONF_DEVICE_ID,
    CONF_DRIVER,
    CONF_INITIAL_SETTINGS,
    CONF_LOCAL_HOST,
    CONF_LOCAL_KEY,
    CONF_LOCAL_VERSION,
    CONF_SOURCES,
    DEFAULT_DRIVER,
    DOMAIN,
    LOCAL_VERSIONS,
)
from .core import DAYS, WallboxConfig, load_config
from .core.config import DEFAULT_WORK_DAYS
from .drivers import DRIVERS, CannotConnect, InvalidAuth
from .readings import describe_readings
from .yaml_config import REQUIRED_SOURCES, ConfigError, build_sources, load_yaml_config

_LOGGER = logging.getLogger(__name__)

PROFILES = tuple(REQUIRED_SOURCES)

# campi di ogni schema di misura: (chiave, tipo, obbligatorio)
PROFILE_FIELDS: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "net_abs": (("production", "sensor", True), ("meter", "sensor", True)),
    "house_signed": (
        ("meter", "sensor", True),
        ("invert_sign", "bool", False),
        ("production", "sensor", False),
    ),
    "grid_signed": (
        ("meter", "sensor", True),
        ("invert_sign", "bool", False),
        ("production", "sensor", False),
    ),
    "load_gross": (
        ("production", "sensor", True),
        ("meter", "sensor", True),
        ("consumption_includes_wallbox", "bool", False),
    ),
    "export_import": (
        ("export", "sensor", True),
        ("import", "sensor", True),
        ("production", "sensor", False),
    ),
}

EXTRA_FIELDS: tuple[tuple[str, str], ...] = (
    ("sun", "sun"),
    ("car_battery", "sensor"),
    ("remaining_production", "sensor"),
    ("telework_calendar", "calendar"),
)

# soglie proponibili nel config flow: (chiave del form, impostazione, min, max, passo, unità)
THRESHOLDS: tuple[tuple[str, str, float, float, float, str], ...] = (
    ("start_export_w", "solar.start_export_w", 0, 5000, 50, "W"),
    ("stop_import_w", "solar.stop_import_w", 0, 5000, 50, "W"),
    ("boost_export_w", "solar.boost_export_w", 0, 5000, 50, "W"),
    ("stop_delay_min", "solar.stop_delay_min", 1, 240, 1, "min"),
    ("base_current_a", "solar.base_current_a", 6, 16, 1, "A"),
    ("boost_current_a", "solar.boost_current_a", 6, 16, 1, "A"),
    ("night_min_battery_pct", "night.min_battery_pct", 0, 100, 1, "%"),
    ("night_current_a", "night.current_a", 6, 16, 1, "A"),
    ("battery_capacity_kwh", "night.battery_capacity_kwh", 10, 150, 1, "kWh"),
)
INT_FORM_KEYS = {"base_current_a", "boost_current_a", "night_current_a"}


def _resolve(hass: Any, value: str) -> str:
    from . import resolve_config_path

    return resolve_config_path(hass, value)


def _default_threshold(setting: str) -> float:
    section, name = setting.split(".")
    return getattr(getattr(load_config(), section), name)


class MeasureStepsMixin:
    """Passi comuni al config flow e alle opzioni: schema di misura, sensori, extra."""

    hass: Any
    _data: dict[str, Any]

    async def _after_extras(self) -> ConfigFlowResult:
        raise NotImplementedError

    # ---------------------------------------------------------------- schema di misura

    async def async_step_measure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            self._data["profile"] = user_input["profile"]
            return await getattr(self, f"async_step_sources_{user_input['profile']}")()
        schema = vol.Schema(
            {
                vol.Required(
                    "profile", default=self._data.get("profile", "net_abs")
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=list(PROFILES),
                        translation_key="profile",
                        mode=SelectSelectorMode.LIST,
                    )
                )
            }
        )
        return self.async_show_form(step_id="measure", data_schema=schema)  # type: ignore[attr-defined]

    # ---------------------------------------------------------------- sensori dello schema

    async def _sources_step(
        self, profile: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            candidate = {**self._data, **user_input, "profile": profile}
            try:
                build_sources(self._clean(candidate))
            except ConfigError as err:
                _LOGGER.warning("Sensori non validi: %s", err)
                errors["base"] = "missing_sensor"
            else:
                self._data.update(user_input)
                return await self.async_step_check()

        current = {**self._data, **(user_input or {})}
        fields: dict[Any, Any] = {}
        for key, kind, required in PROFILE_FIELDS[profile]:
            if kind == "bool":
                fields[vol.Optional(key, default=bool(current.get(key, False)))] = BooleanSelector()
                continue
            selector = EntitySelector(EntitySelectorConfig(domain="sensor"))
            value = current.get(key)
            if required:
                marker: Any = vol.Required(key, default=value) if value else vol.Required(key)
            else:
                marker = vol.Optional(key, description={"suggested_value": value})
            fields[marker] = selector
        return self.async_show_form(  # type: ignore[attr-defined]
            step_id=f"sources_{profile}", data_schema=vol.Schema(fields), errors=errors
        )

    async def async_step_sources_net_abs(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._sources_step("net_abs", user_input)

    async def async_step_sources_house_signed(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._sources_step("house_signed", user_input)

    async def async_step_sources_grid_signed(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._sources_step("grid_signed", user_input)

    async def async_step_sources_load_gross(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._sources_step("load_gross", user_input)

    async def async_step_sources_export_import(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._sources_step("export_import", user_input)

    # ---------------------------------------------------------------- verifica delle letture

    async def async_step_check(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            if user_input["ok"]:
                return await self.async_step_extras()
            return await self.async_step_measure()
        sources = build_sources(self._clean(self._data))
        placeholders = describe_readings(self.hass, sources, self.hass.config.language)
        return self.async_show_form(  # type: ignore[attr-defined]
            step_id="check",
            data_schema=vol.Schema({vol.Required("ok", default=True): BooleanSelector()}),
            description_placeholders=placeholders,
        )

    # ---------------------------------------------------------------- extra e file YAML

    async def async_step_extras(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            candidate = {**self._data, **user_input}
            path = (user_input.get(CONF_CONFIG_PATH) or "").strip()
            try:
                fallback = build_sources(self._clean(candidate))
                if path:
                    await self.hass.async_add_executor_job(
                        load_yaml_config, _resolve(self.hass, path), fallback
                    )
            except ConfigError as err:
                _LOGGER.warning("Configurazione non valida: %s", err)
                errors[CONF_CONFIG_PATH if path else "base"] = "invalid_config"
            else:
                for key, _ in EXTRA_FIELDS:
                    if user_input.get(key):
                        self._data[key] = user_input[key]
                    else:
                        self._data.pop(key, None)
                self._data[CONF_CONFIG_PATH] = path
                return await self._after_extras()

        current = {**self._data, **(user_input or {})}
        fields: dict[Any, Any] = {}
        for key, domain in EXTRA_FIELDS:
            value = current.get(key) or ("sun.sun" if key == "sun" else None)
            fields[vol.Optional(key, description={"suggested_value": value})] = EntitySelector(
                EntitySelectorConfig(domain=domain)
            )
        fields[
            vol.Optional(
                CONF_CONFIG_PATH, description={"suggested_value": current.get(CONF_CONFIG_PATH, "")}
            )
        ] = TextSelector(TextSelectorConfig())
        return self.async_show_form(  # type: ignore[attr-defined]
            step_id="extras", data_schema=vol.Schema(fields), errors=errors
        )

    @staticmethod
    def _clean(data: dict[str, Any]) -> dict[str, Any]:
        """Estrae dalle risposte del form solo le chiavi delle sorgenti, senza valori vuoti."""
        from .yaml_config import SOURCE_KEYS

        return {key: data[key] for key in SOURCE_KEYS if data.get(key) not in (None, "")}

    def _sources_for_entry(self) -> dict[str, Any]:
        return self._clean(self._data)


class SolarSurplusConfigFlow(MeasureStepsMixin, ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._credentials: dict[str, Any] = {}

    # ---------------------------------------------------------------- credenziali

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            await self.async_set_unique_id(user_input[CONF_DEVICE_ID].strip())
            self._abort_if_unique_id_configured()
            errors = await self._validate_credentials(user_input)
            if not errors:
                self._credentials = {k: v.strip() for k, v in user_input.items()}
                return await self.async_step_measure()

        current = user_input or {}
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_API_REGION, default=current.get(CONF_API_REGION, "eu")
                ): SelectSelector(
                    SelectSelectorConfig(options=API_REGIONS, translation_key="region")
                ),
                vol.Required(CONF_API_KEY, default=current.get(CONF_API_KEY, "")): str,
                vol.Required(CONF_API_SECRET): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
                vol.Required(CONF_DEVICE_ID, default=current.get(CONF_DEVICE_ID, "")): str,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def _validate_credentials(self, data: dict[str, Any]) -> dict[str, str]:
        driver = DRIVERS[DEFAULT_DRIVER](
            self.hass,
            region=data[CONF_API_REGION],
            api_key=data[CONF_API_KEY].strip(),
            api_secret=data[CONF_API_SECRET].strip(),
            device_id=data[CONF_DEVICE_ID].strip(),
            wallbox_cfg=WallboxConfig,
        )
        try:
            await driver.async_read()
        except InvalidAuth:
            return {"base": "invalid_auth"}
        except CannotConnect as err:
            _LOGGER.warning("Wallbox non raggiungibile: %s", err)
            return {"base": "cannot_connect"}
        return {}

    # ---------------------------------------------------------------- soglie facoltative

    async def _after_extras(self) -> ConfigFlowResult:
        # senza la batteria dell'auto non c'è ricarica notturna: la programmazione non serve
        if self._data.get("car_battery"):
            return await self.async_step_schedule()
        return await self.async_step_ask_thresholds()

    async def async_step_schedule(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            self._data["schedule_days"] = list(user_input["days"])
            return await self.async_step_ask_thresholds()
        schema = vol.Schema(
            {
                vol.Required(
                    "days", default=self._data.get("schedule_days", list(DEFAULT_WORK_DAYS))
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=list(DAYS),
                        multiple=True,
                        translation_key="weekday",
                        mode=SelectSelectorMode.LIST,
                    )
                )
            }
        )
        return self.async_show_form(step_id="schedule", data_schema=schema)

    async def async_step_ask_thresholds(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            if user_input["set_thresholds"]:
                return await self.async_step_thresholds()
            return self._create()
        schema = vol.Schema({vol.Required("set_thresholds", default=False): BooleanSelector()})
        return self.async_show_form(step_id="ask_thresholds", data_schema=schema)

    async def async_step_thresholds(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            overrides = self._overrides(user_input)
            try:
                load_config(self._nested(overrides))
            except ValueError as err:
                _LOGGER.warning("Soglie non valide: %s", err)
                errors["base"] = "invalid_thresholds"
            else:
                self._data[CONF_INITIAL_SETTINGS] = overrides
                return self._create()

        current = user_input or {}
        fields: dict[Any, Any] = {}
        for form_key, setting, minimum, maximum, step, unit in THRESHOLDS:
            default = current.get(form_key, _default_threshold(setting))
            fields[vol.Required(form_key, default=default)] = NumberSelector(
                NumberSelectorConfig(
                    min=minimum,
                    max=maximum,
                    step=step,
                    unit_of_measurement=unit,
                    mode=NumberSelectorMode.BOX,
                )
            )
        fields[vol.Required("ready_time", default=current.get("ready_time", "07:30:00"))] = (
            TimeSelector()
        )
        return self.async_show_form(
            step_id="thresholds", data_schema=vol.Schema(fields), errors=errors
        )

    @staticmethod
    def _overrides(user_input: dict[str, Any]) -> dict[str, Any]:
        overrides: dict[str, Any] = {}
        for form_key, setting, *_ in THRESHOLDS:
            value = user_input[form_key]
            overrides[setting] = int(value) if form_key in INT_FORM_KEYS else float(value)
        overrides["night.ready_time"] = str(user_input["ready_time"])[:5]
        return overrides

    @staticmethod
    def _nested(overrides: dict[str, Any]) -> dict[str, Any]:
        nested: dict[str, Any] = {}
        for dotted, value in overrides.items():
            section, name = dotted.split(".")
            nested.setdefault(section, {})[name] = value
        return nested

    def _create(self) -> ConfigFlowResult:
        data = {
            **self._credentials,
            CONF_DRIVER: DEFAULT_DRIVER,
            CONF_SOURCES: self._sources_for_entry(),
            CONF_CONFIG_PATH: self._data.get(CONF_CONFIG_PATH, ""),
        }
        initial = dict(self._data.get(CONF_INITIAL_SETTINGS) or {})
        days = self._data.get("schedule_days")
        if days is not None:
            initial.update({f"night.day.{day}.enabled": day in days for day in DAYS})
        if initial:
            data[CONF_INITIAL_SETTINGS] = initial
        return self.async_create_entry(title="Solar Surplus", data=data)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: Any) -> OptionsFlow:
        return SolarSurplusOptionsFlow()


class SolarSurplusOptionsFlow(MeasureStepsMixin, OptionsFlow):
    """Ripete schema di misura, sensori ed extra senza rifare la configurazione."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="init", menu_options=["measure_start", "local"])

    async def async_step_local(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Controllo in LAN (tinytuya): IP, local key e protocollo. Campi vuoti = solo cloud."""
        data = self.config_entry.data
        if user_input is not None:
            host = (user_input.get(CONF_LOCAL_HOST) or "").strip()
            key = (user_input.get(CONF_LOCAL_KEY) or "").strip() or data.get(CONF_LOCAL_KEY, "")
            new = {**data, CONF_LOCAL_VERSION: user_input[CONF_LOCAL_VERSION]}
            if host and key:
                new.update({CONF_LOCAL_HOST: host, CONF_LOCAL_KEY: key})
            else:
                new.pop(CONF_LOCAL_HOST, None)
                new.pop(CONF_LOCAL_KEY, None)
            self.hass.config_entries.async_update_entry(self.config_entry, data=new)
            return self.async_create_entry(data={})
        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_LOCAL_HOST, description={"suggested_value": data.get(CONF_LOCAL_HOST, "")}
                ): str,
                vol.Optional(CONF_LOCAL_KEY): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
                vol.Required(
                    CONF_LOCAL_VERSION, default=data.get(CONF_LOCAL_VERSION, "3.5")
                ): SelectSelector(SelectSelectorConfig(options=LOCAL_VERSIONS)),
            }
        )
        return self.async_show_form(step_id="local", data_schema=schema)

    async def async_step_measure_start(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        data = self.config_entry.data
        self._data = {
            **(data.get(CONF_SOURCES) or {}),
            CONF_CONFIG_PATH: data.get(CONF_CONFIG_PATH, ""),
        }
        return await self.async_step_measure()

    async def _after_extras(self) -> ConfigFlowResult:
        self.hass.config_entries.async_update_entry(
            self.config_entry,
            data={
                **self.config_entry.data,
                CONF_SOURCES: self._sources_for_entry(),
                CONF_CONFIG_PATH: self._data.get(CONF_CONFIG_PATH, ""),
            },
        )
        return self.async_create_entry(data={})
