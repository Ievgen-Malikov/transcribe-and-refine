# Transcribe and Refine

Transcribe a recording locally and edit the transcript with OpenAI. Open either version in your browser or download it as TXT or Markdown. The interface and speech recognition support English, Chinese, French, German, Russian, Spanish and Ukrainian.

[Инструкция на русском](README.ru.md) · [Contributing](CONTRIBUTING.md) · [Guide for coding agents](AGENTS.md)

![Transcription workspace with queued recordings, language and engine settings, and actions for both versions of a completed transcript.](docs/workspace.png)

## First run with an English recording

Download the repository with **Code → Download ZIP** on GitHub and extract it, or clone it with Git. Open a terminal in the extracted project folder containing `app.py`. Run the commands below from that folder.

### 1. Install Python and FFmpeg

Use Python 3.10 or later. Python 3.12 is a suitable choice for the steps below. Install FFmpeg, which includes the `ffprobe` utility the app uses to inspect recordings.

| Platform | Install FFmpeg |
| --- | --- |
| macOS with Homebrew | `brew install ffmpeg` |
| Debian / Ubuntu | `sudo apt update`, then `sudo apt install ffmpeg` |
| Windows | Download a Windows build linked from the [FFmpeg download page](https://ffmpeg.org/download.html). Extract it, add its `bin` folder to your user `Path`, and open a new terminal. |

Run `ffmpeg -version` and `ffprobe -version`. Both commands should print a version.

### 2. Set up the app

**macOS / Linux**

```sh
python3 -m venv venv
source venv/bin/activate
python -m pip install -r requirements.txt
```

**Windows PowerShell**

```powershell
py -3 -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

For Whisper, use `requirements-whisper.txt` in place of `requirements.txt` in the same command. It installs the application and the Whisper engine together.

The Windows examples call the interpreter inside `venv` directly, so activation is optional. The app needs no JavaScript build step.

### 3. Install one speech model

For a first English recording, use **Vosk** and the [small English model (about 40 MB)](https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip).

- **macOS / Linux** — extract the ZIP. Move the extracted `vosk-model-small-en-us-0.15` folder into the included `vosk-model/` directory and rename that folder to `en`.
- **Windows PowerShell** — run `.\download_vosk_model.ps1 en small` from the project folder, or follow the same extraction steps.

Check that `vosk-model/en/am/final.mdl` exists. The language folder should contain the model files directly. The app loads that model when you choose **English** as the spoken language. See the [Vosk installation guide](INSTALL_VOSK.md) for other languages or a larger model.

**Optional Whisper engine.** If you installed `requirements-whisper.txt`, skip the Vosk download. Whisper downloads its own multilingual `base` model on first use and reuses the local cache. If you add Whisper to a running installation, restart the server and refresh the browser to enable the selector.

### 4. Add your OpenAI API key

For the first run, copy the template to a file named exactly `.env` beside `app.py`. If you have already created `.env`, edit the existing file.

| macOS / Linux | Windows PowerShell |
| --- | --- |
| `cp env.example .env` | `Copy-Item env.example .env` |

Open `.env` in a text editor and paste your own key immediately after `OPENAI_API_KEY=`. You can create a key on the [OpenAI API keys page](https://platform.openai.com/api-keys). The web workflow requires a key with API access and billing for the selected model.

```dotenv
OPENAI_API_KEY=
OPENAI_MODEL=gpt-4o
```

The default editing model is `gpt-4o`. To use another model available to your API project, change `OPENAI_MODEL`, for example to `gpt-6.1-terra`. The app sends recognized **text** to OpenAI for editing. The recording stays on the computer running the app. Keep your key, recordings and results out of Git and public issue reports.

### 5. Start the app and transcribe

In PyCharm, open the repository folder and select the `venv` created in step 2 as the project interpreter. Choose **Transcribe and Refine** in the run widget and click **Run ▶**. The app reads the same local `.env` used by the terminal command below. If the server is already running in a terminal, stop it with **Ctrl+C** before starting it in PyCharm.

| macOS / Linux (environment active) | Windows PowerShell |
| --- | --- |
| `python app.py` | `.\venv\Scripts\python.exe app.py` |

Open [the local workspace](http://127.0.0.1:5000). The interface opens in English on the first visit. Use the language menu in the top right to change it. The browser remembers your choice for this site.

Choose a recording and set **Spoken language** to the language you hear. It defaults to English independently of the interface. For Ukrainian audio, choose **Ukrainian** and use multilingual Whisper or install a Ukrainian Vosk model in `vosk-model/uk/`. Select your installed engine and click **Transcribe**. Leave the tab open while the batch runs.

In **Results**, find **Original transcript** or **Edited text**. Choose **Open** to read that version in a new tab, **TXT** for plain text, or **MD** for Markdown.

To stop the server, press **Ctrl+C** in its terminal. After editing `.env`, restart the server with the same command and refresh the browser. On subsequent runs, you can start it directly with `venv/bin/python app.py` on macOS / Linux or `.\venv\Scripts\python.exe app.py` on Windows.

## Files and results

Markdown downloads include the recording title and preserve paragraph and speaker breaks. They are generated from the saved TXT when you click **MD**. These actions also work for results already in browser history while the corresponding TXT exists on the server.

- Supported inputs include MP3, WAV, OGG, OPUS, OGA, M4A and MP4 with an audio track. The default limit is 100 MiB **per upload request**, including multipart overhead. Split large batches across requests.
- Uploaded files are staged under `uploads/` for processing. Each original transcript is saved under `results/` before the OpenAI call. A completed edit produces a second file. Both outputs are UTF-8 text.
- The browser stores a recent results list. Clearing that list leaves the text files on disk. A different browser profile can open the files directly from `results/`.
- The server binds to `127.0.0.1` by default. Use it locally for personal recordings. The included Flask server has no accounts or per-user access controls.
- Directory paths, upload size, port, default languages and model settings are documented in the [environment template](env.example).

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Transcribe is disabled | Choose a supported file, check the request size and read the service status. After adding a key, restart the server, refresh the page and choose the file again. The status detects a configured key; the provider checks it on use. |
| Vosk cannot load a model | Check the **spoken language** and confirm that `am/` and `conf/` sit directly inside `vosk-model/<language>/`. |
| MP4 has no audio track | Choose or export a version that includes sound. Changing the filename extension cannot add audio. |
| Editing failed after transcription | Download **Original transcript** from Results. Check the API key, billing, model access and network. To edit only the saved text later, run `python openai_refiner.py "path/to/transcript.txt"` in the environment. This makes a new API call. |
| Connection interrupted | Check Results and the `results/` folder before resubmitting. Work already completed may still be available. |
| Port 5000 is in use | Set `FLASK_PORT=5001` in `.env`, restart, and open the address printed in the terminal. |

## Development and license

Start with [CONTRIBUTING.md](CONTRIBUTING.md) for Python and browser checks. The code is distributed under the [MIT license](LICENSE).

If you publish a project based on this one, a link to [Transcribe and Refine](https://github.com/Ievgen-Malikov/transcribe-and-refine) in your README or About page is appreciated.
