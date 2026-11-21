param(
    [string]$AegisRoot = 'D:\NASA - P11'
)
$ErrorActionPreference = 'Stop'
$appDir = $PSScriptRoot
$outDir = Join-Path $AegisRoot 'out'
$dest = Join-Path $appDir 'data\engine'
New-Item -ItemType Directory -Force -Path $dest | Out-Null
$links = @(
    @{ Source = (Join-Path $outDir 'sites.json'); Name = 'sites.json'; Directory = $false },
    @{ Source = (Join-Path $outDir 'web\terrain'); Name = 'terrain'; Directory = $true },
    @{ Source = (Join-Path $outDir 'web\zones\jezero'); Name = 'jezero'; Directory = $true },
    @{ Source = (Join-Path $outDir 'web\zones\gale'); Name = 'gale'; Directory = $true },
    @{ Source = (Join-Path $outDir 'web\ml'); Name = 'ml'; Directory = $true },
    @{ Source = (Join-Path $outDir 'expert_likeness.json'); Name = 'expert_likeness.json'; Directory = $false },
    @{ Source = (Join-Path $outDir 'conditions.json'); Name = 'conditions.json'; Directory = $false }
)
foreach ($entry in $links) {
    if (-not (Test-Path -LiteralPath $entry.Source)) { throw "Missing engine output: $($entry.Source)" }
    $target = Join-Path $dest $entry.Name
    if (Test-Path -LiteralPath $target) { Remove-Item -LiteralPath $target -Force -Recurse }
    if ($entry.Directory) {
        New-Item -ItemType Junction -Path $target -Target $entry.Source | Out-Null
        $kind = 'junction'
    } else {
        # File symlinks need admin or Developer Mode on Windows; fall back to a hard link (same volume only).
        # A hard link goes stale if the engine replaces the file, so re-run this script after an engine run.
        try {
            New-Item -ItemType SymbolicLink -Path $target -Target $entry.Source -ErrorAction Stop | Out-Null
            $kind = 'symlink'
        } catch {
            New-Item -ItemType HardLink -Path $target -Target $entry.Source | Out-Null
            $kind = 'hard link (re-run after engine runs)'
        }
    }
    Write-Host "Linked $($entry.Name) -> $($entry.Source) [$kind]"
}
