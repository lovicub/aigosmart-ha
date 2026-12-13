"""Polling and serialized writes; no write retry, even after a timeout."""
import asyncio
from datetime import timedelta
import logging
from homeassistant.core import callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from .api import is_auth_error
from .const import DEFAULT_INTERVAL
from .session import SessionManager
from .ready import ReadyTracker
from .recovery import RecoveryError, failure

class AigoCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry, client):
        super().__init__(hass, logging.getLogger(__name__), name='AigoSmart', config_entry=entry,
            update_interval=timedelta(seconds=entry.options.get('scan_interval', DEFAULT_INTERVAL)))
        self.entry = entry
        self.client = client
        self.device = {'iotId': entry.data['device_id']}
        self.model = None
        self.write_result = None
        self._io_lock = asyncio.Lock()
        self.session = SessionManager(hass, entry, client)
        self.session.on_change = self.async_update_listeners
        self.ready = ReadyTracker()
        self._ready_listeners = []
        self._ready_data = None

    @callback
    def async_update_listeners(self):
        # Derive the kettle events before entities read their state.
        events = []
        if not self.last_update_success:
            self.ready = ReadyTracker()
            self._ready_data = None
        elif self.data is not self._ready_data:
            self._ready_data = self.data
            events = self.ready.process(self.data)
        super().async_update_listeners()
        if events:
            for listener in list(self._ready_listeners):
                listener(events)

    @callback
    def async_subscribe_ready(self, listener):
        """Call `listener(events)` for derived events; returns the unsubscribe callable."""
        self._ready_listeners.append(listener)
        return lambda: self._ready_listeners.remove(listener)

    async def _async_update_data(self):
        async with self._io_lock:
            stage = 'device_list'
            try:
                devices = await self.session.read(self.client.devices, stage=stage)
                if not any(d.get('iotId') == self.device['iotId'] and type(d.get('status')) is int
                           and d['status'] == 1 for d in devices):
                    self.session.diagnostics.connection_status = 'device_offline'
                    raise UpdateFailed('Device offline')
                stage = 'property_read'
                return await self.session.read(self.client.properties, self.device, stage=stage)
            except UpdateFailed:
                raise
            except Exception as exc:
                reason = failure(stage, exc)
                stage = exc.stage if isinstance(exc, RecoveryError) else stage
                if isinstance(exc, ConfigEntryAuthFailed) or is_auth_error(exc):
                    raise ConfigEntryAuthFailed('Authentication required') from None
                raise UpdateFailed(f'{stage}: {reason}') from None

    async def async_write(self, identifier, value):
        async with self._io_lock:
            if not self.last_update_success:
                raise HomeAssistantError('Device unavailable')
            try:
                await self.session.ensure()
            except ConfigEntryAuthFailed:
                self.entry.async_start_reauth(self.hass)
                raise HomeAssistantError('Reauthentication required') from None
            except Exception:
                raise HomeAssistantError('Session temporarily unavailable') from None
            try:
                await self.hass.async_add_executor_job(self.client.write, self.device, self.model, identifier, value)
                self.write_result = 'accepted_unconfirmed'
            except ValueError:
                raise HomeAssistantError('Value rejected by TSL or safety policy') from None
            except Exception as exc:
                self.session.diagnostics.operation_failed('property_write', exc)
                self.write_result = 'outcome_unknown'
                # Refresh via confirmation reads; never replay this write.
            # Re-read only; never reissue the command. Bound waits keep unload simple.
            read_succeeded = False
            for delay in (0, 2, 5):
                if delay:
                    await asyncio.sleep(delay)
                try:
                    data = await self.session.read(self.client.properties, self.device)
                    read_succeeded = True
                    self.async_set_updated_data(data)
                    if data.get(identifier, {}).get('value') == value:
                        self.write_result = 'confirmed'
                        self.async_update_listeners()
                        return self.write_result
                except ConfigEntryAuthFailed:
                    self.entry.async_start_reauth(self.hass)
                    break
                except Exception:
                    continue
            if not read_succeeded:
                self.async_set_update_error(UpdateFailed("Device unavailable after write"))
            self.async_update_listeners()
            return self.write_result
