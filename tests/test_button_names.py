"""Exercise Home Assistant's entity and registry naming without cloud access."""
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from custom_components.aigosmart.button import AigoDiscoveryButton, AigoRefreshTokenButton


class ButtonNamingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.hass = HomeAssistant('/tmp/aigosmart-button-names')
        self.hass.config_entries = Mock()
        dr.async_setup(self.hass)
        await dr.async_load(self.hass, load_empty=True)
        await er.async_load(self.hass, load_empty=True)
        self.devices = dr.async_get(self.hass)
        self.registry = er.async_get(self.hass)
        self.device = self.devices.async_get_or_create(
            config_entry_id='test', identifiers={('aigosmart', 'test')}, name='AigoSmart kettle')
        self.coordinator = Mock(device={'iotId': 'fake'}, data={})

    async def asyncTearDown(self):
        await self.hass.async_stop(force=True)

    def entity(self, cls, language):
        entity = cls(self.coordinator)
        translations = json.loads(Path(f'custom_components/aigosmart/translations/{language}.json').read_text())
        names = translations['entity']['button']
        platform_translations = {
            f'component.aigosmart.entity.button.{key}.name': value['name']
            for key, value in names.items()
        }
        entity.platform_data = SimpleNamespace(domain='button', platform_name='aigosmart',
            component_translations={}, platform_translations=platform_translations)
        return entity

    def test_localized_names_and_registry_upgrade(self):
        expected = {
            'de': ('Geräte entdecken', 'IoT-Token erneuern'),
            'pl': ('Wykryj urządzenia', 'Odśwież token IoT'),
            'en': ('Discover devices', 'Refresh IoT Token'),
        }
        for cls, key, index in [(AigoDiscoveryButton, 'discover_account_devices', 0),
                                (AigoRefreshTokenButton, 'refresh_iot_token', 1)]:
            for lang, labels in expected.items():
                with self.subTest(button=key, language=lang):
                    entity = self.entity(cls, lang)
                    old_unique_id = f"{hashlib.sha256(b'fake').hexdigest()}_{cls.__name__}_{key}"
                    self.assertEqual(entity.unique_id, old_unique_id)
                    self.assertTrue(entity.has_entity_name)
                    self.assertEqual(entity.name, labels[index])
                    # Simulate the old generic-name registration, then HA re-adding it.
                    old = self.registry.async_get_or_create('button', 'aigosmart', entity.unique_id,
                        device_id=self.device.id, has_entity_name=True, original_name=None,
                        translation_key=key, suggested_object_id=f'{key}_{lang}')
                    updated = self.registry.async_get_or_create('button', 'aigosmart', entity.unique_id,
                        device_id=self.device.id, has_entity_name=entity.has_entity_name,
                        original_name=entity.name, translation_key=entity.translation_key)
                    self.assertEqual(updated.entity_id, old.entity_id)
                    self.assertEqual(er.async_get_full_entity_name(self.hass, updated),
                                     f'AigoSmart kettle {labels[index]}')
                    self.registry.async_update_entity(updated.entity_id, name='My custom button')
                    updated = self.registry.async_get_or_create('button', 'aigosmart', entity.unique_id,
                        device_id=self.device.id, has_entity_name=True, original_name=entity.name,
                        translation_key=key)
                    self.assertEqual(updated.name, 'My custom button')
                    self.assertEqual(er.async_get_full_entity_name(self.hass, updated), 'My custom button')
                    self.registry.async_update_entity(updated.entity_id, name=None)
        self.assertFalse(AigoDiscoveryButton(self.coordinator).entity_registry_enabled_default)

    def test_english_source_matches_translation(self):
        source = json.loads(Path('custom_components/aigosmart/strings.json').read_text())
        english = json.loads(Path('custom_components/aigosmart/translations/en.json').read_text())
        self.assertEqual(source, english)
