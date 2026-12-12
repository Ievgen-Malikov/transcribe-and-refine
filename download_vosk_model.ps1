# Vosk model download helper
# Usage: .\download_vosk_model.ps1 [language] [small|full]
# Example: .\download_vosk_model.ps1 en small

param(
    [string]$Language = "en",
    [ValidateSet('small', 'full')]
    [string]$ModelSize = "small"
)

$ErrorActionPreference = 'Stop'
$Language = $Language.ToLowerInvariant()

Write-Host "=== Vosk Model Installation ===" -ForegroundColor Cyan
Write-Host "Language: $Language" -ForegroundColor Cyan

# Supported model catalog
$Models = [ordered]@{
    "en_small" = @{
        Name = "vosk-model-small-en-us-0.15"
        Url = "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip"
        Size = "40 MB"
    }
    "en_full" = @{
        Name = "vosk-model-en-us-0.22"
        Url = "https://alphacephei.com/vosk/models/vosk-model-en-us-0.22.zip"
        Size = "1.8 GB"
    }
    "de_full" = @{
        Name = "vosk-model-de-0.21"
        Url = "https://alphacephei.com/vosk/models/vosk-model-de-0.21.zip"
        Size = "1.8 GB"
    }
    "es_full" = @{
        Name = "vosk-model-es-0.42"
        Url = "https://alphacephei.com/vosk/models/vosk-model-es-0.42.zip"
        Size = "1.4 GB"
    }
    "fr_full" = @{
        Name = "vosk-model-fr-0.22"
        Url = "https://alphacephei.com/vosk/models/vosk-model-fr-0.22.zip"
        Size = "1.4 GB"
    }
    "ru_small" = @{
        Name = "vosk-model-small-ru-0.22"
        Url = "https://alphacephei.com/vosk/models/vosk-model-small-ru-0.22.zip"
        Size = "45 MB"
    }
    "ru_full" = @{
        Name = "vosk-model-ru-0.42"
        Url = "https://alphacephei.com/vosk/models/vosk-model-ru-0.42.zip"
        Size = "1.8 GB"
    }
    "uk_small" = @{
        Name = "vosk-model-small-uk-v3-small"
        Url = "https://alphacephei.com/vosk/models/vosk-model-small-uk-v3-small.zip"
        Size = "133 MB"
    }
    "uk_full" = @{
        Name = "vosk-model-uk-v3"
        Url = "https://alphacephei.com/vosk/models/vosk-model-uk-v3.zip"
        Size = "343 MB"
    }
    "zh_full" = @{
        Name = "vosk-model-cn-0.22"
        Url = "https://alphacephei.com/vosk/models/vosk-model-cn-0.22.zip"
        Size = "1.3 GB"
    }
}

$ModelInfo = $Models["${Language}_$ModelSize"]
if (-not $ModelInfo) { throw "Unknown model. Supported: $($Models.Keys -join ', ')." }

$ModelsRoot = Join-Path $PSScriptRoot 'vosk-model'
[void][IO.Directory]::CreateDirectory($ModelsRoot)
$Target = Join-Path $ModelsRoot $Language
$Staging = Join-Path $ModelsRoot ".$Language.install"
$Previous = Join-Path $ModelsRoot ".$Language.previous"

function Test-ModelLayout($Directory) {
    # Vosk identifies these published models by the acoustic weights and model config.
    foreach ($name in @('am/final.mdl', 'conf/model.conf')) {
        $file = Get-Item -LiteralPath (Join-Path $Directory $name) -ErrorAction SilentlyContinue
        if (-not ($file -is [IO.FileInfo]) -or $file.Length -eq 0) { return $false }
    }
    return $true
}

# Each language owns its staged archive and swap. Closing the handle releases the lock
# even if the process exits while downloading or publishing a model.
try {
    $Lock = [IO.FileStream]::new(
        "$Staging.lock", [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite,
        [IO.FileShare]::None, 4096, [IO.FileOptions]::DeleteOnClose
    )
} catch [IO.IOException] {
    throw "Could not lock the $Language installation. Another installer may be running. $_"
}

try {
    if ([IO.Directory]::Exists($Previous)) {
        if (-not [IO.Directory]::Exists($Target)) {
            [IO.Directory]::Move($Previous, $Target)
        } elseif (Test-ModelLayout $Target) {
            # The last run published the replacement before it stopped.
            [IO.Directory]::Delete($Previous, $true)
        } else {
            throw "Check the model at $Target before removing its backup at $Previous."
        }
    }
    if ([IO.Directory]::Exists($Staging)) { [IO.Directory]::Delete($Staging, $true) }
    $Replacing = [IO.Directory]::Exists($Target)
    if ($Replacing -and (Read-Host "Replace the existing $Language model? (y/n)") -ne 'y') {
        Write-Host 'Installation cancelled'
        return
    }

    [void][IO.Directory]::CreateDirectory($Staging)
    $ZipFile = Join-Path $Staging 'download.zip'
    Write-Host "Downloading $($ModelInfo.Name) ($($ModelInfo.Size))..."
    Invoke-WebRequest -UseBasicParsing -Uri $ModelInfo.Url -OutFile $ZipFile
    Expand-Archive -LiteralPath $ZipFile -DestinationPath $Staging
    $Candidate = Join-Path $Staging $ModelInfo.Name
    if (-not (Test-ModelLayout $Candidate)) {
        throw "The archive does not contain the expected model files for $($ModelInfo.Name)."
    }

    if ($Replacing) { [IO.Directory]::Move($Target, $Previous) }
    try {
        [IO.Directory]::Move($Candidate, $Target)
    } catch {
        if ($Replacing) { [IO.Directory]::Move($Previous, $Target) }
        throw
    }
    if ($Replacing) { [IO.Directory]::Delete($Previous, $true) }
    Write-Host "Model installed in $Target"
} finally {
    try {
        if ([IO.Directory]::Exists($Staging)) { [IO.Directory]::Delete($Staging, $true) }
    } finally {
        $Lock.Dispose()
    }
}
