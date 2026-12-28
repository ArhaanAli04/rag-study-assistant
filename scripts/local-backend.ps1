<#
.SYNOPSIS
    Start the venv backend for a local live check on the stored EVAL Gemini key, web search off.

.DESCRIPTION
    For Claude's own live checks (Day 28, owner decision): never .env's production key, which a live
    check must not spend. Decrypts the key stored by scripts\eval-key-store.ps1 into this process only,
    sets WEB_SEARCH_ENABLED=false, refuses the key if it equals .env's GEMINI_API_KEY, then runs uvicorn
    from backend\ until stopped. Everything else (local rag database, Redis, Langfuse rag-dev) comes from
    .env as usual, so `docker compose up -d postgres redis` must be running. Run it in the background
    and stop it at the end of the check; the variables die with the process.

.EXAMPLE
    .\scripts\local-backend.ps1              # http://localhost:8001
    .\scripts\local-backend.ps1 -Port 8002
#>
param(
    [ValidateRange(1024, 65535)]
    [int] $Port = 8001
)

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $RepoRoot 'venv\Scripts\python.exe'
. (Join-Path $PSScriptRoot '_eval_key.ps1')

$code = 1
Push-Location (Join-Path $RepoRoot 'backend')
try {
    Set-EvalGeminiKey
    $production = Get-DotenvValue -RepoRoot $RepoRoot -Name 'GEMINI_API_KEY'
    $same = $production -eq $env:GEMINI_API_KEY
    Remove-Variable production
    if ($same) { throw "The stored key equals .env's production key; refusing to start." }
    $env:WEB_SEARCH_ENABLED = 'false'
    $ErrorActionPreference = 'Continue'
    & $Python -m uvicorn app.main:app --port $Port
    $code = $LASTEXITCODE
}
finally {
    Remove-Item Env:GEMINI_API_KEY, Env:WEB_SEARCH_ENABLED -ErrorAction SilentlyContinue
    Pop-Location
}
exit $code
