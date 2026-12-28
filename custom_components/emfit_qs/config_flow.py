"""Config flow. One entry per mat, fed by the Emfit cloud (email/password/
device id, validated by a real login), the controller's local push (serial
number; HA makes a webhook for the controller to POST to), or both. A cloud
entry can add local push later from its options."""

from __future__ import annotations

import asyncio
import logging
import secrets
from typing import Any

import aiohttp

import voluptuous as vol

from homeassistant.components import persistent_notification, webhook
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.network import NoURLAvailableError
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .api import EmfitApiError, EmfitAuthError, EmfitCloudClient
from .const import (
    CONF_AUTO_REPORT,
    CONF_BUFFER_HOURS,
    CONF_HISTORY_DAYS,
    CONF_IMPORT_HISTORY,
    CONF_POLL_INTERVAL,
    CONF_PUSH_SEEN,
    CONF_REPORT_RETENTION_DAYS,
    CONF_SERIAL,
    CONF_STALE_S,
    CONF_TOKEN,
    CONF_WEBHOOK_ID,
    DEFAULT_AUTO_REPORT,
    DEFAULT_BUFFER_HOURS,
    DEFAULT_HISTORY_DAYS,
    DEFAULT_POLL_INTERVAL,
    DEFAULT_REPORT_RETENTION_DAYS,
    DEFAULT_STALE_S,
    DOMAIN,
    MAX_BUFFER_HOURS,
    MAX_HISTORY_DAYS,
    MAX_REPORT_RETENTION_DAYS,
    MIN_POLL_INTERVAL,
    push_target_issue_id,
)

_LOGGER = logging.getLogger(__name__)

CONF_DEVICE_ID = "device_id"
CONF_HOST = "host"
CONF_LOCAL_PUSH = "local_push"

_POLL = vol.All(int, vol.Range(min=MIN_POLL_INTERVAL, max=600))
_BUFFER = vol.All(int, vol.Range(min=1, max=MAX_BUFFER_HOURS))
_STALE = vol.All(int, vol.Range(min=30, max=600))
_RETENTION = vol.All(int, vol.Range(min=0, max=MAX_REPORT_RETENTION_DAYS))
_HISTORY_DAYS = vol.All(int, vol.Range(min=1, max=MAX_HISTORY_DAYS))
# Masked in the form, like every other Home Assistant password field.
_PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


def webhook_url(hass: HomeAssistant, webhook_id: str) -> str:
    """The URL to type into the controller: internal, plain http."""
    try:
        return webhook.async_generate_url(
            hass, webhook_id, allow_external=False, prefer_external=False
        )
    except NoURLAvailableError:
        return f"http://<home-assistant-ip>:8123{webhook.async_generate_path(webhook_id)}"


def _local_data(user_input: dict[str, Any]) -> dict[str, Any]:
    data = {
        CONF_SERIAL: user_input[CONF_SERIAL].strip().upper(),
        CONF_WEBHOOK_ID: webhook.async_generate_id(),
    }
    if user_input.get(CONF_TOKEN):
        data[CONF_TOKEN] = user_input[CONF_TOKEN]
    return data


_LOCAL_SCHEMA = vol.Schema(
    {vol.Required(CONF_SERIAL): str, vol.Optional(CONF_TOKEN): _PASSWORD}
)


async def async_point_mat(
    hass: HomeAssistant, host: str, port: int, url: str, token: str | None
) -> str | None:
    """Write our webhook into the mat's push settings (the same POST its own
    REST API page makes), then ask the mat whether it can reach us.
    Returns None on success, else an error key."""
    session = async_get_clientsession(hass)
    base = f"http://{host}:{port}"
    body = {
        "server_url": url,
        "username": "",
        "password": "",
        "max_retries": 3,
        "use_https": False,
        "use_rest_api_only": False,  # never cut the mat off the Emfit cloud
        "transmission_interval_s": 20,
        "api_secret": "",
        "auth_type": 2 if token else 0,  # bearer: only this mat's pushes are accepted
        "bearer_token": token or "",
        "custom_header_name": "",
        "custom_text": "",
    }
    timeout = aiohttp.ClientTimeout(total=15)
    try:
        async with session.post(
            f"{base}/sleep_config.json", json=body, timeout=timeout
        ) as r:
            reply = await r.json(content_type=None) if r.status == 200 else None
            ok = isinstance(reply, dict) and reply.get("success")
        if not ok:
            return "mat_rejected"
        async with session.get(
            f"{base}/rest_endpoint_status.json", timeout=timeout
        ) as r:
            status = await r.json(content_type=None) if r.status == 200 else None
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
        _LOGGER.warning("Could not configure the mat at %s: %s", base, err)
        return "mat_unreachable"
    if not isinstance(status, dict) or not status.get("transport_ok"):
        # Never log the push target: the webhook address is a secret, and the
        # mat's status repeats it.
        _LOGGER.warning(
            "Mat at %s did not confirm that it can reach Home Assistant's webhook",
            base,
        )
        return "mat_cannot_reach_ha"
    return None


async def async_mat_push_url(hass: HomeAssistant, host: str, port: int) -> str | None:
    """The push target set on the mat: "" when it has none, None when the mat
    did not give a clear answer (which must never be read as "none")."""
    session = async_get_clientsession(hass)
    try:
        async with session.get(
            f"http://{host}:{port}/rest_endpoint_status.json",
            timeout=aiohttp.ClientTimeout(total=10),
        ) as r:
            if r.status != 200:
                return None
            status = await r.json(content_type=None)
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
        return None
    url = status.get("url") if isinstance(status, dict) else None
    return url.strip() if isinstance(url, str) else None


async def _async_check_push_target(
    hass: HomeAssistant, entry: ConfigEntry, host: str, port: int
) -> None:
    """A mat we already have re-announced itself (reboot, new IP, factory
    reset). Remember its address. If it has no push target, ask the user with a
    repair issue; nothing is written to the mat unless they say yes there."""
    if entry.data.get(CONF_HOST) != host:
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_HOST: host}
        )
    url = await async_mat_push_url(hass, host, port)
    if url is None:
        return
    current = hass.config_entries.async_get_entry(entry.entry_id)
    if current is None or CONF_WEBHOOK_ID not in current.data:
        return  # removed, or local push turned off, while we were asking
    issue_id = push_target_issue_id(entry.entry_id)
    if url:
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        data={"entry_id": entry.entry_id, "host": host, "port": port},
        is_fixable=True,
        is_persistent=False,
        severity=ir.IssueSeverity.WARNING,
        # Only a mat that has sent us readings has "lost" its target. One set
        # up by hand may simply not have been pointed at us yet.
        translation_key="push_target_lost"
        if current.data.get(CONF_PUSH_SEEN)
        else "push_target_unset",
        translation_placeholders={"serial": current.data[CONF_SERIAL], "host": host},
    )


class EmfitQsConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._cloud: dict[str, Any] | None = None
        self._found: dict[str, Any] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="user", menu_options=["cloud", "both", "local"]
        )

    # ----------------------------------------------------------------- cloud

    async def async_step_cloud(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._cloud_form("cloud", user_input, then_local=False)

    async def async_step_both(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._cloud_form("both", user_input, then_local=True)

    async def _cloud_form(
        self, step_id: str, user_input: dict[str, Any] | None, then_local: bool
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await self._async_validate(user_input)
            if not errors:
                await self.async_set_unique_id(user_input[CONF_DEVICE_ID])
                self._abort_if_unique_id_configured()
                if then_local:
                    self._cloud = user_input
                    return await self.async_step_local()
                return self.async_create_entry(
                    title=f"Emfit QS {user_input[CONF_DEVICE_ID]}", data=user_input
                )

        return self.async_show_form(
            step_id=step_id,
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_USERNAME): str,
                    vol.Required(CONF_PASSWORD): _PASSWORD,
                    vol.Required(CONF_DEVICE_ID): str,
                    vol.Optional(CONF_POLL_INTERVAL, default=DEFAULT_POLL_INTERVAL): _POLL,
                    vol.Optional(CONF_BUFFER_HOURS, default=DEFAULT_BUFFER_HOURS): _BUFFER,
                    vol.Optional(CONF_IMPORT_HISTORY, default=False): bool,
                    vol.Optional(CONF_HISTORY_DAYS, default=DEFAULT_HISTORY_DAYS): _HISTORY_DAYS,
                }
            ),
            errors=errors,
        )

    # ----------------------------------------------------------------- local

    async def async_step_local(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            local = _local_data(user_input)
            if self._cloud:  # "both": unique id already set from the device id
                data = {**self._cloud, **local}
                title = f"Emfit QS {self._cloud[CONF_DEVICE_ID]}"
            else:
                await self.async_set_unique_id(f"local_{local[CONF_SERIAL]}")
                self._abort_if_unique_id_configured()
                data = {CONF_BUFFER_HOURS: DEFAULT_BUFFER_HOURS, **local}
                title = f"Emfit QS {local[CONF_SERIAL]}"
            return self.async_create_entry(
                title=title,
                data=data,
                description="local",
                description_placeholders={
                    "webhook_url": webhook_url(self.hass, local[CONF_WEBHOOK_ID])
                },
            )
        return self.async_show_form(step_id="local", data_schema=_LOCAL_SCHEMA)

    # ------------------------------------------------------------- discovery
    # The mat announces _emfit._tcp (TXT serial=...). The user clicks Add; we
    # make the webhook and a token and write them into the mat ourselves, so
    # there is nothing to copy. Mats that don't announce still use "local".

    async def async_step_zeroconf(
        self, discovery_info: ZeroconfServiceInfo
    ) -> ConfigFlowResult:
        serial = str(discovery_info.properties.get("serial", "")).strip().upper()
        if not serial:
            return self.async_abort(reason="not_emfit")
        host = str(discovery_info.ip_address)
        for entry in self._async_current_entries(include_ignore=False):
            if entry.data.get(CONF_SERIAL) == serial:  # local, or cloud + local
                if CONF_WEBHOOK_ID in entry.data:
                    self.hass.async_create_task(
                        _async_check_push_target(
                            self.hass, entry, host, discovery_info.port or 80
                        )
                    )
                return self.async_abort(reason="already_configured")
        await self.async_set_unique_id(f"local_{serial}")
        self._abort_if_unique_id_configured(updates={CONF_HOST: host})
        self._found = {
            CONF_SERIAL: serial,
            CONF_HOST: host,
            "port": discovery_info.port or 80,
            "fw": str(discovery_info.properties.get("fw", "")),
        }
        self.context["title_placeholders"] = {"name": f"Emfit QS {serial}"}
        return await self.async_step_discovery_confirm()

    async def async_step_discovery_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        f = self._found
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {
                CONF_BUFFER_HOURS: DEFAULT_BUFFER_HOURS,
                CONF_SERIAL: f[CONF_SERIAL],
                CONF_WEBHOOK_ID: webhook.async_generate_id(),
                CONF_TOKEN: secrets.token_urlsafe(24),
                CONF_HOST: f[CONF_HOST],
                CONF_PUSH_SEEN: True,  # we set the target ourselves, just below
            }
            url = webhook_url(self.hass, data[CONF_WEBHOOK_ID])
            if "<home-assistant-ip>" in url:
                errors["base"] = "no_internal_url"
            else:
                err = await async_point_mat(
                    self.hass, f[CONF_HOST], f["port"], url, data[CONF_TOKEN]
                )
                if err is None:
                    return self.async_create_entry(
                        title=f"Emfit QS {f[CONF_SERIAL]}", data=data
                    )
                errors["base"] = err
        return self.async_show_form(
            step_id="discovery_confirm",
            description_placeholders={
                "serial": f[CONF_SERIAL],
                "host": f[CONF_HOST],
                "fw": f["fw"] or "?",
            },
            errors=errors,
        )

    # ---------------------------------------------------------------- reauth

    async def async_step_reauth(
        self, entry_data: dict[str, Any]
    ) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        reauth_entry = self._get_reauth_entry()
        if user_input is not None:
            merged = {**reauth_entry.data, **user_input}
            errors = await self._async_validate(merged)
            if not errors:
                return self.async_update_reload_and_abort(
                    reauth_entry, data=merged
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_USERNAME): str,
                    vol.Required(CONF_PASSWORD): _PASSWORD,
                }
            ),
            errors=errors,
        )

    async def _async_validate(self, data: dict[str, Any]) -> dict[str, str]:
        client = EmfitCloudClient(
            async_get_clientsession(self.hass),
            data[CONF_USERNAME],
            data[CONF_PASSWORD],
        )
        try:
            await client.async_login()
        except EmfitAuthError:
            return {"base": "invalid_auth"}
        except EmfitApiError:
            return {"base": "cannot_connect"}

        if CONF_DEVICE_ID in data:
            try:
                await client.async_get(f"device/status/{data[CONF_DEVICE_ID]}")
            except EmfitApiError:
                return {CONF_DEVICE_ID: "invalid_device"}
        return {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return EmfitQsOptionsFlow()


class EmfitQsOptionsFlow(OptionsFlow):
    """Tuning, and (cloud entries) turning local push on or off."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self.config_entry
        cloud = CONF_USERNAME in entry.data
        local = CONF_WEBHOOK_ID in entry.data

        if user_input is not None:
            opts = dict(user_input)
            want_local = opts.pop(CONF_LOCAL_PUSH, local)
            serial = (opts.pop(CONF_SERIAL, "") or "").strip().upper()
            token = opts.pop(CONF_TOKEN, "")
            if cloud and want_local and not local:
                if not serial:
                    return self._form(entry, errors={CONF_SERIAL: "serial_required"})
                new = _local_data({CONF_SERIAL: serial, CONF_TOKEN: token})
                self.hass.config_entries.async_update_entry(
                    entry, data={**entry.data, **new}
                )
                persistent_notification.async_create(
                    self.hass,
                    "Local push is on. On the Emfit device's REST API page "
                    "(http://[Emfit device IP]/sleep_config.html) set Server URL to "
                    f"`{webhook_url(self.hass, new[CONF_WEBHOOK_ID])}`, leave Use "
                    "HTTPS off, save, and press Refresh status.",
                    title="Emfit QS local push",
                    notification_id=f"{DOMAIN}_{entry.entry_id}_local",
                )
            elif cloud and local and not want_local:
                data = {
                    k: v
                    for k, v in entry.data.items()
                    if k
                    not in (CONF_WEBHOOK_ID, CONF_SERIAL, CONF_TOKEN, CONF_PUSH_SEEN)
                }
                self.hass.config_entries.async_update_entry(entry, data=data)
            return self.async_create_entry(data=opts)

        return self._form(entry)

    def _form(
        self, entry: ConfigEntry, errors: dict[str, str] | None = None
    ) -> ConfigFlowResult:
        cloud = CONF_USERNAME in entry.data
        local = CONF_WEBHOOK_ID in entry.data

        def cur(key: str, default: Any) -> Any:
            return entry.options.get(key, entry.data.get(key, default))

        schema: dict[Any, Any] = {}
        if cloud:
            # An interval saved before the 30 s floor is shown at the floor.
            poll = max(int(cur(CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL)), MIN_POLL_INTERVAL)
            schema[vol.Required(CONF_POLL_INTERVAL, default=poll)] = _POLL
        schema[vol.Required(CONF_BUFFER_HOURS, default=cur(CONF_BUFFER_HOURS, DEFAULT_BUFFER_HOURS))] = _BUFFER
        if cloud:
            schema[vol.Required(CONF_LOCAL_PUSH, default=local)] = bool
            if not local:
                schema[vol.Optional(CONF_SERIAL)] = str
                schema[vol.Optional(CONF_TOKEN)] = _PASSWORD
        if local:
            schema[vol.Required(CONF_STALE_S, default=cur(CONF_STALE_S, DEFAULT_STALE_S))] = _STALE
        if cloud:
            schema[vol.Required(
                CONF_AUTO_REPORT, default=cur(CONF_AUTO_REPORT, DEFAULT_AUTO_REPORT)
            )] = bool
            schema[vol.Required(
                CONF_REPORT_RETENTION_DAYS,
                default=cur(CONF_REPORT_RETENTION_DAYS, DEFAULT_REPORT_RETENTION_DAYS),
            )] = _RETENTION

        url = webhook_url(self.hass, entry.data[CONF_WEBHOOK_ID]) if local else "(local push is off)"
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(schema),
            errors=errors or {},
            description_placeholders={"webhook_url": url},
        )
