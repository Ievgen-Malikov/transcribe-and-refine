import io
import json
import os
import runpy
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import httpx2
from openai import APIConnectionError, APIStatusError, OpenAI

import openai_refiner
from app import app
from config import Config
from openai_refiner import TextRefiner


def responses_reply(text='Edited.', status='completed'):
    return {
        'object': 'response',
        'id': 'resp_fixture',
        'status': status,
        'output': [
            {
                'type': 'message',
                'role': 'assistant',
                'id': 'msg_fixture',
                'status': 'completed',
                'content': [{'type': 'output_text', 'annotations': [], 'text': text}],
            }
        ],
    }


def chat_reply(text='Edited.', finish='stop'):
    return {
        'id': 'chat_fixture',
        'object': 'chat.completion',
        'created': 0,
        'model': 'gpt-4o',
        'choices': [{'index': 0, 'finish_reason': finish, 'message': {'role': 'assistant', 'content': text}}],
    }


class RefinementTest(unittest.TestCase):
    def setUp(self):
        # Isolate the SDK from the user's .env and route every request to memory.
        env = patch.dict(os.environ, {'OPENAI_API_KEY': 'fixture-key'}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.requests = []
        self.reply = httpx2.Response(200, json=chat_reply())

        def transport(request):
            self.requests.append(request)
            if isinstance(self.reply, Exception):
                raise self.reply
            return self.reply

        def make_client(**options):
            http = httpx2.Client(transport=httpx2.MockTransport(transport))
            self.addCleanup(http.close)
            return OpenAI(base_url='https://fixture.invalid/v1', http_client=http, **options)

        sdk = patch('openai_refiner.OpenAI', side_effect=make_client)
        self.make_client = sdk.start()
        self.addCleanup(sdk.stop)

    def test_default_model_uses_chat_completions_and_preserves_language(self):
        self.reply = httpx2.Response(200, json=chat_reply('  Edited.  '))
        self.assertEqual(TextRefiner().refine_transcript('raw transcript'), 'Edited.')
        self.assertEqual(len(self.requests), 1)
        request = self.requests[0]
        self.assertEqual(request.url.path, '/v1/chat/completions')
        self.assertEqual(request.headers['Authorization'], 'Bearer fixture-key')
        body = json.loads(request.content)
        self.assertEqual(body['model'], 'gpt-4o')
        system, user = body['messages']
        self.assertEqual(system['role'], 'system')
        self.assertIn('language', system['content'])
        self.assertEqual(user, {'role': 'user', 'content': 'raw transcript'})

    def test_configured_terra_uses_responses_with_custom_prompt(self):
        os.environ['OPENAI_MODEL'] = 'gpt-6.1-terra'
        self.reply = httpx2.Response(200, json=responses_reply('  Edited.  '))
        self.assertEqual(TextRefiner().refine_text('raw transcript', 'Custom instruction.'), 'Edited.')
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.requests[0].url.path, '/v1/responses')
        self.assertEqual(
            json.loads(self.requests[0].content),
            {
                'model': 'gpt-6.1-terra',
                'input': 'raw transcript',
                'instructions': 'Custom instruction.',
                'store': False,
            },
        )

    def test_explicit_credentials_and_model_override_environment_for_helpers(self):
        os.environ['OPENAI_MODEL'] = 'gpt-6.1-terra'
        cleaned = openai_refiner.refine_transcribed_text('raw', api_key='explicit-key', model='custom-model')
        self.assertEqual(cleaned, 'Edited.')
        self.assertEqual(self.requests[0].url.path, '/v1/chat/completions')
        self.assertEqual(self.requests[0].headers['Authorization'], 'Bearer explicit-key')
        self.assertEqual(json.loads(self.requests[0].content)['model'], 'custom-model')

    def test_legacy_alias_edits_the_supplied_text(self):
        self.assertEqual(TextRefiner().refine_fairy_tale('Once upon a time'), 'Edited.')
        self.assertEqual(json.loads(self.requests[0].content)['messages'][-1]['content'], 'Once upon a time')

    def test_missing_key_fails_before_creating_a_client(self):
        del os.environ['OPENAI_API_KEY']
        with self.assertRaisesRegex(ValueError, 'OPENAI_API_KEY'):
            TextRefiner()
        self.make_client.assert_not_called()

    def test_blank_input_skips_network(self):
        refiner = TextRefiner()
        for text in ('', '  ', '\n'):
            self.assertEqual(refiner.refine_text(text), '')
        self.assertEqual(self.requests, [])

    def test_incomplete_and_empty_replies_are_never_published(self):
        for model, payload in [
            ('gpt-6.1-terra', responses_reply('unfinished', 'incomplete')),
            ('gpt-6.1-terra', responses_reply('   ')),
            ('gpt-4o', chat_reply('unfinished', 'length')),
            ('gpt-4o', chat_reply(None)),
        ]:
            with self.subTest(model=model, payload=payload):
                self.reply = httpx2.Response(200, json=payload)
                with self.assertRaises(ValueError):
                    TextRefiner(model=model).refine_text('fixture transcript')

    def test_provider_rejection_and_connection_loss_do_not_repeat_paid_work(self):
        for reply, error_type in [
            (httpx2.Response(429, json={'error': {'message': 'fixture rate limit'}}), APIStatusError),
            (httpx2.ReadError('interrupted'), APIConnectionError),
        ]:
            with self.subTest(reply=reply):
                self.requests.clear()
                self.reply = reply
                with self.assertRaises(error_type):
                    TextRefiner(model='gpt-6.1-terra').refine_text('fixture')
                self.assertEqual(len(self.requests), 1)

    def test_cli_preserves_non_txt_input_and_writes_edited_text(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(io.StringIO()):
            original = Path(folder, 'recording.notes')
            original.write_text('fixture original', encoding='utf-8')
            self.assertEqual(openai_refiner.main([str(original)]), 0)
            self.assertEqual(original.read_text(encoding='utf-8'), 'fixture original')
            self.assertEqual(Path(folder, 'recording_refined.txt').read_text(encoding='utf-8'), 'Edited.')

    def test_cli_reports_missing_file_before_requesting_an_edit(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stderr(io.StringIO()):
            args = ['openai_refiner.py', str(Path(folder, 'missing.txt'))]
            with patch.object(sys, 'argv', args), patch('dotenv.load_dotenv'), patch('openai.OpenAI') as sdk:
                with self.assertRaises(SystemExit) as exit_status:
                    runpy.run_path(openai_refiner.__file__, run_name='__main__')
                self.assertEqual(exit_status.exception.code, 1)
                sdk.assert_not_called()

    def test_cli_can_recover_two_long_transcripts_with_similar_names(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(io.StringIO()):
            for ending in ('A', 'B'):
                original = Path(folder, 'a' * 237 + 'é' + ending + '_transcript.txt')
                original.write_text('fixture original', encoding='utf-8')
                self.assertEqual(openai_refiner.main([str(original)]), 0)
                self.assertEqual(original.read_text(encoding='utf-8'), 'fixture original')
            outputs = list(Path(folder).glob('*_refined.txt'))
            self.assertEqual(len(outputs), 2)
            self.assertTrue(all(path.read_text(encoding='utf-8') == 'Edited.' for path in outputs))
            self.assertEqual(len(self.requests), 2)

    def test_cli_rejects_an_unusable_output_before_requesting_an_edit(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stderr(io.StringIO()):
            original = Path(folder, 'talk.txt')
            original.write_text('fixture original', encoding='utf-8')
            Path(folder, 'talk_refined.txt').mkdir()
            self.assertEqual(openai_refiner.main([str(original)]), 1)
            self.assertEqual(self.requests, [])

    def test_refinement_failure_keeps_a_downloadable_transcript(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(app.config, UPLOAD_FOLDER=folder, RESULTS_FOLDER=folder),
            patch.object(Config, 'OPENAI_API_KEY', 'test-only'),
            patch('app.get_transcriber') as transcriber,
            patch('app.get_refiner') as refiner,
        ):
            transcriber.return_value.transcribe_file.return_value = 'Raw English text'

            def fail_after_save(_text):
                files = list(Path(folder).glob('*_transcript.txt'))
                self.assertEqual(len(files), 1)
                self.assertEqual(files[0].read_text(), 'Raw English text')
                raise ValueError('Simulated provider rejection')

            refiner.return_value.refine_transcript.side_effect = fail_after_save

            with app.test_client() as client:
                response = client.post(
                    '/upload',
                    data={
                        'files[]': (io.BytesIO(b'audio fixture'), 'Новая запись.m4a'),
                        'engine': 'vosk',
                        'language': 'en',
                    },
                    buffered=True,
                )
                event, done = [
                    json.loads(line.removeprefix('data: '))
                    for line in response.get_data(as_text=True).splitlines()
                    if line.startswith('data: ')
                ]
                self.assertEqual(event['status'], 'partial')
                self.assertEqual(event['error_code'], 'refinement_failed')
                self.assertNotIn('refined_file', event)
                self.assertEqual(done, {'done': True})
                with client.get('/download/' + event['transcript_file']) as download:
                    self.assertEqual(download.data.decode(), 'Raw English text')
                self.assertEqual(len(list(Path(folder).iterdir())), 1)
