"""Serve the real app against synthetic recordings in a disposable directory."""

import logging
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from flask import request

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


class FixtureRecognizer:
    def transcribe_file(self, path, language):
        marker = "fixture recording: "
        recording = Path(path).read_text(encoding="utf-8")
        if not recording.startswith(marker):
            raise ValueError("Expected a synthetic test recording")
        return recording.removeprefix(marker)


class FixtureEditor:
    def refine_transcript(self, text):
        if text == "editing unavailable":
            raise ConnectionError("Fixture editing service is unavailable")
        return text.capitalize() + "."


def serve(directory):
    os.environ.update(
        OPENAI_API_KEY="fixture-key",
        FLASK_SECRET_KEY="fixture-secret",
        UPLOAD_FOLDER=str(directory / "uploads"),
        RESULTS_FOLDER=str(directory / "results"),
        MAX_CONTENT_LENGTH=str(1024 * 1024),
        DEFAULT_AUDIO_LANGUAGE="en",
        DEFAULT_UI_LANGUAGE="en",
        DEFAULT_ENGINE="vosk",
    )
    # The public project can be checked out next to a real .env.
    with patch("dotenv.load_dotenv", return_value=False):
        import app as application

    logging.getLogger("werkzeug").setLevel(logging.ERROR)

    @application.app.after_request
    def simulate_lost_stream(response):
        if request.path == "/upload" and request.headers.get("X-Fixture-Stream") == "first-only":
            # Simulate EOF after the first event, before the protocol's "done".
            original = iter(response.response)

            def first_event():
                try:
                    yield next(original)
                finally:
                    original.close()

            response.response = first_event()
        return response

    with (
        patch.object(application, "WHISPER_AVAILABLE", True),
        patch.object(application, "get_transcriber", return_value=FixtureRecognizer()),
        patch.object(application, "get_refiner", return_value=FixtureEditor()),
    ):
        application.app.run(
            host="127.0.0.1",
            port=int(os.environ["BROWSER_TEST_PORT"]),
            load_dotenv=False,
            debug=False,
            use_reloader=False,
        )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="transcribe-browser-") as temp_directory:
        serve(Path(temp_directory))
