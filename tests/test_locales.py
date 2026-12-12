import json
import re
import unittest
from pathlib import Path

from config import Config

CATALOGS = Path(__file__).resolve().parents[1] / 'static' / 'i18n'


def messages(catalog, prefix=''):
    for key, value in catalog.items():
        path = f'{prefix}{key}'
        if isinstance(value, dict):
            yield from messages(value, path + '.')
        else:
            yield path, value


class TranslationCatalogTest(unittest.TestCase):
    def test_all_supported_locales_have_complete_messages_and_placeholders(self):
        locales = set(Config.SUPPORTED_AUDIO_LANGUAGES)
        self.assertEqual({file.stem for file in CATALOGS.glob('*.json')}, locales)
        reference = dict(messages(json.loads((CATALOGS / 'en.json').read_text(encoding='utf-8'))))
        for locale in sorted(locales):
            with self.subTest(locale=locale):
                catalog = json.loads((CATALOGS / f'{locale}.json').read_text(encoding='utf-8'))
                self.assertEqual(set(catalog['languages']), locales)
                translated = dict(messages(catalog))
                self.assertEqual(translated.keys(), reference.keys())
                for key, message in translated.items():
                    self.assertTrue(message.strip(), key)
                    self.assertCountEqual(
                        re.findall(r'\{\w+\}', message), re.findall(r'\{\w+\}', reference[key]), key
                    )
