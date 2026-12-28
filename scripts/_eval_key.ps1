# Dot-sourced by scripts\eval.ps1 and scripts\local-backend.ps1: the one place the stored EVAL Gemini
# key (scripts\eval-key-store.ps1) is decrypted. It goes into this process's environment only; callers
# remove it in their `finally`.

function Set-EvalGeminiKey {
    $keyFile = Join-Path $env:LOCALAPPDATA 'rag-study-assistant\eval-gemini-key.dpapi'
    if (-not (Test-Path $keyFile)) {
        throw 'No stored eval key. The owner runs .\scripts\eval-key-store.ps1 once, in their own terminal.'
    }
    $secure = Get-Content $keyFile | ConvertTo-SecureString
    $env:GEMINI_API_KEY = [System.Net.NetworkCredential]::new('', $secure).Password
}

function Get-DotenvValue {
    param([Parameter(Mandatory = $true)] [string] $RepoRoot, [Parameter(Mandatory = $true)] [string] $Name)
    $line = Select-String -Path (Join-Path $RepoRoot '.env') -Pattern "^$Name=" | Select-Object -First 1
    if (-not $line) { throw "$Name is not set in .env." }
    return ($line.Line -split '=', 2)[1].Trim().Trim('"').Trim("'")
}
