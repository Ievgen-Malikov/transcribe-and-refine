import io
import json
import os
import subprocess
import tempfile
import unittest
import wave
from unittest.mock import patch

from app import app
from audio_converter import convert_to_wav
from config import Config


class Mp4UploadTest(unittest.TestCase):
    def test_video_without_audio_reports_missing_track_before_loading_a_model(self):
        with tempfile.TemporaryDirectory() as folder:
            video = subprocess.check_output(
                [
                    'ffmpeg',
                    '-v',
                    'error',
                    '-f',
                    'lavfi',
                    '-i',
                    'color=s=16x16:d=0.1',
                    '-c:v',
                    'mpeg4',
                    '-an',
                    '-movflags',
                    'frag_keyframe+empty_moov',
                    '-f',
                    'mp4',
                    'pipe:1',
                ]
            )
            with (
                patch.dict(app.config, UPLOAD_FOLDER=folder, RESULTS_FOLDER=folder),
                patch.object(Config, 'OPENAI_API_KEY', 'test-only'),
                patch('app.get_transcriber') as transcriber,
                patch('app.get_refiner') as refiner,
            ):
                response = app.test_client().post(
                    '/upload',
                    data={
                        'files[]': (io.BytesIO(video), 'silent.MP4'),
                        'engine': 'vosk',
                        'language': 'en',
                    },
                    buffered=True,
                )
                events = [
                    json.loads(line[6:])
                    for line in response.get_data(as_text=True).splitlines()
                    if line.startswith('data: ')
                ]
                self.assertEqual(events[0]['error_code'], 'no_audio_stream')
                self.assertEqual(events[1], {'done': True})
                self.assertEqual(os.listdir(folder), [])
                transcriber.assert_not_called()
                refiner.assert_not_called()

    def test_mp4_upload_extracts_audio_and_produces_results(self):
        with tempfile.TemporaryDirectory() as directory:
            source = os.path.join(directory, 'sample.mp4')
            subprocess.run(
                [
                    'ffmpeg',
                    '-v',
                    'error',
                    '-y',
                    '-f',
                    'lavfi',
                    '-i',
                    'sine=frequency=440:duration=0.2',
                    '-c:a',
                    'aac',
                    source,
                ],
                check=True,
            )

            class Transcriber:
                def transcribe_file(self, path, language):
                    converted = convert_to_wav(path)
                    with wave.open(converted, 'rb') as audio:
                        self_test.assertEqual((audio.getnchannels(), audio.getframerate()), (1, 16000))
                    return 'English transcript'

            class Refiner:
                def refine_transcript(self, text):
                    return text + '.'

            self_test = self
            with (
                patch.dict(app.config, UPLOAD_FOLDER=directory, RESULTS_FOLDER=directory),
                patch.object(Config, 'OPENAI_API_KEY', 'test-only'),
                patch('app.get_transcriber', return_value=Transcriber()),
                patch('app.get_refiner', return_value=Refiner()),
            ):
                with open(source, 'rb') as audio:
                    data = audio.read()
                for name in ('dialog.MP4', 'a' * 222 + '.MP4', '演' * 82 + '.MP4'):
                    with self.subTest(name=name), app.test_client() as client:
                        response = client.post(
                            '/upload',
                            data={
                                'files[]': (io.BytesIO(data), name),
                                'engine': 'vosk',
                                'language': 'en',
                            },
                            buffered=True,
                        )
                        events = [
                            json.loads(line[6:])
                            for line in response.get_data(as_text=True).splitlines()
                            if line.startswith('data: ')
                        ]
                        result = events[0]
                        self.assertEqual(result['status'], 'success', result)
                        self.assertEqual(result['filename'], name)
                        for kind in ('transcript', 'refined'):
                            filename = result[kind + '_file']
                            self.assertLessEqual(len(filename.encode('utf-8')), 255)
                            self.assertTrue(result[kind + '_display'].startswith(name[0]))
                            with client.get('/download/' + filename) as download:
                                self.assertEqual(download.status_code, 200)
                                self.assertIn(b'English transcript', download.data)

    def test_file_picker_lists_mp4(self):
        response = app.test_client().get('/')
        self.assertIn('.mp4', response.get_data(as_text=True))


if __name__ == '__main__':
    unittest.main()
