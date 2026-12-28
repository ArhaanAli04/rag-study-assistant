<#
.SYNOPSIS
    Store the EVAL project's Gemini key once, so scripts\eval.ps1 can run evals without a prompt.

.DESCRIPTION
    The owner runs this once, in their own terminal (never Claude). The key is typed into a hidden
    prompt and saved encrypted with Windows DPAPI for the current user on this computer
    (%LOCALAPPDATA%\rag-study-assistant\eval-gemini-key.dpapi). The file can't be decrypted by
    another account or on another machine. It refuses .env's production key. Run it again to
    replace the key; delete the file to stop agent-run evals.
#>
$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
$KeyDir = Join-Path $env:LOCALAPPDATA 'rag-study-assistant'
$KeyFile = Join-Path $KeyDir 'eval-gemini-key.dpapi'

$secure = Read-Host 'EVAL Gemini key' -AsSecureString
if ($secure.Length -eq 0) { throw 'No key entered; nothing stored.' }

# The same rule as eval/retrieval/key_guard.py: evals never spend production's quota.
$envLine = Select-String -Path (Join-Path $RepoRoot '.env') -Pattern '^GEMINI_API_KEY=' | Select-Object -First 1
if ($envLine) {
    $production = ($envLine.Line -split '=', 2)[1].Trim().Trim('"').Trim("'")
    $typed = [System.Net.NetworkCredential]::new('', $secure).Password
    $same = $production -eq $typed
    Remove-Variable production, typed
    if ($same) { throw "That is .env's production key, not the eval key; nothing stored." }
}

New-Item -ItemType Directory -Force $KeyDir | Out-Null
ConvertFrom-SecureString $secure | Set-Content -Encoding ascii $KeyFile
Remove-Variable secure
Write-Host "Eval key stored, encrypted for $env:USERNAME on this computer."
