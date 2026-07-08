"""Singleton connection layer over python-roborock's DeviceManager.

The DeviceManager already prefers the local TCP channel and falls back to
MQTT internally, so this layer stays thin: lazy init from the cached login,
device selection, a per-trait snapshot TTL (one device round-trip per turn
even if the LLM calls several tools), and a protocol guard for non-V1
devices.
"""

import asyncio
import time

from roborock.devices.device import RoborockDevice
from roborock.devices.device_manager import DeviceManager, UserParams, create_device_manager

from .auth import get_username, load_cached_user_data

SNAPSHOT_TTL_SECONDS = 30.0


class DeviceNotFoundError(Exception):
    """No device matches the requested name (message lists valid names)."""


class UnsupportedProtocolError(Exception):
    """Device does not speak the V1 protocol supported by this server."""


class Connection:
    _instance: "Connection | None" = None

    def __init__(self) -> None:
        self._manager: DeviceManager | None = None
        self._lock = asyncio.Lock()
        self._refreshed_at: dict[tuple[str, str], float] = {}

    @classmethod
    def get(cls) -> "Connection":
        if cls._instance is None:
            cls._instance = Connection()
        return cls._instance

    @classmethod
    def reset(cls) -> None:
        cls._instance = None

    async def _ensure_manager(self) -> DeviceManager:
        async with self._lock:
            if self._manager is None:
                user_data = load_cached_user_data()
                params = UserParams(username=get_username(), user_data=user_data)
                manager = await create_device_manager(params)
                await manager.discover_devices()
                self._manager = manager
            return self._manager

    async def get_device(self, device_name: str | None = None) -> RoborockDevice:
        manager = await self._ensure_manager()
        devices = await manager.get_devices()
        if not devices:
            raise DeviceNotFoundError("No Roborock devices found on this account.")

        if device_name is not None:
            wanted = device_name.strip().casefold()
            matches = [d for d in devices if d.name.casefold() == wanted]
            if not matches:
                names = ", ".join(repr(d.name) for d in devices)
                raise DeviceNotFoundError(f"No device named {device_name!r}. Available: {names}.")
            device = matches[0]
        elif len(devices) == 1:
            device = devices[0]
        else:
            names = ", ".join(repr(d.name) for d in devices)
            raise DeviceNotFoundError(f"Multiple devices found ({names}). Pass device_name to choose one.")

        if device.v1_properties is None:
            raise UnsupportedProtocolError(
                f"Device {device.name!r} ({device.product.model}) does not use the V1 "
                "protocol; only V1 vacuums are supported (yet)."
            )
        return device

    async def refresh(self, device: RoborockDevice, trait, key: str) -> None:
        now = time.monotonic()
        stamp_key = (device.duid, key)
        if now - self._refreshed_at.get(stamp_key, float("-inf")) > SNAPSHOT_TTL_SECONDS:
            await trait.refresh()
            self._refreshed_at[stamp_key] = now

    async def close(self) -> None:
        """Shut down the DeviceManager (MQTT/local sessions). Mainly for scripts."""
        async with self._lock:
            if self._manager is not None:
                await self._manager.close()
                self._manager = None

    def invalidate(self, device: RoborockDevice) -> None:
        self._refreshed_at = {k: v for k, v in self._refreshed_at.items() if k[0] != device.duid}
