import io
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import app as server


def events(response):
    return [
        json.loads(line.removeprefix('data: '))
        for line in response.get_data(as_text=True).splitlines()
        if line.startswith('data: ')
    ]


class HttpContractsTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enter_scratch_directory())
        self.uploads = root / 'uploads'
        self.results = root / 'results'
        self.uploads.mkdir()
        self.results.mkdir()
        self.patch(
            patch.dict(
                server.app.config,
                UPLOAD_FOLDER=str(self.uploads),
                RESULTS_FOLDER=str(self.results),
                MAX_CONTENT_LENGTH=1024 * 1024,
            )
        )
        self.patch(patch.object(server.Config, 'OPENAI_API_KEY', 'private-unit-test-key'))
        self.transcriber = self.patch(patch('app.get_transcriber'))
        self.refiner = self.patch(patch('app.get_refiner'))
        self.transcriber.return_value.transcribe_file.side_effect = lambda path, language: Path(
            path
        ).read_text()
        self.refiner.return_value.refine_transcript.side_effect = str.upper
        self.client = server.app.test_client()

    def enter_scratch_directory(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        return directory.name

    def patch(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def upload(self, files, client=None, buffered=True, **fields):
        return (client or self.client).post(
            '/upload',
            data={
                'files[]': [(io.BytesIO(content), name) for name, content in files],
                'engine': 'vosk',
                'language': 'en',
                **fields,
            },
            buffered=buffered,
        )

    def test_validation_precedes_any_work(self):
        response = self.client.post('/upload')
        self.assertEqual(response.get_json()['error_code'], 'no_files_uploaded')
        self.assertEqual(self.upload([('', b'')]).get_json()['error_code'], 'no_files_selected')
        for field, value, code in [
            ('engine', 'missing', 'invalid_engine'),
            ('language', 'missing', 'invalid_audio_language'),
        ]:
            with self.subTest(field=field):
                result = self.upload([('test.wav', b'content')], **{field: value})
                self.assertEqual(result.status_code, 400)
                self.assertEqual(result.json['error_code'], code)
        with patch.object(server, 'WHISPER_AVAILABLE', False):
            self.assertEqual(
                self.upload([('test.wav', b'')], engine='whisper').json['error_code'], 'whisper_unavailable'
            )
        with patch.object(server.Config, 'OPENAI_API_KEY', None):
            self.assertEqual(self.upload([('test.wav', b'')]).json['error_code'], 'openai_not_configured')
            self.assertFalse(self.client.get('/health').json['openai_configured'])
        self.transcriber.assert_not_called()
        self.refiner.assert_not_called()
        self.assertFalse(list(self.uploads.iterdir()))

    def test_oversized_request_returns_json(self):
        with patch.dict(server.app.config, MAX_CONTENT_LENGTH=1024):
            response = self.upload([('large.wav', b'a' * 2048)])
        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.json['error_code'], 'file_too_large')
        self.transcriber.assert_not_called()

    def test_ukrainian_recordings_reach_each_selected_engine(self):
        self.assertIn('uk', self.client.get('/health').json['supported_audio_languages'])
        for engine in ('vosk', 'whisper'):
            with self.subTest(engine=engine), patch.object(server, 'WHISPER_AVAILABLE', True):
                response = self.upload([('dialog.wav', 'Добрий день'.encode())], engine=engine, language='uk')
                self.assertEqual(response.status_code, 200)
                result, done = events(response)
                self.assertEqual(result['status'], 'success')
                self.assertEqual(done, {'done': True})
                self.transcriber.assert_called_with(engine=engine, language='uk')
                self.assertEqual(
                    self.transcriber.return_value.transcribe_file.call_args.kwargs['language'], 'uk'
                )

    def test_mixed_batch_keeps_order_and_continues_after_each_failure(self):
        def recognize(path, language):
            contents = Path(path).read_text()
            if contents == 'broken':
                raise ValueError('Unable to decode audio')
            return contents

        self.transcriber.return_value.transcribe_file.side_effect = recognize
        response = self.upload(
            [
                ('note.txt', b'unsupported'),
                ('silence.wav', b' '),
                ('broken.mp3', b'broken'),
                ('english.m4a', b'hello'),
            ]
        )
        self.assertEqual(response.mimetype, 'text/event-stream')
        rejected, silence, broken, complete, done = events(response)
        self.assertEqual([item['file_index'] for item in (rejected, silence, broken, complete)], [0, 1, 2, 3])
        self.assertEqual(rejected['error_code'], 'unsupported_format')
        self.assertIn('mp4', rejected['error_details']['allowed_extensions'])
        self.assertEqual(silence['error_code'], 'transcription_failed')
        self.assertEqual(broken['status'], 'error')
        self.assertEqual(complete['filename'], 'english.m4a')
        self.assertEqual(complete['status'], 'success')
        self.assertEqual(done, {'done': True})
        self.refiner.return_value.refine_transcript.assert_called_once_with('hello')
        self.assertFalse(list(self.uploads.iterdir()))

    def test_disconnected_batch_releases_all_uploads_and_keeps_finished_result(self):
        response = self.upload([('first.wav', b'one'), ('second.wav', b'two')], buffered=False)
        try:
            first = json.loads(next(iter(response.response)).decode().removeprefix('data: '))
            self.assertEqual(first['status'], 'success')
        finally:
            response.close()
        self.assertFalse(list(self.uploads.iterdir()))
        self.assertEqual(self.transcriber.return_value.transcribe_file.call_count, 1)
        self.assertEqual((self.results / first['transcript_file']).read_text(), 'one')

    def test_concurrent_identical_names_keep_results_attached_to_their_recordings(self):
        def submit(word):
            event, done = events(
                self.upload([('dialog.wav', word.encode())], client=server.app.test_client())
            )
            self.assertEqual(done, {'done': True})
            return (self.results / event['refined_file']).read_text()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(list(pool.map(submit, ('first', 'second'))), ['FIRST', 'SECOND'])
        self.assertEqual(len(list(self.results.glob('*_transcript.txt'))), 2)

    def test_download_boundaries_and_legacy_names(self):
        for filename, display in [
            ('old_transcript.txt', 'old_transcript.txt'),
            ('20260701_183055_sample.txt', 'sample.txt'),
        ]:
            (self.results / filename).write_text('existing result')
            with self.client.get('/download/' + filename) as response:
                self.assertEqual(response.status_code, 200)
                self.assertIn(display, response.headers['Content-Disposition'])
                self.assertEqual(response.data, b'existing result')
        self.assertEqual(self.client.get('/download/missing.txt').status_code, 404)
        (self.results / 'folder').mkdir()
        self.assertEqual(self.client.get('/download/folder').status_code, 404)
        # A link pointing outside the configured results directory cannot be a result.
        outside = self.uploads / 'private.txt'
        outside.write_text('test fixture')
        (self.results / 'link.txt').symlink_to(outside)
        with self.client.get('/download/link.txt') as response:
            self.assertEqual(response.status_code, 403)
            self.assertNotIn(b'test fixture', response.data)

    def test_public_configuration_exposes_capabilities_and_keeps_key_private(self):
        for endpoint in ('/', '/health'):
            response = self.client.get(endpoint)
            self.assertEqual(response.status_code, 200)
            self.assertNotIn(b'private-unit-test-key', response.data)
            self.assertIn('no-store', response.headers['Cache-Control'])
        self.assertEqual(
            self.client.get('/health').json['default_audio_language'], server.Config.DEFAULT_AUDIO_LANGUAGE
        )

    def test_result_formats_work_for_saved_unicode_transcripts_without_processing(self):
        name = '20260101_170000_Диалог_transcript.txt'
        text = 'Alex: Hello!\nСэм: <studio> & [team]\n\nNext part.'
        (self.results / name).write_text(text, encoding='utf-8')
        with self.client.get('/download/' + name + '?mode=preview') as preview:
            self.assertEqual(preview.mimetype, 'text/plain')
            self.assertEqual(preview.mimetype_params['charset'], 'utf-8')
            self.assertEqual(preview.headers['X-Content-Type-Options'], 'nosniff')
            self.assertTrue(preview.headers['Content-Disposition'].startswith('inline;'))
            self.assertEqual(preview.get_data(as_text=True), text)
        with self.client.get('/download/' + name + '?mode=markdown') as export:
            self.assertEqual(export.mimetype, 'text/markdown')
            self.assertIn('_transcript.md', export.headers['Content-Disposition'])
            self.assertTrue(export.headers['Content-Disposition'].startswith('attachment;'))
            self.assertEqual(
                export.get_data(as_text=True),
                '# Диалог\n\nAlex: Hello!  \nСэм: &lt;studio&gt; &amp; \\[team\\]\n\nNext part.\n',
            )
        self.assertEqual(list(self.results.iterdir()), [self.results / name])
        self.transcriber.assert_not_called()
        self.refiner.assert_not_called()

    def test_markdown_preserves_literal_dialogue_markers(self):
        (self.results / 'speakers.txt').write_text(
            'Start\n---\n2. Example\n- Yes\n===\n+ End', encoding='utf-8'
        )
        with self.client.get('/download/speakers.txt?mode=markdown') as response:
            self.assertEqual(
                response.get_data(as_text=True),
                '# speakers\n\nStart  \n\\---  \n2\\. Example  \n\\- Yes  \n\\===  \n\\+ End\n',
            )

    def test_result_view_and_export_reject_missing_and_out_of_bounds_files(self):
        outside = self.uploads / 'outside.txt'
        outside.write_text('private fixture')
        (self.results / 'link.txt').symlink_to(outside)
        (self.results / 'other.html').write_text('other fixture')
        for mode in ('preview', 'markdown'):
            with self.subTest(mode=mode):
                self.assertEqual(self.client.get('/download/link.txt?mode=' + mode).status_code, 403)
                self.assertEqual(self.client.get('/download/absent.txt?mode=' + mode).status_code, 404)
                self.assertEqual(self.client.get('/download/other.html?mode=' + mode).status_code, 404)
        self.assertEqual(self.client.get('/download/other.html?mode=unknown').status_code, 400)

    def test_missing_model_is_reported_before_refinement(self):
        self.transcriber.side_effect = FileNotFoundError()
        event, done = events(self.upload([('', b''), ('speech.wav', b'hello')]))
        self.assertEqual(event['error_code'], 'model_missing')
        self.assertEqual(event['error_details']['language'], 'en')
        self.assertEqual(done, {'done': True})
        self.refiner.assert_not_called()

    def test_disk_failure_staging_batch_drops_temporary_files_before_any_recognition(self):
        for simulate in (
            patch('app.TemporaryDirectory', side_effect=OSError('no disk')),
            patch('werkzeug.datastructures.FileStorage.save', side_effect=OSError('full disk')),
        ):
            with simulate:
                response = self.upload([('test.wav', b'content')])
            self.assertEqual(response.status_code, 500)
            self.assertEqual(response.json['error_code'], 'upload_storage_failed')
            self.assertFalse(list(self.uploads.iterdir()))
            self.transcriber.assert_not_called()

    def test_failed_result_write_leaves_previous_complete_file_intact(self):
        final = self.results / 'example.txt'
        final.write_text('previous')
        with patch.object(Path, 'replace', side_effect=OSError('disk error')), self.assertRaises(OSError):
            server.write_result(self.results, final.name, 'replacement')
        self.assertEqual(list(self.results.iterdir()), [final])
        self.assertEqual(final.read_text(), 'previous')

    def test_original_storage_failure_skips_cloud_editing(self):
        with patch('app.write_result', side_effect=OSError('private path')):
            failed, done = events(self.upload([('interview.wav', b'hello')]))
        self.assertEqual(failed['status'], 'error')
        self.assertEqual(failed['error_code'], 'transcript_storage_failed')
        self.assertNotIn('transcript_file', failed)
        self.assertNotIn('private path', failed['error'])
        self.assertEqual(done, {'done': True})
        self.refiner.assert_not_called()

    def test_edited_storage_failure_keeps_the_downloadable_original(self):
        real_write = server.write_result

        def write(folder, name, text):
            if name.endswith('_refined.txt'):
                raise OSError('private path')
            real_write(folder, name, text)

        with patch('app.write_result', side_effect=write):
            partial, done = events(self.upload([('interview.wav', b'hello')]))
        self.assertEqual(partial['status'], 'partial')
        self.assertEqual(partial['error_code'], 'refined_storage_failed')
        self.assertNotIn('refined_file', partial)
        self.assertNotIn('private path', partial['error'])
        self.assertEqual(done, {'done': True})
        self.refiner.return_value.refine_transcript.assert_called_once_with('hello')
        with self.client.get('/download/' + partial['transcript_file']) as download:
            self.assertEqual(download.data, b'hello')

    def test_download_storage_failure_omits_private_server_details(self):
        (self.results / 'report.txt').write_text('test')
        with patch('app.send_file', side_effect=OSError('sensitive details')):
            response = self.client.get('/download/report.txt')
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json['error_code'], 'download_failed')
        self.assertNotIn(b'sensitive details', response.data)
