# Contributing

See the [English](README.md) or [Russian](README.ru.md) instructions to run the application. For changes to the code, [AGENTS.md](AGENTS.md) maps the subsystems, data flow and expected error handling.

## Set up for development

Use Python 3.10 or later with an isolated virtual environment. Install FFmpeg and confirm that both `ffmpeg -version` and `ffprobe -version` succeed. From the repository root, with the environment activated, run:

```sh
python -m pip install -r requirements-test.txt
```

The test requirements include the runtime dependencies. The tests work without a real API key or installed Vosk or Whisper weights. Use synthetic recordings, test doubles and temporary directories so the suite can run offline after setup.

## Run the checks

```sh
python -m ruff check .
python -m ruff format --check .
python -m coverage run -m unittest discover -s tests
python -m coverage report
```

The report includes branches and missing lines defined by [.coveragerc](.coveragerc). To exercise a focused area while developing, use a discovery pattern such as `python -m unittest discover -s tests -p test_audio_pipeline.py`.

Run the [Playwright browser tests](tests/browser/README.md) when changing the workspace or the Flask routes it uses. That guide covers Node.js, Chromium installation, test selectors and the isolated fixture server. The [Python workflow](.github/workflows/ci.yml) and [browser workflow](.github/workflows/browser.yml) contain the automated commands.

For a Whisper change, install `requirements-whisper.txt` into the test environment before running the suite. CI imports the engine explicitly and exercises its native audio decoder.

For a change to the Windows Vosk installer, run `./tests/powershell/test-vosk-installer.ps1` in PowerShell. It builds small test archives in a temporary folder and checks failed and interrupted replacements. The [installer workflow](.github/workflows/vosk-installer.yml) runs the same test on Windows.

## Submit a change

Describe the problem, the user-visible result and the checks you ran. Include a screenshot from a synthetic session for visual changes. Keep the two setup guides and [env.example](env.example) current when a dependency, environment variable or first-run step changes. Update every catalog in [static/i18n/](static/i18n/) when changing user-facing copy. Preserve the placeholders used in each translated message.

Use the project’s [MIT license](LICENSE). Keep API keys, `.env`, local models, uploads and generated transcripts out of commits and public issues.
