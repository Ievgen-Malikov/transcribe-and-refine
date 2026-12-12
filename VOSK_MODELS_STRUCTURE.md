# Vosk model directories

Run the app from the project folder so relative model paths resolve beside `app.py`. Each language has a separate directory. For example:

```text
vosk-model/
  en/
    am/
      final.mdl
    conf/
    graph/
  ru/
    am/
    conf/
    graph/
```

A model archive may contain extra directories such as `ivector/`. Keep the archive contents together. Placing another versioned directory between `en/` and `am/` prevents Vosk from finding the English model.

| Spoken language | Directory |
| --- | --- |
| English | `vosk-model/en/` |
| German | `vosk-model/de/` |
| Spanish | `vosk-model/es/` |
| French | `vosk-model/fr/` |
| Russian | `vosk-model/ru/` |
| Ukrainian | `vosk-model/uk/` |
| Chinese | `vosk-model/zh/` |

The recognizer checks the language-specific directory first. Older installations can use `vosk-model-<language>/`, `vosk-model-small-<language>/` or a single flat `vosk-model/` containing acoustic weights at `am/final.mdl` or `final.mdl`. Use the table layout for several languages.

See [Installing a Vosk model](INSTALL_VOSK.md) for downloads and setup. These folders are ignored by Git.
