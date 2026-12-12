import json
import os
import subprocess
import tempfile
import threading
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from audio_converter import convert_to_wav, get_audio_duration, is_video_without_audio, split_audio
from transcribe import VoskTranscriber, transcribe_audio
from transcribe_whisper import WhisperTranscriber, transcribe_audio_whisper


class LocalAudioTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.audio = self.folder / 'recording.wav'

    def write_wav(self, *, channels=1, sample_rate=16000, seconds=1.25):
        with wave.open(str(self.audio), 'wb') as output:
            output.setparams((channels, 2, sample_rate, 0, 'NONE', ''))
            output.writeframes(b'\x01\x00' * (channels * int(seconds * sample_rate)))

    def test_convert_stereo_and_split_keep_last_fraction_of_recording(self):
        self.write_wav(channels=2, sample_rate=48000)
        converted = convert_to_wav(str(self.audio))
        self.assertAlmostEqual(get_audio_duration(converted), 1.25, places=2)
        chunks = split_audio(converted, 1)
        frames = []
        for chunk in chunks:
            with wave.open(chunk, 'rb') as audio:
                self.assertEqual(
                    (audio.getnchannels(), audio.getframerate(), audio.getsampwidth()), (1, 16000, 2)
                )
                frames.append(audio.getnframes())
        self.assertEqual(frames, [16000, 4000])
        self.assertEqual(split_audio(converted, 2), [converted])

    def test_conversion_can_recover_after_first_decoder_attempt(self):
        self.write_wav()
        real_run = subprocess.run
        attempts = []

        def fail_first(command, **kwargs):
            attempts.append(command)
            if len(attempts) == 1:
                return subprocess.CompletedProcess(command, 1, '', 'decoder failed')
            return real_run(command, **kwargs)

        with patch('audio_converter.subprocess.run', side_effect=fail_first):
            result = convert_to_wav(str(self.audio))
        self.assertEqual(len(attempts), 2)
        self.assertAlmostEqual(get_audio_duration(result), 1.25)

    def test_corrupt_recording_keeps_existing_output_after_both_attempts(self):
        self.audio.write_bytes(b'not audio')
        target = self.folder / 'previous.wav'
        target.write_bytes(b'existing output')
        self.assertFalse(is_video_without_audio(str(self.audio)))
        with self.assertRaisesRegex(ValueError, 'convert'):
            convert_to_wav(str(self.audio), str(target))
        self.assertEqual(target.read_bytes(), b'existing output')
        self.assertEqual(set(self.folder.iterdir()), {self.audio, target})
        with self.assertRaises(ValueError):
            get_audio_duration(str(self.audio))

    def test_source_cannot_be_used_as_output(self):
        self.write_wav()
        before = self.audio.read_bytes()
        with self.assertRaises(ValueError):
            convert_to_wav(str(self.audio), str(self.audio))
        self.assertEqual(self.audio.read_bytes(), before)

    def test_missing_tools_diagnose_dependency(self):
        with patch('audio_converter.subprocess.run', side_effect=FileNotFoundError):
            self.assertFalse(is_video_without_audio(str(self.audio)))
            with self.assertRaisesRegex(RuntimeError, 'ffmpeg'):
                convert_to_wav(str(self.audio))
            with self.assertRaisesRegex(RuntimeError, 'ffprobe'):
                get_audio_duration(str(self.audio))

    def test_failure_to_extract_middle_chunk_aborts_and_cleans_up(self):
        self.write_wav(seconds=2.25)
        before = self.audio.read_bytes()
        real_run = subprocess.run

        def fail_middle(command, **kwargs):
            if '-ss' in command and float(command[command.index('-ss') + 1]) == 1:
                Path(command[-1]).write_bytes(b'incomplete')
                return subprocess.CompletedProcess(command, 1, '', 'unreadable')
            return real_run(command, **kwargs)

        with patch('audio_converter.subprocess.run', side_effect=fail_middle):
            with self.assertRaises(ValueError):
                split_audio(str(self.audio), 1)
        self.assertEqual(list(self.folder.iterdir()), [self.audio])
        self.assertEqual(self.audio.read_bytes(), before)

    def test_vosk_normalizes_stereo_wav_and_keeps_original_on_error(self):
        self.write_wav(channels=2, sample_rate=48000)
        original = self.audio.read_bytes()

        def check_input(path):
            with wave.open(path, 'rb') as audio:
                self.assertEqual(audio.getnchannels(), 1)
                self.assertEqual(audio.getframerate(), 16000)
            raise RuntimeError('model failed')

        transcriber = object.__new__(VoskTranscriber)
        with patch.object(transcriber, 'transcribe_wav', side_effect=check_input):
            with self.assertRaisesRegex(RuntimeError, 'model failed'):
                transcriber.transcribe_file(str(self.audio))
        self.assertEqual(list(self.folder.iterdir()), [self.audio])
        self.assertEqual(self.audio.read_bytes(), original)

    def test_mp4_uses_private_workspace_and_preserves_existing_neighbor(self):
        source = self.folder / 'interview.mp4'
        subprocess.run(
            [
                'ffmpeg',
                '-v',
                'error',
                '-f',
                'lavfi',
                '-i',
                'color=s=16x16:d=0.1',
                '-f',
                'lavfi',
                '-i',
                'sine=duration=0.1',
                '-c:v',
                'mpeg4',
                '-c:a',
                'aac',
                str(source),
            ],
            check=True,
        )
        self.assertFalse(is_video_without_audio(str(source)))
        neighbor = self.folder / 'interview_converted.wav'
        neighbor.write_bytes(b'existing user data')
        transcriber = object.__new__(VoskTranscriber)
        with patch.object(transcriber, 'transcribe_wav', return_value='a voice') as recognize:
            self.assertEqual(transcriber.transcribe_file(str(source)), 'a voice')
        converted = Path(recognize.call_args.args[0])
        self.assertFalse(converted.exists())
        self.assertFalse(converted.parent.exists())
        self.assertEqual(neighbor.read_bytes(), b'existing user data')
        self.assertTrue(source.is_file())

    def test_vosk_parallel_chunks_return_in_order_and_propagate_a_model_failure(self):
        self.write_wav()
        transcriber = object.__new__(VoskTranscriber)
        final_chunk_received = threading.Event()

        def out_of_order(path):
            with wave.open(path, 'rb') as audio:
                if audio.getnframes() < 16000:
                    final_chunk_received.set()
                    return 'second'
            self.assertTrue(final_chunk_received.wait(2))
            return 'first'

        with (
            patch('transcribe.os.cpu_count', return_value=2),
            patch.object(transcriber, 'transcribe_wav', side_effect=out_of_order),
        ):
            self.assertEqual(transcriber.transcribe_file(str(self.audio), 1), 'first second')
        with patch.object(transcriber, 'transcribe_wav', side_effect=ValueError('failed segment')):
            with self.assertRaisesRegex(ValueError, 'failed segment'):
                transcriber.transcribe_file(str(self.audio), 1)
        self.assertEqual(list(self.folder.iterdir()), [self.audio])

    def test_vosk_streams_segments_and_final_text_without_loading_models(self):
        self.write_wav(seconds=0.55)
        with patch('transcribe.Model') as model, patch('transcribe.KaldiRecognizer') as recognizer:
            decoder = recognizer.return_value
            decoder.AcceptWaveform.side_effect = [True, False, True]
            decoder.Result.side_effect = [json.dumps({'text': 'first'}), json.dumps({'text': ''})]
            decoder.FinalResult.return_value = json.dumps({'text': 'last'})
            actual = transcribe_audio(str(self.audio), language='en', model_path='local-model')
            self.assertEqual(actual, 'first last')
            model.assert_called_once_with('local-model')
            self.assertEqual(recognizer.call_args.args, (model.return_value, 16000))
        self.assertTrue(self.audio.exists())

    def test_vosk_missing_language_does_not_load_multilanguage_parent(self):
        previous = os.getcwd()
        self.addCleanup(os.chdir, previous)
        os.chdir(self.folder)
        Path('vosk-model/en').mkdir(parents=True)
        with patch('transcribe.Model') as model:
            with self.assertRaisesRegex(FileNotFoundError, 'ru'):
                VoskTranscriber(language='ru')
            Path('vosk-model-small-ru').mkdir()
            VoskTranscriber(language='ru')
            model.assert_called_once_with('vosk-model-small-ru')


class WhisperTest(unittest.TestCase):
    def test_missing_optional_engine(self):
        with patch('transcribe_whisper.WHISPER_AVAILABLE', False):
            with self.assertRaisesRegex(ImportError, 'faster-whisper'):
                WhisperTranscriber()

    def test_cpu_and_gpu_compute_defaults_and_lazy_segment_failure(self):
        fake_torch = SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: True))
        with (
            patch('transcribe_whisper.WHISPER_AVAILABLE', True),
            patch('transcribe_whisper.WhisperModel', create=True) as model,
            patch.dict('sys.modules', torch=fake_torch),
        ):
            info = SimpleNamespace(language='en', language_probability=1)
            segments = [SimpleNamespace(text=text, start=0, end=1) for text in (' Hello', ' there ')]
            model.return_value.transcribe.return_value = (iter(segments), info)
            with self.assertLogs('transcribe_whisper', level='DEBUG') as logs:
                self.assertEqual(transcribe_audio_whisper('sample', use_gpu=False), 'Hello there')
            self.assertNotIn('Hello', '\n'.join(logs.output))
            model.assert_called_with('base', device='cpu', compute_type='int8')
            transcriber = WhisperTranscriber()
            model.assert_called_with('base', device='cuda', compute_type='float16')

            def broken_segments():
                yield segments[0]
                raise RuntimeError('decoder interrupted')

            model.return_value.transcribe.return_value = (broken_segments(), info)
            with self.assertRaisesRegex(RuntimeError, 'decoder interrupted'):
                transcriber.transcribe_file('sample', language='en')
            self.assertEqual(model.return_value.transcribe.call_args.kwargs['language'], 'en')


class EdgeCaseTest(unittest.TestCase):
    def test_duration_and_segment_limits_reject_invalid_values(self):
        with self.assertRaisesRegex(ValueError, 'positive'):
            split_audio('unused', 0)
        with patch(
            'audio_converter.subprocess.run', return_value=subprocess.CompletedProcess([], 0, 'nan', '')
        ):
            with self.assertRaisesRegex(ValueError, 'duration'):
                get_audio_duration('unused')

    def test_language_specific_and_flat_vosk_models(self):
        with tempfile.TemporaryDirectory() as directory, patch('transcribe.Model') as model:
            original = os.getcwd()
            try:
                os.chdir(directory)
                Path('vosk-model/ru').mkdir(parents=True)
                VoskTranscriber('ru')
                model.assert_called_with(os.path.join('vosk-model', 'ru'))
                Path('vosk-model/ru').rmdir()
                Path('vosk-model/am').mkdir()
                Path('vosk-model/am/final.mdl').touch()
                VoskTranscriber('ru')
                model.assert_called_with('vosk-model')
            finally:
                os.chdir(original)

    def test_non_wave_audio_with_wav_extension_is_normalized(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory, 'disguised.wav')
            subprocess.run(
                [
                    'ffmpeg',
                    '-v',
                    'error',
                    '-f',
                    'lavfi',
                    '-i',
                    'sine=duration=0.1',
                    '-c:a',
                    'flac',
                    '-f',
                    'flac',
                    str(source),
                ],
                check=True,
            )
            original = source.read_bytes()

            def recognized(path):
                with wave.open(path, 'rb') as normalized:
                    self.assertEqual((normalized.getnchannels(), normalized.getframerate()), (1, 16000))
                return 'hello'

            with patch.object(VoskTranscriber, 'transcribe_wav', side_effect=recognized):
                self.assertEqual(object.__new__(VoskTranscriber).transcribe_file(str(source)), 'hello')
            self.assertEqual(source.read_bytes(), original)
            self.assertEqual(list(Path(directory).iterdir()), [source])


class CommandLineTest(unittest.TestCase):
    """Exercise the command-line entry points offline, with substitute speech engines."""

    @staticmethod
    def run_cli(module, args, modules):
        import contextlib
        import io
        import runpy
        import sys

        stdout = io.StringIO()
        stderr = io.StringIO()
        with (
            patch.object(sys, 'argv', [module + '.py', *args]),
            patch.dict(sys.modules, modules),
            patch('config.Config.DEFAULT_AUDIO_LANGUAGE', 'en'),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            try:
                runpy.run_path(
                    str(Path(__file__).resolve().parents[1] / (module + '.py')), run_name='__main__'
                )
            except SystemExit as exit_status:
                return exit_status.code, stdout.getvalue(), stderr.getvalue()
        return 0, stdout.getvalue(), stderr.getvalue()

    def test_usage_is_displayed_for_both_entry_points(self):
        for module in ('transcribe', 'transcribe_whisper'):
            with self.subTest(module=module):
                code, output, _ = self.run_cli(module, [], {'torch': None, 'faster_whisper': None})
                self.assertEqual(code, 2)
                self.assertIn('Usage:', output)

    def test_vosk_cli_emits_text_or_reports_decode_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            original = os.getcwd()
            try:
                os.chdir(directory)
                Path('vosk-model/en').mkdir(parents=True)
                with wave.open('sample.wav', 'wb') as recording:
                    recording.setparams((1, 2, 16000, 0, 'NONE', ''))
                    recording.writeframes(b'\x00\x00' * 160)
                fake = Mock()
                decoder = fake.KaldiRecognizer.return_value
                decoder.AcceptWaveform.return_value = False
                decoder.FinalResult.return_value = '{"text":"spoken text"}'
                code, output, _ = self.run_cli('transcribe', ['sample.wav'], {'vosk': fake})
                self.assertEqual(code, 0)
                self.assertIn('spoken text', output)
                decoder.FinalResult.side_effect = RuntimeError('bad recording')
                code, _, error = self.run_cli('transcribe', ['sample.wav'], {'vosk': fake})
                self.assertEqual(code, 1)
                self.assertIn('bad recording', error)
            finally:
                os.chdir(original)

    def test_whisper_cli_reports_detected_device_and_transcription(self):
        info = SimpleNamespace(language='en', language_probability=1)
        for torch, expected in ((None, 'cpu'), (Mock(), 'cuda'), (Mock(), 'cpu')):
            if torch is not None:
                torch.cuda.is_available.return_value = expected == 'cuda'
                torch.cuda.get_device_name.return_value = 'Test GPU'
            fake_engine = Mock()
            fake_engine.WhisperModel.return_value.transcribe.return_value = (
                [SimpleNamespace(start=0, end=1, text='speech')],
                info,
            )
            code, output, _ = self.run_cli(
                'transcribe_whisper',
                ['sample.wav'],
                {
                    'torch': torch,
                    'faster_whisper': fake_engine,
                },
            )
            self.assertEqual(code, 0)
            self.assertIn('speech', output)
            self.assertEqual(fake_engine.WhisperModel.call_args.kwargs['device'], expected)
            self.assertEqual(
                fake_engine.WhisperModel.return_value.transcribe.call_args.kwargs['language'], 'en'
            )
        code, _, error = self.run_cli(
            'transcribe_whisper', ['sample.wav'], {'torch': None, 'faster_whisper': None}
        )
        self.assertEqual(code, 1)
        self.assertIn('faster-whisper', error)

    def test_whisper_explicit_device_and_precision_do_not_require_torch(self):
        with (
            patch('transcribe_whisper.WHISPER_AVAILABLE', True),
            patch('transcribe_whisper.WhisperModel', create=True) as model,
            patch.dict('sys.modules', torch=None),
        ):
            WhisperTranscriber(model_size='small', device='cpu', compute_type='float32')
            model.assert_called_once_with('small', device='cpu', compute_type='float32')
