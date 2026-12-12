import os
import runpy
import tempfile
import unittest
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

import app as server
import runtime_check


class RuntimeTest(unittest.TestCase):
    def test_wsgi_import_defers_storage_creation_until_first_upload(self):
        with tempfile.TemporaryDirectory() as folder:
            uploads = Path(folder) / 'uploads'
            results = Path(folder) / 'results'
            with (
                patch.object(server.Config, 'UPLOAD_FOLDER', str(uploads)),
                patch.object(server.Config, 'RESULTS_FOLDER', str(results)),
                patch.object(server.Config, 'OPENAI_API_KEY', 'fixture-key'),
            ):
                application = runpy.run_module('app', run_name='wsgi_test')['app']
                self.assertFalse(uploads.exists())
                self.assertFalse(results.exists())
                response = application.test_client().post(
                    '/upload', data={'files[]': (BytesIO(b'fixture'), 'unsupported.txt')}, buffered=True
                )
                self.assertIn(b'unsupported_format', response.data)
                self.assertTrue(uploads.is_dir())
                self.assertTrue(results.is_dir())

    def test_model_cache_is_safe_to_share_between_requests(self):
        with (
            patch.dict(server.transcribers_cache, clear=True),
            patch('app.VoskTranscriber', side_effect=lambda **options: Mock()) as vosk,
            patch('app.WhisperTranscriber') as whisper,
            patch.object(server, 'WHISPER_AVAILABLE', True),
        ):
            with ThreadPoolExecutor(max_workers=4) as pool:
                models = list(pool.map(lambda _: server.get_transcriber('vosk', 'en'), range(4)))
            self.assertTrue(all(model is models[0] for model in models))
            vosk.assert_called_once_with(language='en')
            self.assertIsNot(server.get_transcriber('vosk', 'de'), models[0])
            self.assertIs(server.get_transcriber('whisper', 'en'), server.get_transcriber('whisper', 'de'))
            whisper.assert_called_once()
            with self.assertRaises(ValueError):
                server.get_transcriber('unknown')
            with patch.object(server, 'WHISPER_AVAILABLE', False), self.assertRaises(RuntimeError):
                server.get_transcriber('whisper')

    def test_refiner_can_be_initialized_after_a_failure(self):
        client = object()
        with (
            patch.object(server, 'refiner', None),
            patch('app.TextRefiner', side_effect=[ValueError(), client]) as load,
        ):
            with self.assertRaises(ValueError):
                server.get_refiner()
            self.assertIs(server.get_refiner(), client)
            self.assertIs(server.get_refiner(), client)
            self.assertEqual(load.call_count, 2)

    def test_loading_whisper_does_not_block_an_existing_vosk_job(self):
        started, resume = Event(), Event()
        vosk = object()

        def load_whisper(**options):
            started.set()
            resume.wait(timeout=5)
            return object()

        with (
            patch.dict(server.transcribers_cache, {('vosk', 'en'): vosk}, clear=True),
            patch.object(server, 'WHISPER_AVAILABLE', True),
            patch('app.WhisperTranscriber', side_effect=load_whisper),
            patch.object(server, 'refiner', None),
            patch('app.TextRefiner', return_value='fixture'),
            ThreadPoolExecutor(max_workers=3) as pool,
        ):
            cold = pool.submit(server.get_transcriber, 'whisper', 'en')
            try:
                self.assertTrue(started.wait(timeout=2))
                self.assertIs(pool.submit(server.get_transcriber, 'vosk', 'en').result(timeout=1), vosk)
                self.assertEqual(pool.submit(server.get_refiner).result(timeout=1), 'fixture')
            finally:
                resume.set()
            cold.result(timeout=2)

    def test_unsupported_interpreter_explains_minimum_version(self):
        version = namedtuple('Version', 'major minor')(3, 9)
        with (
            patch.object(runtime_check.sys, 'version_info', version),
            self.assertRaisesRegex(RuntimeError, '3.10.*3.9'),
        ):
            runtime_check.require_python_310()

    def test_entry_point_uses_configuration_without_binding_a_real_port(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, OPENAI_API_KEY=''),
            patch.object(server.Config, 'UPLOAD_FOLDER', str(Path(folder) / 'upload')),
            patch.object(server.Config, 'RESULTS_FOLDER', str(Path(folder) / 'results')),
            patch('flask.Flask.run') as run,
        ):
            for key in (None, 'fake'):
                with self.subTest(configured=bool(key)), patch.object(server.Config, 'OPENAI_API_KEY', key):
                    runpy.run_module('app', run_name='__main__')
                    run.assert_called_with(
                        debug=server.Config.DEBUG, host=server.Config.HOST, port=server.Config.PORT
                    )
            self.assertTrue((Path(folder) / 'results').is_dir())
