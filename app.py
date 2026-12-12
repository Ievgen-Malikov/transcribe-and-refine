"""
Flask application for local audio transcription and optional text refinement.
"""

import json
import logging
import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from html import escape
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from typing import Optional

from flask import Flask, Response, jsonify, render_template, request, send_file

from audio_converter import is_video_without_audio
from config import Config
from openai_refiner import TextRefiner
from runtime_check import require_python_310
from transcribe import VoskTranscriber
from transcribe_whisper import WHISPER_AVAILABLE, WhisperTranscriber

require_python_310()

# Logging setup
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Create the Flask app.
app = Flask(__name__)
app.config.from_object(Config)
app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 0

# Cache heavy objects so they are initialized lazily only once.
transcribers_cache = {}
refiner = None
model_load_lock = Lock()
refiner_lock = Lock()


def make_error_response(
    message: str,
    status_code: int,
    error_code: str,
    error_details: Optional[dict] = None,
):
    """Build a consistent JSON error response."""
    payload = {'error': message, 'error_code': error_code}
    if error_details:
        payload['error_details'] = error_details

    return jsonify(payload), status_code


def format_sse_event(payload: dict) -> str:
    """Serialize a single Server-Sent Events payload."""
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def build_result_filenames(timestamp: str, original_filename: str) -> dict:
    """Create server-side and download filenames for processing results."""
    original_base_name = os.path.splitext(os.path.basename(original_filename.replace('\\', '/')))[0]
    safe_stem = re.sub(r'[<>:"|?*\x00-\x1f\x7f]', '-', original_base_name)
    # Leave space for the longest generated filename on 255-byte filesystems.
    max_stem_bytes = 255 - len(f'{timestamp}__transcript.txt'.encode('utf-8'))
    safe_stem = (
        safe_stem.encode('utf-8')[:max_stem_bytes].decode('utf-8', errors='ignore').rstrip('. ') or 'audio'
    )

    return {
        'transcript_file': f"{timestamp}_{safe_stem}_transcript.txt",
        'refined_file': f"{timestamp}_{safe_stem}_refined.txt",
        'transcript_display': f"{safe_stem}_transcript.txt",
        'refined_display': f"{safe_stem}_refined.txt",
    }


def validate_request_options(engine: str, language: str):
    """Validate requested engine and audio language before processing."""
    if engine not in Config.SUPPORTED_ENGINES:
        return make_error_response(
            f"Unsupported engine '{engine}'.",
            400,
            'invalid_engine',
            {'engine': engine, 'supported_engines': list(Config.SUPPORTED_ENGINES)},
        )

    if language not in Config.SUPPORTED_AUDIO_LANGUAGES:
        return make_error_response(
            f"Unsupported audio language '{language}'.",
            400,
            'invalid_audio_language',
            {'language': language, 'supported_languages': list(Config.SUPPORTED_AUDIO_LANGUAGES)},
        )

    if engine == 'whisper' and not WHISPER_AVAILABLE:
        return make_error_response(
            "Whisper is not installed on this instance.",
            400,
            'whisper_unavailable',
        )

    if not Config.OPENAI_API_KEY:
        return make_error_response(
            "OpenAI is not configured. Set OPENAI_API_KEY in your .env file.",
            400,
            'openai_not_configured',
        )

    return None


def get_public_app_config() -> dict:
    """Expose safe UI-facing config values to the client."""
    return {
        'allowedExtensions': sorted(Config.ALLOWED_EXTENSIONS),
        'defaultUiLanguage': Config.DEFAULT_UI_LANGUAGE,
        'defaultAudioLanguage': Config.DEFAULT_AUDIO_LANGUAGE,
        'defaultEngine': Config.DEFAULT_ENGINE,
        'supportedAudioLanguages': list(Config.SUPPORTED_AUDIO_LANGUAGES),
        'supportedUiLanguages': list(Config.SUPPORTED_AUDIO_LANGUAGES),
        'supportedEngines': list(Config.SUPPORTED_ENGINES),
        'maxContentLengthMb': round(app.config['MAX_CONTENT_LENGTH'] / (1024 * 1024)),
        'maxContentLengthBytes': app.config['MAX_CONTENT_LENGTH'],
    }


def get_asset_version() -> int:
    """Build a simple cache-busting version based on static asset mtimes."""
    asset_paths = [
        os.path.join(app.root_path, 'templates', 'index.html'),
        os.path.join(app.root_path, 'static', 'css', 'index.css'),
        os.path.join(app.root_path, 'static', 'js', 'index.js'),
    ]
    return int(max(os.path.getmtime(path) for path in asset_paths if os.path.exists(path)))


def resolve_download_path(filename: str) -> str:
    """Resolve a result filename to an absolute safe path inside RESULTS_FOLDER."""
    results_folder = os.path.realpath(app.config['RESULTS_FOLDER'])
    filepath = os.path.realpath(os.path.join(results_folder, filename))

    if os.path.commonpath([results_folder, filepath]) != results_folder:
        raise PermissionError("Invalid file path")

    return filepath


def strip_timestamp_prefix(filename: str) -> str:
    """Remove the generated timestamp prefix from a download filename."""
    parts = filename.split('_', 2)
    if len(parts) >= 3 and parts[0].isdigit() and parts[1].split('-', 1)[0].isdigit():
        return parts[2]
    return filename


def get_transcriber(engine: str = 'vosk', language: str = Config.DEFAULT_AUDIO_LANGUAGE):
    """
    Get a lazily initialized transcriber instance.

    Args:
        engine: 'vosk' or 'whisper'
        language: Audio language code ('ru', 'en', etc.)
    """
    if engine == 'whisper' and not WHISPER_AVAILABLE:
        raise RuntimeError("Whisper is not installed on this instance.")

    # Whisper selects a language at inference time. Vosk loads a model for each language.
    cache_key = (engine, Config.WHISPER_MODEL if engine == 'whisper' else language)
    cached_model = transcribers_cache.get(cache_key)
    if cached_model is not None:
        return cached_model
    with model_load_lock:
        if cache_key not in transcribers_cache:
            if engine == 'whisper':
                model = WhisperTranscriber(model_size=Config.WHISPER_MODEL, device='cpu', compute_type='int8')
            elif engine == 'vosk':
                model = VoskTranscriber(language=language)
            else:
                raise ValueError(f"Unsupported engine '{engine}'.")
            transcribers_cache[cache_key] = model
        return transcribers_cache[cache_key]


def get_refiner():
    """Get a lazily initialized text refiner instance."""
    global refiner
    with refiner_lock:
        if refiner is None:
            refiner = TextRefiner()
    return refiner


@app.route('/')
def index():
    """Render the main UI."""
    return render_template(
        'index.html',
        app_config=get_public_app_config(),
        asset_version=get_asset_version(),
    )


@app.after_request
def add_no_cache_headers(response):
    """Avoid stale HTML/JS/CSS during local development."""
    response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '0'
    return response


@dataclass(frozen=True)
class Upload:
    name: str
    path: Optional[Path]


def stage_uploads(files, directory: Path) -> list[Upload]:
    """Flask closes multipart streams after the view returns. Own the bytes before streaming."""
    uploads = []
    for file in files:
        if not file.filename:
            continue
        name = file.filename
        path = None
        if Config.allowed_file(name):
            extension = name.rsplit('.', 1)[1].lower()
            path = directory / f"{uuid.uuid4().hex}.{extension}"
            file.save(path)
        uploads.append(Upload(name, path))
    return uploads


def write_result(folder: Path, name: str, text: str) -> None:
    """Publish a complete file, including when a write fails partway through."""
    with TemporaryDirectory(dir=folder) as directory:
        temporary = Path(directory) / 'result.txt'
        temporary.write_text(text, encoding='utf-8')
        temporary.replace(folder / name)


def transcribe_upload(upload: Upload, engine: str, language: str) -> dict:
    """Process one recording. A failed edit still has a downloadable transcript."""
    result = {'filename': upload.name, 'engine': engine, 'language': language, 'status': 'error'}
    path = upload.path
    if path is None:
        extension = Path(upload.name).suffix.lower() or 'no extension'
        return {
            **result,
            'error_code': 'unsupported_format',
            'error': f'Unsupported file format ({extension}).',
            'error_details': {
                'extension': extension,
                'allowed_extensions': sorted(Config.ALLOWED_EXTENSIONS),
            },
        }

    if path.suffix == '.mp4' and is_video_without_audio(str(path)):
        return {
            **result,
            'error_code': 'no_audio_stream',
            'error': 'This file has no audio track. Choose a recording that includes audio.',
        }

    try:
        model = get_transcriber(engine=engine, language=language)
    except FileNotFoundError:
        return {
            **result,
            'error_code': 'model_missing',
            'error_details': {'language': language},
            'error': f'The speech recognition model for {language} is not installed.',
        }
    transcript = model.transcribe_file(str(path), language=language)
    if not transcript or not transcript.strip():
        return {
            **result,
            'error_code': 'transcription_failed',
            'error': 'No speech could be transcribed from this file.',
        }

    now = datetime.now(timezone.utc)
    # Preserve the familiar date/name layout while distinguishing identical concurrent uploads.
    identifier = f"{now:%Y%m%d_%H%M%S}-{path.stem}"
    names = build_result_filenames(identifier, upload.name)
    folder = Path(app.config['RESULTS_FOLDER'])
    try:
        write_result(folder, names['transcript_file'], transcript)
    except OSError as error:
        logger.warning("Could not save original transcript (%s)", type(error).__name__)
        return {
            **result,
            'error_code': 'transcript_storage_failed',
            'error': 'The server could not save the original transcript. Check the results folder.',
        }
    result.update(
        timestamp_iso=now.isoformat(timespec='seconds'),
        transcript_file=names['transcript_file'],
        transcript_display=names['transcript_display'],
    )
    try:
        edited = get_refiner().refine_transcript(transcript)
    except Exception as error:
        logger.warning("Refinement failed (%s)", type(error).__name__)
        return {
            **result,
            'status': 'partial',
            'error_code': 'refinement_failed',
            'error': 'Editing failed. The original transcript is ready to download.',
        }
    try:
        write_result(folder, names['refined_file'], edited)
    except OSError as error:
        logger.warning("Could not save edited text (%s)", type(error).__name__)
        return {
            **result,
            'status': 'partial',
            'error_code': 'refined_storage_failed',
            'error': 'The original transcript is saved. The server could not save the edited text.',
        }
    return {
        **result,
        'status': 'success',
        'refined_file': names['refined_file'],
        'refined_display': names['refined_display'],
    }


@app.post('/upload')
def upload_files():
    """Stage the multipart batch, then stream one result per file in selection order."""
    if 'files[]' not in request.files:
        return make_error_response('No files were uploaded.', 400, 'no_files_uploaded')
    files = request.files.getlist('files[]')
    if not any(file.filename for file in files):
        return make_error_response('No files were selected.', 400, 'no_files_selected')

    engine = request.form.get('engine', Config.DEFAULT_ENGINE)
    language = request.form.get('language', Config.DEFAULT_AUDIO_LANGUAGE)
    validation_error = validate_request_options(engine, language)
    if validation_error:
        return validation_error

    try:
        Config.init_app(app)
        directory = TemporaryDirectory(dir=app.config['UPLOAD_FOLDER'])
    except OSError:
        return make_error_response('Could not store uploaded files.', 500, 'upload_storage_failed')
    try:
        uploads = stage_uploads(files, Path(directory.name))
    except Exception:
        directory.cleanup()
        logger.exception("Could not stage upload batch")
        return make_error_response('Could not store uploaded files.', 500, 'upload_storage_failed')

    def generate():
        try:
            for file_index, upload in enumerate(uploads):
                try:
                    result = transcribe_upload(upload, engine, language)
                except Exception as error:
                    logger.warning("Transcription failed (%s)", type(error).__name__)
                    result = {
                        'filename': upload.name,
                        'engine': engine,
                        'language': language,
                        'status': 'error',
                        'error_code': 'audio_processing_failed',
                        'error': 'Could not process this recording.',
                    }
                yield format_sse_event({**result, 'file_index': file_index})
            yield format_sse_event({'done': True})
        finally:
            directory.cleanup()

    response = Response(generate(), mimetype='text/event-stream')
    # Also release staged files if the WSGI server closes an unstarted iterator.
    response.call_on_close(directory.cleanup)
    return response


def markdown_export(filepath: Path, display_name: str) -> bytes:
    """Keep paragraph and speaker breaks when exporting a saved transcript to Markdown."""

    def escape_text(text: str) -> str:
        return re.sub(r'([\\*_#\[\]~|`])', r'\\\1', escape(text, quote=False))

    title = re.sub(r'_(?:transcript|refined)$', '', Path(display_name).stem)
    body = escape_text(filepath.read_text(encoding='utf-8').rstrip('\n'))
    # Dialogue dashes and numbered utterances should keep their literal punctuation.
    body = re.sub(r'(?m)^( {0,3}(?:\d{1,9})?)([-+=.)])', r'\1\\\2', body)
    body = re.sub(r'(?<=[^\n])\n(?=[^\n])', '  \n', body)
    return f'# {escape_text(title)}\n\n{body}\n'.encode()


@app.get('/download/<path:filename>')
def download_file(filename):
    """Serve the saved TXT, an inline text preview, or a derived Markdown attachment."""
    mode = request.args.get('mode', 'download')
    if mode not in {'download', 'preview', 'markdown'}:
        return make_error_response('Unknown result format.', 400, 'unsupported_result_format')
    try:
        filepath = Path(resolve_download_path(filename))
        if not filepath.is_file() or (mode != 'download' and filepath.suffix.lower() != '.txt'):
            logger.warning("Requested file was not found: %s", filepath)
            return make_error_response('File not found.', 404, 'file_not_found')

        download_name = strip_timestamp_prefix(Path(filename).name)
        if mode == 'markdown':
            return send_file(
                BytesIO(markdown_export(filepath, download_name)),
                mimetype='text/markdown',
                as_attachment=True,
                download_name=str(Path(download_name).with_suffix('.md')),
            )
        if mode == 'preview':
            response = send_file(filepath, mimetype='text/plain', download_name=download_name)
            response.headers['X-Content-Type-Options'] = 'nosniff'
            return response
        return send_file(filepath, as_attachment=True, download_name=download_name)

    except PermissionError:
        logger.warning("Blocked an invalid download path request: %s", filename)
        return make_error_response('Invalid file path.', 403, 'invalid_download_path')
    except Exception as e:
        logger.error("Failed to download file '%s': %s", filename, e)
        return make_error_response('Could not download the result.', 500, 'download_failed')


@app.route('/health')
def health():
    """Return lightweight health and capability information for the UI."""
    return jsonify(
        {
            'status': 'ok' if Config.OPENAI_API_KEY else 'warning',
            'message': 'Application is running.',
            'openai_configured': bool(Config.OPENAI_API_KEY),
            'whisper_available': WHISPER_AVAILABLE,
            'cloud_refiner_provider': 'openai',
            'local_transcription': True,
            'supported_audio_languages': list(Config.SUPPORTED_AUDIO_LANGUAGES),
            'default_audio_language': Config.DEFAULT_AUDIO_LANGUAGE,
        }
    )


@app.errorhandler(413)
def request_entity_too_large(error):
    """Handle oversized upload attempts."""
    limit_mb = round(app.config['MAX_CONTENT_LENGTH'] / (1024 * 1024))
    return make_error_response(
        f'File is too large. Maximum size: {limit_mb} MB.',
        413,
        'file_too_large',
        {'max_size_mb': limit_mb},
    )


if __name__ == '__main__':
    Config.init_app(app)
    if not Config.OPENAI_API_KEY:
        logger.warning("OpenAI is not configured. Create a .env file and set OPENAI_API_KEY.")

    logger.info("Starting Flask application on %s:%s", Config.HOST, Config.PORT)
    app.run(debug=Config.DEBUG, host=Config.HOST, port=Config.PORT)
