"""Runtime bridge between Home Assistant and Smart NORA.

Corresponds to FirebaseSync / FirebaseDevice / FirebaseSceneDevice in the
Node-RED plugin:

* SYNC of all exposed entities (POST /client/sync)
* Report State on HA state changes (POST /client/update-state)
* Heartbeat every 60 s (user/<uid>/version/<group>/heartbeat)
* Stream device_states/<uid>/<group> -> Google commands (update.by != client)
* Stream device_nora/<uid>/<group> -> pendingScene (scene activation), errors
"""

from __future__ import annotations

import asyncio
from collections import deque
import hashlib
import json
import logging
import random
import time
from typing import Any

import aiohttp
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.service import async_get_all_descriptions

from .api import NoraClient, NoraError, apply_stream_event
from .const import (
    HEARTBEAT_INTERVAL_SEC,
    STATE_DEBOUNCE_SEC,
    STATE_RATE_LIMIT_COUNT,
    STATE_RATE_LIMIT_WINDOW_SEC,
    STREAM_HEALTHY_SEC,
    STREAM_RECONNECT_MAX_SEC,
    STREAM_RECONNECT_MIN_SEC,
    SYNC_DEBOUNCE_SEC,
)
from .devices import ADAPTERS, Adapter, Command

_LOGGER = logging.getLogger(__name__)


def _hash(value: Any) -> str:
    return hashlib.sha1(json.dumps(value, sort_keys=True).encode()).hexdigest()


class SlidingWindowLimiter:
    """At most `limit` events per `window` seconds (rateLimitSlidingWindow)."""

    def __init__(self, limit: int, window: float, clock=time.monotonic) -> None:
        self._limit = limit
        self._window = window
        self._clock = clock
        self._ticks: deque[float] = deque()

    def _prune(self, now: float) -> None:
        while self._ticks and self._ticks[0] <= now - self._window:
            self._ticks.popleft()

    def wait_time(self) -> float:
        """Seconds until the next event may be sent (0 = now)."""
        now = self._clock()
        self._prune(now)
        if len(self._ticks) < self._limit:
            return 0.0
        # same 0.5 s safety margin as getNextFree() in the plugin
        return self._ticks[0] + self._window - now + 0.5

    def record(self) -> None:
        now = self._clock()
        self._prune(now)
        self._ticks.append(now)


class NoraBridge:
    """Keeps one Smart NORA group in sync with a set of HA entities."""

    def __init__(self, hass: HomeAssistant, client: NoraClient, entity_ids: list[str]) -> None:
        self.hass = hass
        self.client = client
        self.entity_ids = entity_ids
        self.adapters: dict[str, Adapter] = {}  # by NORA device id
        self._by_entity: dict[str, Adapter] = {}
        self._tasks: list[asyncio.Task] = []
        self._unsub = None
        self._last_sync_hash = ""
        self._sync_handle: asyncio.TimerHandle | None = None
        self._reported: dict[str, str] = {}
        self._report_handles: dict[str, asyncio.TimerHandle] = {}
        self._limiters: dict[str, SlidingWindowLimiter] = {}
        self._throttled: set[str] = set()
        self._last_cmd_ts: dict[str, Any] = {}
        self._states_tree: dict[str, Any] = {}
        self._nora_tree: dict[str, Any] = {}
        self._errors: dict[str, str] = {}
        self.connected = False
        self._sync_lock = asyncio.Lock()

    # ---------------------------------------------------------- lifecycle --
    async def async_start(self) -> None:
        self._build_adapters()
        await self._async_detect_reversible_scripts()
        try:
            await self.client.async_update_offset()
        except NoraError as err:
            _LOGGER.warning("could not get server time offset: %s", err)
        # the sync payload already contains every device's state, so no
        # update-state calls are needed here
        await self._async_sync(force=True)

        self._unsub = async_track_state_change_event(
            self.hass, list(self._by_entity), self._handle_ha_state_change
        )
        uid, group = self.client.auth.uid, self.client.group
        self._tasks = [
            self.hass.async_create_background_task(self._heartbeat_loop(), "smartnora heartbeat"),
            self.hass.async_create_background_task(
                self._stream_loop(f"device_states/{uid}/{group}", self._on_states_event),
                "smartnora states stream",
            ),
            self.hass.async_create_background_task(
                self._stream_loop(f"device_nora/{uid}/{group}", self._on_nora_event),
                "smartnora nora stream",
            ),
        ]

    async def async_stop(self) -> None:
        if self._unsub:
            self._unsub()
        for handle in [self._sync_handle, *self._report_handles.values()]:
            if handle:
                handle.cancel()
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    # ----------------------------------------------------------- adapters --
    def _build_adapters(self) -> None:
        ent_reg = er.async_get(self.hass)
        dev_reg = dr.async_get(self.hass)
        area_reg = ar.async_get(self.hass)
        for entity_id in self.entity_ids:
            cls = ADAPTERS.get(entity_id.split(".")[0])
            if cls is None:
                continue
            area_id = None
            name = entity_id
            if entry := ent_reg.async_get(entity_id):
                name = self._registry_name(entry, dev_reg) or entity_id
                area_id = entry.area_id
                if not area_id and entry.device_id and (dev := dev_reg.async_get(entry.device_id)):
                    area_id = dev.area_id
            area = area_reg.async_get_area(area_id) if area_id else None
            adapter = cls(self.hass, entity_id, name, area.name if area else None)
            if entry and entry.capabilities:
                adapter.capabilities = dict(entry.capabilities)
            self.adapters[adapter.device_id] = adapter
            self._by_entity[entity_id] = adapter

    async def _async_detect_reversible_scripts(self) -> None:
        """Scripts with a `deactivate` field become reversible Google scenes."""
        descriptions = (await async_get_all_descriptions(self.hass)).get("script", {})
        for adapter in self.adapters.values():
            if adapter.is_scene and adapter.entity_id.startswith("script."):
                object_id = adapter.entity_id.split(".", 1)[1]
                fields = (descriptions.get(object_id) or {}).get("fields") or {}
                adapter.reversible = "deactivate" in fields

    @staticmethod
    def _registry_name(entry: er.RegistryEntry, dev_reg: dr.DeviceRegistry) -> str | None:
        """Friendly name as HA would build it, from the registries only."""
        if entry.name:
            return entry.name
        if not entry.has_entity_name:
            return entry.original_name
        device = dev_reg.async_get(entry.device_id) if entry.device_id else None
        device_name = (device.name_by_user or device.name) if device else None
        parts = [p for p in (device_name, entry.original_name) if p]
        return " ".join(parts) or None

    # --------------------------------------------------------------- sync --
    def _definitions(self) -> list[dict[str, Any]]:
        return sorted((a.definition() for a in self.adapters.values()), key=lambda d: d["id"])

    async def _async_sync(self, force: bool = False) -> None:
        async with self._sync_lock:
            devices = self._definitions()
            sync_hash = _hash([{k: v for k, v in d.items() if k != "state"} for d in devices])
            if not force and sync_hash == self._last_sync_hash:
                return
            await self.client.async_sync(devices)
            self._last_sync_hash = sync_hash
            # the sync carried the current states: remember them as reported
            self._reported = {d["id"]: _hash(d["state"]) for d in devices if "state" in d}
            _LOGGER.info(
                "synced %d device(s) to Smart NORA group %s", len(devices), self.client.group
            )

    @callback
    def _schedule_sync(self) -> None:
        if self._sync_handle:
            self._sync_handle.cancel()
        self._sync_handle = self.hass.loop.call_later(
            SYNC_DEBOUNCE_SEC,
            lambda: self.hass.async_create_task(self._safe(self._async_sync())),
        )

    # ------------------------------------------------------- report state --
    async def _async_report(self, adapter: Adapter) -> None:
        # capabilities may have changed (e.g. entity became available): sync first,
        # otherwise Smart NORA rejects the state ("must NOT have additional properties")
        await self._async_sync()
        state = adapter.state()
        state_hash = _hash(state)
        if self._reported.get(adapter.device_id) == state_hash:
            return
        self._limiter(adapter.device_id).record()
        await self.client.async_update_state(adapter.device_id, state)
        self._reported[adapter.device_id] = state_hash

    def _limiter(self, device_id: str) -> SlidingWindowLimiter:
        if (limiter := self._limiters.get(device_id)) is None:
            limiter = self._limiters[device_id] = SlidingWindowLimiter(
                STATE_RATE_LIMIT_COUNT, STATE_RATE_LIMIT_WINDOW_SEC
            )
        return limiter

    @callback
    def _handle_ha_state_change(self, event: Event[EventStateChangedData]) -> None:
        adapter = self._by_entity.get(event.data["entity_id"])
        if adapter is None:
            return
        if adapter.device_id in self._throttled:
            # a rate-limited report is already pending; it reads the newest HA
            # state when it fires, so this change is merged into it
            return
        self._schedule_report(adapter, STATE_DEBOUNCE_SEC)

    @callback
    def _schedule_report(self, adapter: Adapter, delay: float) -> None:
        if handle := self._report_handles.get(adapter.device_id):
            handle.cancel()
        self._report_handles[adapter.device_id] = self.hass.loop.call_later(
            delay,
            lambda: self.hass.async_create_task(self._safe(self._async_report_limited(adapter))),
        )

    async def _async_report_limited(self, adapter: Adapter) -> None:
        device_id = adapter.device_id
        self._report_handles.pop(device_id, None)
        self._throttled.discard(device_id)
        if (wait := self._limiter(device_id).wait_time()) > 0:
            _LOGGER.debug("rate limit for %s, next report in %.1fs", adapter.entity_id, wait)
            self._throttled.add(device_id)
            self._schedule_report(adapter, wait)
            return
        await self._async_report(adapter)

    # ------------------------------------------------------------ streams --
    async def _stream_loop(self, path: str, handler) -> None:
        backoff = STREAM_RECONNECT_MIN_SEC
        while True:
            started = time.monotonic()
            try:
                await self.client.async_stream(path, handler)
            except asyncio.CancelledError:
                raise
            except Exception as err:  # noqa: BLE001 - keep the loop alive
                self.connected = False
                delay = random.uniform(30, 90)
                _LOGGER.warning("stream %s failed (%s), retry in %.0fs", path, err, delay)
                await asyncio.sleep(delay)
                continue
            # ended without an error (token renewal, 401, server closed it):
            # reconnect after a short delay that grows if it keeps ending quickly
            if time.monotonic() - started >= STREAM_HEALTHY_SEC:
                backoff = STREAM_RECONNECT_MIN_SEC
            delay = backoff * random.uniform(1.0, 1.5)
            backoff = min(backoff * 2, STREAM_RECONNECT_MAX_SEC)
            _LOGGER.debug("stream %s ended, reconnecting in %.1fs", path, delay)
            await asyncio.sleep(delay)

    async def _on_states_event(self, event: str, path: str, data: Any) -> None:
        self.connected = True
        first = not self._states_tree and path == "/"
        self._states_tree = apply_stream_event(self._states_tree, event, path, data)
        for device_id, entry in self._states_tree.items():
            adapter = self.adapters.get(device_id)
            if adapter is None or not isinstance(entry, dict):
                continue
            update = entry.get("update") or {}
            if update.get("by") == "client":
                continue
            ts = update.get("timestamp")
            if self._last_cmd_ts.get(device_id) == ts:
                continue
            self._last_cmd_ts[device_id] = ts
            if first:
                continue  # initial snapshot, not a new command
            new_state = entry.get("state") or {}
            for cmd in adapter.commands_for(adapter.state(), new_state):
                await self._call(cmd)

    async def _on_nora_event(self, event: str, path: str, data: Any) -> None:
        self._nora_tree = apply_stream_event(self._nora_tree, event, path, data)
        for device_id, entry in list(self._nora_tree.items()):
            adapter = self.adapters.get(device_id)
            if adapter is None or not isinstance(entry, dict):
                continue
            err = (entry.get("error") or {}).get("msg")
            if err and self._errors.get(device_id) != err:
                _LOGGER.warning("Smart NORA reports error for %s: %s", adapter.entity_id, err)
            self._errors[device_id] = err
            pending = entry.pop("pendingScene", None)
            if adapter.is_scene and pending:
                await self.client.async_db_delete(
                    f"device_nora/{self.client.auth.uid}/{self.client.group}/{device_id}/pendingScene"
                )
                if cmd := adapter.activate(bool(pending.get("deactivate"))):
                    await self._call(cmd)

    async def _call(self, cmd: Command) -> None:
        _LOGGER.debug("Google -> HA: %s.%s %s", cmd.domain, cmd.service, cmd.data)
        await self.hass.services.async_call(cmd.domain, cmd.service, cmd.data, blocking=False)

    # ---------------------------------------------------------- heartbeat --
    async def _heartbeat_loop(self) -> None:
        while True:
            await self._safe(self.client.async_heartbeat())
            await asyncio.sleep(HEARTBEAT_INTERVAL_SEC)

    async def _safe(self, coro) -> None:
        try:
            await coro
        except (NoraError, aiohttp.ClientError, asyncio.TimeoutError) as err:
            _LOGGER.warning("Smart NORA request failed: %s", err)
