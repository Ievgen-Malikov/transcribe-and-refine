"""
Speech-to-text helpers powered by Vosk.
"""

import json
import logging
import os
import wave
from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory

from vosk import KaldiRecognizer, Model

from audio_converter import convert_to_wav, split_audio
from config import Config
from runtime_check import require_python_310

require_python_310()

logger = logging.getLogger(__name__)


class VoskTranscriber:
    """Transcribe speech with Vosk across multiple supported languages."""

    def __init__(self, language: str = Config.DEFAULT_AUDIO_LANGUAGE, model_path: str = None):
        """
        Initialize the Vosk transcriber.

        Args:
            language: Audio language code
            model_path: Optional explicit model path
        """
        self.language = language

        if model_path is None:
            model_path = os.path.join('vosk-model', language)

            if not os.path.exists(model_path):
                old_paths = [
                    f'vosk-model-{language}',
                    f'vosk-model-small-{language}',
                ]

                # A flat model has acoustic weights; a parent of language folders does not.
                if any(
                    os.path.isfile(os.path.join('vosk-model', name)) for name in ('am/final.mdl', 'final.mdl')
                ):
                    old_paths.append('vosk-model')

                for path in old_paths:
                    if os.path.exists(path):
                        model_path = path
                        break
                else:
                    raise FileNotFoundError(
                        f"Vosk model for language '{language}' was not found.\n"
                        "Download a model from https://alphacephei.com/vosk/models\n"
                        f"and extract it into 'vosk-model/{language}/'."
                    )

        logger.info("Loading Vosk model for language '%s' from %s", language, model_path)
        self.model = Model(model_path)
        logger.info("Vosk model for '%s' loaded successfully", language)

    def transcribe_wav(self, wav_path: str) -> str:
        """
        Transcribe speech from a WAV file.

        Args:
            wav_path: WAV file path

        Returns:
            Recognized text
        """
        with wave.open(wav_path, "rb") as audio:
            recognizer = KaldiRecognizer(self.model, audio.getframerate())
            recognizer.SetWords(True)
            results = []
            while data := audio.readframes(4000):
                if recognizer.AcceptWaveform(data):
                    results.append(json.loads(recognizer.Result()).get('text', ''))
            results.append(json.loads(recognizer.FinalResult()).get('text', ''))
        return ' '.join(filter(None, results)).strip()

    def transcribe_file(self, file_path: str, max_chunk_duration: int = 600, language: str = None) -> str:
        """Normalize audio as needed, then recognize each segment in recording order."""
        with TemporaryDirectory(prefix='vosk-') as workspace:
            wav_path = file_path
            if not _is_recognizer_wav(file_path):
                wav_path = convert_to_wav(file_path, os.path.join(workspace, 'recording.wav'))
            chunks = split_audio(wav_path, max_chunk_duration, output_dir=workspace)
            if len(chunks) == 1:
                return self.transcribe_wav(chunks[0])
            workers = min(len(chunks), os.cpu_count() or 4)
            with ThreadPoolExecutor(max_workers=workers) as executor:
                # map preserves recording order and propagates a failed segment.
                return ' '.join(filter(None, executor.map(self.transcribe_wav, chunks)))


def _is_recognizer_wav(path: str) -> bool:
    if not path.lower().endswith('.wav'):
        return False
    try:
        with wave.open(path, 'rb') as audio:
            return (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) == (1, 2, 16000)
    except (wave.Error, EOFError):
        # ffmpeg can read more WAV codecs than Python's wave module.
        return False


def transcribe_audio(
    file_path: str, language: str = Config.DEFAULT_AUDIO_LANGUAGE, model_path: str = None
) -> str:
    """
    Convenience helper for Vosk transcription.

    Args:
        file_path: Audio file path
        language: Audio language code
        model_path: Optional Vosk model path

    Returns:
        Recognized text
    """
    transcriber = VoskTranscriber(language=language, model_path=model_path)
    return transcriber.transcribe_file(file_path)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')

    import sys

    if len(sys.argv) > 1:
        audio_file = sys.argv[1]
        try:
            text = transcribe_audio(audio_file)
            print("\n=== Transcript ===")
            print(text)
        except Exception as e:
            print(f"Error: {e}", file=sys.stderr)
            sys.exit(1)
    else:
        print("Usage: python transcribe.py <path_to_audio_file>")
        sys.exit(2)
