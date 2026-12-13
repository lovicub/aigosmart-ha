"""Export only reviewed non-sensitive diagnostic values, including offline entries."""
import time
from .diagnostic_state import diagnostic_values, iso_timestamp


# Only known kettle fields are exposed; unrecognised TSL identifiers and values
# can contain identifiers or arbitrary user data, even when numeric.
_SAFE_PROPERTIES = frozenset({"Mode", "HeatingSwitch", "status", "temperature",
                              "Target_temperature", "heatpreservation", "Time"})
_SAFE_EVENTS = frozenset({"post", "hardwareReset"})
_SAFE_SERVICES = frozenset({"get", "set"})


def _model_summary(runtime):
    import math
    model = getattr(runtime, 'model', None)
    model = model if isinstance(model, dict) else {}
    data = getattr(runtime, 'data', None)

    def listed(name, allowed):
        rows = model.get(name)
        if not isinstance(rows, list):
            return []
        return [r for r in rows[:100] if isinstance(r, dict) and isinstance(r.get('identifier'), str) and r['identifier'] in allowed]

    properties = []
    for row in listed('properties', _SAFE_PROPERTIES):
        constraints = row.get('constraints')
        safe_constraints = {}
        if isinstance(constraints, dict):
            for key in ('min', 'max', 'step'):
                value = constraints.get(key)
                if type(value) in (int, float) and abs(value) <= 100000 and math.isfinite(value):
                    safe_constraints[key] = value
        properties.append({'identifier': row['identifier'],
                           'access': row.get('access') if row.get('access') in ('read-only', 'read-write', 'write-only') else None,
                           'data_type': row.get('data_type') if row.get('data_type') in ('int', 'float', 'double', 'bool', 'enum') else None,
                           'constraints': safe_constraints})
    def identifiers(name, allowed):
        return [{'identifier': r['identifier'],
                 'type': r.get('type') if r.get('type') in ('info', 'alert', 'error') else None,
                 'output': [x for x in r.get('output', [])[:20] if isinstance(x, str) and x in _SAFE_PROPERTIES]
                 if isinstance(r.get('output'), list) else []} for r in listed(name, allowed)]
    reported = []
    if isinstance(data, dict):
        for key in sorted(_SAFE_PROPERTIES):
            item = data.get(key)
            if not isinstance(item, dict):
                continue
            value = item.get('value')
            safe = type(value) in (int, float, bool) and abs(value) <= 100000 and math.isfinite(value)
            reported.append({'property': key, 'value': value if safe else '[REDACTED]'})
    return {'declared_properties': properties, 'events': identifiers('events', _SAFE_EVENTS),
            'services': identifiers('services', _SAFE_SERVICES), 'reported_properties': reported}


async def async_get_config_entry_diagnostics(hass, entry):
    runtime = getattr(entry, 'runtime_data', None)
    manager = runtime.session if runtime is not None else None
    values = diagnostic_values(manager, entry.data)
    failed = manager.diagnostics.last_failed_api_operation if manager is not None else None
    return {
        'model': _model_summary(runtime),
        # Keep the original download fields and numeric timestamp compatibility.
        'authorization_status': values['authorization_status'],
        'session_time_remaining': values['session_time_remaining'],
        'last_successful_refresh': values['last_successful_refresh'],
        'reads': {
            'last_successful_cloud_read': iso_timestamp(values['last_successful_cloud_read']),
            'last_successful_device_read': iso_timestamp(values['last_successful_device_read']),
        },
        'last_failed_api_operation': ({
            'timestamp': iso_timestamp(failed['timestamp']),
            'stage': failed['stage'], 'reason': failed['reason'],
        } if failed else None),
        'refresh': {
            'last_attempt': iso_timestamp(values['last_refresh_attempt']),
            'last_result': values['last_refresh_result'],
            'failed_attempt_count': values['failed_refresh_count'],
            'counter_scope': 'since_session_start',
            'response': getattr(manager.client, 'refresh_diagnostics', None) if manager else None,
            'cooldown_active': bool(manager and manager._retry_at > time.time()),
            'retry_at': iso_timestamp(manager._retry_at) if manager else None,
            'failed_cycles': manager._failure_cycles if manager else 0,
            'read_retry_at': iso_timestamp(manager._read_retry_at) if manager else None,
            'full_login_fallback': 'unavailable_no_stored_password',
        },
        'connection_status': values['connection_status'],
        'token_expiration': {
            'iot_token': iso_timestamp(values['iot_token_expires_at']),
            'refresh_token': iso_timestamp(values['refresh_token_expires_at']),
        },
    }
