# Installs or updates paper_cut on Windows from the folder this file is in, adds icons for it, and
# opens it.
# It needs no administrator rights. Papers and settings in the .paper_cut folder are kept.
#
#   powershell -ExecutionPolicy ByPass -File install.ps1

function Install-PaperCut {
    $ErrorActionPreference = 'Stop'
    $env:UV_SYSTEM_CERTS = '1'  # trust what this computer trusts, for company networks
    $env:Path = "$HOME\.local\bin;$env:Path"
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Write-Host 'Installing uv, which paper_cut needs...'
        powershell -NoProfile -ExecutionPolicy ByPass -c 'irm https://astral.sh/uv/install.ps1 | iex'
        if ($LASTEXITCODE) { throw 'uv could not be installed.' }
    }
    # A running copy closes first, because Windows cannot replace a program that is in use.
    try {
        Invoke-RestMethod -Method Post -TimeoutSec 5 http://127.0.0.1:8321/api/quit | Out-Null
        Start-Sleep -Seconds 5
    } catch { }
    Write-Host 'Installing paper_cut...'
    uv tool install --quiet --force --reinstall --python 3.12 $PSScriptRoot
    if ($LASTEXITCODE) { throw 'paper_cut could not be installed.' }
    $bin = uv tool dir --bin
    & "$bin\paper-cut.exe" --add-icon
    if ($LASTEXITCODE) { throw 'The icon could not be added.' }
    if (-not $env:PAPER_CUT_NO_START) {
        Start-Process "$bin\paper-cut-window.exe"
        Write-Host 'paper_cut opens in your browser. The first start can take a minute.'
    }
}

Install-PaperCut
