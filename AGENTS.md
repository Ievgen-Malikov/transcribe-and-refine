# Working on Transcribe and Refine

These instructions apply throughout this repository. If a directory you change has its own `AGENTS.md`, apply its more specific guidance there. User setup is in [README.md](README.md) and [README.ru.md](README.ru.md).

## Find the owning code

| Change | Start here | Consumers to check |
| --- | --- | --- |
| Upload validation, limits or file types | `config.py`, `app.py` | File picker in `templates/index.html`, client validation and translated upload hint |
| Per-file processing or result downloads | `app.py` | Stream reader, Results and history in `static/js/index.js`; Flask and browser tests |
| Audio preparation, recognition or models | `audio_converter.py`, `transcribe.py`, `transcribe_whisper.py` | Optional engine detection, health response, model setup docs, audio tests |
| OpenAI editing | `openai_refiner.py` | Partial-result handling in `app.py`, credentials in `config.py`, Responses and Chat Completions tests |
| Interactions, layout or copy | `templates/index.html`, `static/css/index.css`, `static/js/index.js`, `static/i18n/` | Browser tests, keyboard interaction, narrow viewports, all translation catalogs |
| Setup or dependency changes | `requirements.txt`, `requirements-whisper.txt`, `requirements-test.txt`, `env.example` | Both READMEs, GitHub workflows, Python version floor and Vosk platform markers |

## Preserve the boundaries

- The browser sends multipart files in `files[]` to `POST /upload` with `engine` and `language`. Each streamed result carries a zero-based `file_index` within the batch. Use it to match results because multipart decoding can change filenames. A complete stream ends with `{"done": true}`. Request-level rejections use HTTP status codes and JSON.
- Stage uploads before returning the streaming response. Keep temporary files inside their request's working directory and ensure normal completion, errors and disconnects clean up owned files. Test same-name requests independently.
- Save the original transcript before cloud editing. For example, if editing the first of two files fails, return `partial` with a working original-text download and continue processing the second. An interrupted response has an uncertain outcome. Never automatically replay a paid edit. Preview and Markdown export read the saved TXT through `/download/<filename>`. Keep the default TXT attachment compatible with past results.
- Treat upload names and browser history as untrusted. Preserve useful Unicode display names while isolating filesystem paths. Downloads must resolve inside the configured results directory. Render user text as text.
- Keep the actual API key on the server. The health endpoint exposes configuration and engine availability. An available key or model setting does not establish that a provider request will succeed.
- The public workspace has no frontend build step. Keep the picker, drop area, downloads, stream handling and history compatible with existing users. User-facing changes need translated text and keyboard-accessible interactions.

## Verify changes

Use the [contributor guide](CONTRIBUTING.md#run-the-checks) for the Python checks. The [browser suite](tests/browser/README.md) covers interactions, streaming and downloads. Inspect layout changes at desktop and phone widths.

Use temporary upload and result directories, synthetic recordings and test doubles. CI and local tests must work without a real OpenAI key or speech model weights. Keep actual transcripts, recordings and private configuration out of fixtures, screenshots, logs and patches.
