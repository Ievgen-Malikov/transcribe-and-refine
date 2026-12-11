"""Exercise the native decoder used by Whisper without downloading model weights."""

import io
import unittest
import wave

from transcribe_whisper import WHISPER_AVAILABLE


@unittest.skipUnless(WHISPER_AVAILABLE, 'Install requirements-whisper.txt to exercise the native decoder')
class WhisperDecoderTest(unittest.TestCase):
    def test_decodes_pcm_input_at_the_models_sample_rate(self):
        from faster_whisper.audio import decode_audio

        data = io.BytesIO()
        with wave.open(data, 'wb') as wav:
            wav.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
            wav.writeframes(b'\x01\x20' * 8000)
        data.seek(0)
        samples = decode_audio(data, sampling_rate=16000)
        self.assertEqual(len(samples), 16000)
        self.assertAlmostEqual(float(samples[8000]), 0.25, places=3)
