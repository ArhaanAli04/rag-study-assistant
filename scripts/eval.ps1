<#
.SYNOPSIS
    Run one eval module with the stored EVAL Gemini key, so Claude can run evals without seeing it.

.DESCRIPTION
    Decrypts the key stored by scripts\eval-key-store.ps1 into this process only, builds
    EVAL_DATABASE_URL (local rag_eval) from .env's RAG_APP_PASSWORD, runs
    `python -m eval.<module> <args>` from backend\ in the venv, and removes both variables at the
    end. Only eval modules are allowed. Nothing but the eval's own output is printed; the evals'
    key guard still refuses .env's production key.

.EXAMPLE
    .\scripts\eval.ps1 retrieval --config rerank_20 --limit 3 --label smoke
    .\scripts\eval.ps1 golden run --config rerank_20 --label screening
    .\scripts\eval.ps1 gate
#>
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet('retrieval', 'generation', 'golden', 'gate', 'cache_threshold', 'confidence_fit', 'turn_timing')]
    [string] $Module,

    [Parameter(Position = 1, ValueFromRemainingArguments = $true)]
    [string[]] $Rest = @()
)

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $RepoRoot 'venv\Scripts\python.exe'
. (Join-Path $PSScriptRoot '_eval_key.ps1')

$code = 1
Push-Location (Join-Path $RepoRoot 'backend')
try {
    $pw = Get-DotenvValue -RepoRoot $RepoRoot -Name 'RAG_APP_PASSWORD'
    $env:EVAL_DATABASE_URL = "postgresql+psycopg://rag_app:${pw}@localhost:5433/rag_eval"
    Remove-Variable pw
    Set-EvalGeminiKey
    # Python logs to stderr; under 'Stop', Windows PowerShell 5.1 would turn that into a terminating
    # error when output is captured. Success is judged by the exit code instead.
    $ErrorActionPreference = 'Continue'
    & $Python -m "eval.$Module" @Rest
    $code = $LASTEXITCODE
}
finally {
    Remove-Item Env:GEMINI_API_KEY, Env:EVAL_DATABASE_URL -ErrorAction SilentlyContinue
    Pop-Location
}
exit $code
