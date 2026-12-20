"""Offline account discovery checks; no physical device or cloud access."""
import asyncio
import json
import unittest
from unittest.mock import AsyncMock, Mock

from homeassistant.helpers.entity import EntityCategory
from custom_components.aigosmart.api import AigoClient
from custom_components.aigosmart import protocol
from custom_components.aigosmart.button import AigoDiscoveryButton, async_setup_entry
from custom_components.aigosmart.coordinator import AigoCoordinator, summarize_tsl
from custom_components.aigosmart.diagnostics import async_get_config_entry_diagnostics
import test_session_refresh as fixtures

setUpModule = fixtures.setUpModule


class DiscoveryTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.SessionTests.asyncSetUp
    asyncTearDown = fixtures.SessionTests.asyncTearDown

    def coordinator(self):
        c = AigoCoordinator(self.hass, self.entry, self.client)
        c.session = self.manager
        c.async_update_listeners = Mock()
        self.entry.runtime_data = c
        return c

    async def test_opt_in_and_two_different_devices(self):
        c = self.coordinator()
        self.client.discovery_devices = Mock(return_value=[{'iotId': 'kettle'}, {'iotId': 'other'}])
        self.client.discovery_tsl = Mock(side_effect=[
            {'properties': [{'dataType': {'type': 'enum'}, 'accessMode': 'rw'}]},
            {'properties': [{'dataType': {'type': 'bool'}, 'accessMode': 'r'}], 'events': [{}]},
        ])
        self.client.write = Mock()
        self.client.properties = Mock()
        add = Mock()
        await async_setup_entry(self.hass, self.entry, add)
        button = add.call_args.args[0][1]
        self.assertIsInstance(button, AigoDiscoveryButton)
        self.assertFalse(button.entity_registry_enabled_default)
        self.assertEqual(button.entity_category, EntityCategory.DIAGNOSTIC)
        self.client.discovery_devices.assert_not_called()
        self.assertEqual(c.discovery_status, 'not_started')
        await button.async_press()
        self.assertEqual(c.discovery_status, 'complete')
        self.assertEqual(len(c.discovery_scan), 2)
        self.assertEqual(c.discovery_scan[0]['enum_property_count'], 1)
        self.assertEqual(c.discovery_scan[1]['events_count'], 1)
        self.client.write.assert_not_called()
        self.client.properties.assert_not_called()
        before = self.client.discovery_tsl.call_count
        report = await async_get_config_entry_diagnostics(self.hass, self.entry)
        self.assertEqual(report['discovery']['status'], 'complete')
        self.assertEqual(self.client.discovery_tsl.call_count, before)

    async def test_bound_partial_and_failure(self):
        c = self.coordinator()
        self.client.discovery_devices = Mock(return_value=[{'iotId': str(n)} for n in range(50)])
        self.client.discovery_tsl = Mock(side_effect=[ValueError('PRIVATE')] + [{'properties': []}] * 19)
        await c.async_discover_devices()
        self.assertEqual(self.client.discovery_tsl.call_count, 20)
        self.assertEqual(c.discovery_status, 'partial')
        self.assertEqual(len(c.discovery_scan), 19)
        self.client.discovery_devices.side_effect = ValueError('PRIVATE')
        await c.async_discover_devices()
        self.assertEqual(c.discovery_status, 'failed')
        self.assertEqual(c.discovery_scan, [])

    def test_api_request_bound(self):
        self.client.signed = Mock(return_value={'data': {'data': [{'iotId': str(n)} for n in range(50)]}})
        self.assertEqual(len(self.client.discovery_devices()), 20)
        self.client.signed.assert_called_once_with(protocol.IOT, protocol.DEVICES, {'pageNo': 1, 'pageSize': 20}, '1.0.8')
        self.client.signed.reset_mock(return_value=True)
        self.client.signed.return_value = {'data': {'properties': []}}
        self.client.discovery_tsl({'iotId': 'private'})
        self.client.signed.assert_called_once_with(protocol.IOT, protocol.TSL, {'iotId': 'private'}, '1.0.4')

    def test_adversarial_content_never_exported(self):
        private = 'PRIVATE_email@example.com_token_MAC_IP_schedule_serial'
        raw = {'name': private, 'properties': [{'identifier': private, 'name': private,
            'dataType': {'type': private, 'specs': {private: private}}, 'accessMode': private}] * 2000,
            'events': [private] * 2000, 'services': [private], 'iotId': private}
        result = summarize_tsl(raw)
        self.assertNotIn(private, json.dumps(result))
        self.assertEqual(result['property_count'], 1000)
        self.assertEqual(result['events_count'], 1000)
        self.assertEqual(result['property_types']['other'], 1000)
