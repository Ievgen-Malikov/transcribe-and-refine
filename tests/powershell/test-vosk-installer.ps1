# Exercise the real installer and ZIP extraction without connecting to the model host.
$ErrorActionPreference = 'Stop'
$source = Join-Path $PSScriptRoot '../../download_vosk_model.ps1'
$project = [IO.Directory]::CreateDirectory((Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid()))).FullName
$installer = Join-Path $project 'download_vosk_model.ps1'
$models = Join-Path $project 'vosk-model'
$englishWeights = Join-Path $models 'en/am/final.mdl'
$answer = 'y'
$download = 'ok'
$nested = $false

function Assert-True($Condition, $Message) {
    if (-not $Condition) { throw $Message }
}

function Read-Host($Prompt) { return $answer }

function Invoke-WebRequest($Uri, $OutFile, [switch]$UseBasicParsing) {
    if ($download -eq 'network error') { throw 'Simulated loss of connection' }
    if ($download -eq 'bad zip') {
        [IO.File]::WriteAllText($OutFile, 'incomplete download')
        return
    }
    $name = [IO.Path]::GetFileNameWithoutExtension(([uri]$Uri).AbsolutePath)
    $fixtures = Join-Path $project 'archives'
    $weights = Join-Path $fixtures "$name/am/final.mdl"
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($weights))
    if ($download -eq 'missing weights') {
        [IO.File]::WriteAllText((Join-Path $fixtures "$name/README"), 'incomplete model')
    } else {
        [IO.File]::WriteAllText($weights, $name)
        if ($download -ne 'missing config') {
            [void][IO.Directory]::CreateDirectory((Join-Path $fixtures "$name/conf"))
            [IO.File]::WriteAllText((Join-Path $fixtures "$name/conf/model.conf"), 'fixture')
        }
    }
    Compress-Archive -Path (Join-Path $fixtures $name) -DestinationPath $OutFile -Force
    if ($nested -and $name -like '*en-us*') {
        $nested = $false
        Expect-Failure { & $installer en small }
        & $installer ru small
    }
}

function Expect-Failure([scriptblock]$Action) {
    try {
        $global:LASTEXITCODE = 0
        & $Action
        if ($LASTEXITCODE) { return }
    } catch { return }
    throw 'Installer unexpectedly succeeded'
}

Push-Location $project
try {
    Copy-Item -LiteralPath $source -Destination $installer
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($englishWeights))
    [IO.File]::WriteAllText($englishWeights, 'original')
    foreach ($download in @('network error', 'bad zip', 'missing weights', 'missing config')) {
        Expect-Failure { & $installer en small }
        Assert-True ((Test-Path -LiteralPath $englishWeights) -and
            [IO.File]::ReadAllText($englishWeights) -eq 'original') "Reinstall lost the original model after $download"
    }
    $answer = 'n'
    # Interrupt the two directory renames at the only point where the target is absent.
    [IO.Directory]::Move((Join-Path $models 'en'), (Join-Path $models '.en.previous'))
    & $installer en small
    Assert-True ([IO.File]::ReadAllText($englishWeights) -eq 'original') 'An interrupted swap must recover on the next run'

    $answer = 'y'
    $download = 'ok'
    $nested = $true
    & $installer
    Assert-True ([IO.File]::ReadAllText($englishWeights) -eq 'vosk-model-small-en-us-0.15') 'English model mismatch'
    Assert-True ([IO.File]::ReadAllText((Join-Path $models 'ru/am/final.mdl')) -eq 'vosk-model-small-ru-0.22') 'Russian model mismatch'
    $ukrainianWeights = Join-Path $models 'uk/am/final.mdl'
    & $installer uk
    Assert-True ([IO.File]::ReadAllText($ukrainianWeights) -eq 'vosk-model-small-uk-v3-small') 'Small Ukrainian model mismatch'
    & $installer uk full
    Assert-True ([IO.File]::ReadAllText($ukrainianWeights) -eq 'vosk-model-uk-v3') 'Full Ukrainian model mismatch'
    Assert-True (@(Get-ChildItem -LiteralPath $models -Force).Count -eq 3) 'Installer files were left behind'
    Expect-Failure { & $installer en typo }
} finally {
    Pop-Location
    Remove-Item -LiteralPath $project -Recurse -Force
}
