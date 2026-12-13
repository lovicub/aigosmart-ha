"""Polling and serialized writes; no write retry, even after a timeout."""
import asyncio
from datetime import timedelta
import logging
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from .api import is_auth_error
from .const import DEFAULT_INTERVAL
from .session import SessionManager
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
        self.discovery_status = "not_started"
        self.discovery_scan = []
        self._io_lock = asyncio.Lock()
        self.session = SessionManager(hass, entry, client)
        self.session.on_change = self.async_update_listeners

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

    async def async_discover_devices(self):
        """Perform a bounded, explicitly requested read-only scan."""
        async with self._io_lock:
            self.discovery_status = 'running'
            self.discovery_scan = []
            try:
                devices = await self.session.read(self.client.discovery_devices, stage='device_list')
                failures = 0
                for device in devices[:20]:
                    try:
                        raw = await self.session.read(self.client.discovery_tsl, device, stage='model_tsl_fetch')
                        self.discovery_scan.append(summarize_tsl(raw))
                    except ConfigEntryAuthFailed:
                        raise
                    except Exception:
                        failures += 1
                self.discovery_status = ('partial' if self.discovery_scan else 'failed') if failures else 'complete'
            except ConfigEntryAuthFailed:
                self.discovery_status = 'partial' if self.discovery_scan else 'failed'
                self.entry.async_start_reauth(self.hass)
            except Exception:
                self.discovery_status = 'partial' if self.discovery_scan else 'failed'
            finally:
                if self.discovery_status == 'running':
                    self.discovery_status = 'partial' if self.discovery_scan else 'failed'
                self.async_update_listeners()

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


def summarize_tsl(raw):
    """Count only fixed, reviewed categories; discard all provider strings."""
    import json
    if isinstance(raw, str):
        if len(raw) > 1_000_000:
            raise ValueError('TSL too large')
        raw = json.loads(raw)
    if not isinstance(raw, dict) or not isinstance(raw.get('properties'), list):
        raise ValueError('Invalid TSL')
    properties = raw['properties'][:1000]
    types = {key: 0 for key in ('int', 'float', 'double', 'bool', 'enum', 'text', 'date', 'array', 'struct', 'other')}
    access = {key: 0 for key in ('read_only', 'read_write', 'write_only', 'other')}
    for prop in properties:
        if not isinstance(prop, dict):
            types['other'] += 1
            access['other'] += 1
            continue
        dtype = prop.get('dataType')
        kind = dtype.get('type') if isinstance(dtype, dict) else None
        types[kind if isinstance(kind, str) and kind in types else 'other'] += 1
        mode = prop.get('accessMode')
        access[{'r': 'read_only', 'rw': 'read_write', 'w': 'write_only'}.get(mode if isinstance(mode, str) else None, 'other')] += 1
    def count(key):
        value = raw.get(key)
        return min(len(value), 1000) if isinstance(value, list) else 0
    return {'property_count': len(properties), 'property_types': types,
            'property_access': access, 'enum_property_count': types['enum'],
            'events_count': count('events'), 'services_count': count('services'),
            'scan_mode': 'read_only'}
