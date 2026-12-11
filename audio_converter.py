"""
Helpers for converting audio files into a Vosk-friendly WAV format.
"""

import logging
import math
import os
import subprocess
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)


def is_video_without_audio(path: str) -> bool:
    """Identify a readable video-only container before loading a speech model."""
    try:
        probe = subprocess.run(
            [
                'ffprobe',
                '-v',
                'error',
                '-show_entries',
                'stream=codec_type',
                '-of',
                'default=noprint_wrappers=1:nokey=1',
                path,
            ],
            capture_output=True,
            text=True,
        )
    except FileNotFoundError:
        return False

    # Unreadable inputs follow the engine's normal decoding and recovery path.
    types = set(probe.stdout.splitlines())
    return probe.returncode == 0 and 'video' in types and 'audio' not in types


def _encode_wav(source, destination, *, start=None, duration=None):
    """Write PCM suitable for speech recognition, with one tolerant decoder fallback."""
    for fallback in (False, True):
        flags = '+discardcorrupt+genpts+igndts' if fallback else '+discardcorrupt+genpts'
        command = ['ffmpeg', '-nostdin', '-v', 'error', '-y', '-err_detect', 'ignore_err', '-fflags', flags]
        if fallback:
            command.extend(['-analyzeduration', '100M', '-probesize', '100M'])
        if start is not None:
            command.extend(['-ss', str(start)])
        command.extend(['-i', str(source), '-vn'])
        if duration is not None:
            command.extend(['-t', str(duration)])
        if fallback:
            command.extend(['-af', 'aformat=sample_fmts=s16:channel_layouts=mono'])
        command.extend(
            [
                '-acodec',
                'pcm_s16le',
                '-ac',
                '1',
                '-ar',
                '16000',
                '-max_muxing_queue_size',
                '9999',
                str(destination),
            ]
        )
        try:
            result = subprocess.run(command, capture_output=True, text=True)
        except FileNotFoundError as error:
            raise RuntimeError("ffmpeg is not installed or not available in PATH.") from error
        if result.returncode == 0:
            return

    logger.warning("ffmpeg could not decode %s: %s", source, result.stderr[-1000:])
    raise ValueError(f"Could not convert {Path(source).name}. Try re-saving it as MP3 or WAV.")


def convert_to_wav(input_path: str, output_path: str = None) -> str:
    """Publish a complete 16 kHz mono WAV without overwriting an input on failure."""
    source = Path(input_path)
    target = (
        Path(output_path) if output_path is not None else source.with_name(source.stem + '_converted.wav')
    )
    if source.resolve() == target.resolve():
        raise ValueError("The input and output paths must be different.")
    with tempfile.TemporaryDirectory(dir=target.parent) as staging:
        partial = Path(staging, 'audio.wav')
        _encode_wav(source, partial)
        os.replace(partial, target)
    return str(target)


def get_audio_duration(file_path: str) -> float:
    """Read the duration in seconds with ffprobe."""
    try:
        result = subprocess.run(
            [
                'ffprobe',
                '-v',
                'error',
                '-show_entries',
                'format=duration',
                '-of',
                'default=noprint_wrappers=1:nokey=1',
                file_path,
            ],
            capture_output=True,
            text=True,
        )
    except FileNotFoundError as error:
        raise RuntimeError("ffprobe is not installed or not available in PATH.") from error
    if result.returncode != 0:
        raise ValueError(f"ffprobe could not read {Path(file_path).name}.")
    duration = float(result.stdout.strip())
    if not math.isfinite(duration) or duration < 0:
        raise ValueError("Invalid recording duration.")
    return duration


def split_audio(file_path: str, chunk_duration: int = 300, *, output_dir=None) -> list:
    """Return all chunks in order, or the unmodified source for a short recording."""
    if chunk_duration <= 0:
        raise ValueError("Chunk duration must be positive.")
    duration = get_audio_duration(file_path)
    if duration <= chunk_duration:
        return [file_path]

    source = Path(file_path)
    directory = output_dir or source.parent
    chunks = []
    try:
        for index in range(math.ceil(duration / chunk_duration)):
            with tempfile.NamedTemporaryFile(
                dir=directory, prefix=f'chunk_{index}_', suffix='.wav', delete=False
            ) as chunk:
                chunks.append(chunk.name)
            _encode_wav(source, chunk.name, start=index * chunk_duration, duration=chunk_duration)
    except BaseException:
        for path in chunks:
            Path(path).unlink(missing_ok=True)
        raise
    return chunks
