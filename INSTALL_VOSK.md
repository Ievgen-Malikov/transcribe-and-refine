# Installing a Vosk model

Install a model for the language spoken in your recording. The interface language can be set independently. For a first English recording, the [small US English model](https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip) is about 40 MB.

## Install on any operating system

1. Select a model from the [official Vosk catalog](https://alphacephei.com/vosk/models) and extract its ZIP file.
2. Open the included `vosk-model/` directory next to `app.py`.
3. Move the extracted model folder underneath `vosk-model` and rename it to the language code. For English, the folder that contains `am/` and `conf/` becomes `vosk-model/en/`.
4. Check that `vosk-model/en/am/final.mdl` exists for the small English model. Start the app, select **Vosk** and the corresponding spoken language. Restart the server after replacing a loaded model.

## Windows helper

From PowerShell in the project folder, run the helper to install the small English model.

```powershell
.\download_vosk_model.ps1
```

For a Ukrainian recording, use `.\download_vosk_model.ps1 uk small` for the [133 MB small model](https://alphacephei.com/vosk/models/vosk-model-small-uk-v3-small.zip) or `.\download_vosk_model.ps1 uk full` for the [343 MB full model](https://alphacephei.com/vosk/models/vosk-model-uk-v3.zip). Both install into `vosk-model/uk/`.

The script supports `small` and `full` for `en`, `ru` and `uk`, and `full` for `de`, `es`, `fr` and `zh`. If PowerShell restricts local scripts, follow the manual steps above. When reinstalling, the helper requests confirmation before replacing the existing language directory.

See [model directories](VOSK_MODELS_STRUCTURE.md) for folder examples and legacy layouts. Return to the [English](README.md) or [Russian](README.ru.md) quick start to configure the API key and launch the app.
