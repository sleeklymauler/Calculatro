# Installs the Calculatro Lovely mod into %AppData%\Balatro\Mods.
# The mod starts the Python app with the game (the venv's pythonw.exe, named in
# the mod's launch.txt) unless -NoAutoStart is given.
#
# Balatro is looked for in all of Steam's libraries, only to check that Lovely is
# installed. -GameDir gives its folder instead.
#
# Runs on Windows PowerShell 5.1 and PowerShell 7.
param(
    [string]$GameDir,
    [switch]$NoAutoStart
)
$ErrorActionPreference = "Stop"

$src = Join-Path $PSScriptRoot "..\mod\Calculatro"
$modsDir = Join-Path $env:APPDATA "Balatro\Mods"
$dest = Join-Path $modsDir "Calculatro"

# The folder of Balatro.exe in Steam's libraries, or nothing if it isn't in any.
function Find-Balatro {
    $steam = (Get-ItemProperty "HKCU:\Software\Valve\Steam" -ErrorAction SilentlyContinue).SteamPath
    if (-not $steam) { $steam = "C:\Program Files (x86)\Steam" }
    $libraries = @($steam)
    $vdf = [System.IO.Path]::Combine($steam, "steamapps\libraryfolders.vdf")
    if (Test-Path -LiteralPath $vdf) {
        # Lines like: "path"  "D:\\SteamLibrary", with backslashes doubled.
        $libraries += Get-Content -LiteralPath $vdf -Encoding UTF8 |
            Where-Object { $_ -match '^\s*"path"\s+"(.+)"\s*$' } |
            ForEach-Object { $Matches[1].Replace("\\", "\") }
    }
    foreach ($library in $libraries) {
        # Not Join-Path, which fails on a drive that isn't connected.
        $dir = [System.IO.Path]::Combine($library, "steamapps\common\Balatro")
        if (Test-Path -LiteralPath ([System.IO.Path]::Combine($dir, "Balatro.exe"))) { return $dir }
    }
}

if (-not $GameDir) { $GameDir = Find-Balatro }

# Newer Lovely releases ship winmm.dll; older ones shipped version.dll.
$lovely = @("winmm.dll", "version.dll") |
    Where-Object { $GameDir -and (Test-Path -LiteralPath (Join-Path $GameDir $_)) }
if (-not $GameDir) {
    Write-Warning "Balatro not found in Steam's libraries, so Lovely wasn't checked for. Pass its folder with -GameDir."
} elseif (-not $lovely) {
    Write-Warning "Lovely injector not found in $GameDir (expected winmm.dll or version.dll)."
    Write-Warning "Download it from https://github.com/ethangreen-dev/lovely-injector/releases and place the DLL next to Balatro.exe."
}

New-Item -ItemType Directory -Force $modsDir | Out-Null
if (Test-Path $dest) { Remove-Item -Recurse -Force $dest }
Copy-Item -Recurse $src $dest
Write-Host "Installed Calculatro mod to $dest"

if (-not $NoAutoStart) {
    $pythonw = Join-Path $PSScriptRoot "..\.venv\Scripts\pythonw.exe"
    if (Test-Path $pythonw) {
        $pythonw = (Resolve-Path $pythonw).Path
        # UTF-8 without a BOM, which 5.1's Set-Content can't write (its utf8 adds one).
        [System.IO.File]::WriteAllText((Join-Path $dest "launch.txt"), $pythonw, (New-Object System.Text.UTF8Encoding $false))
        Write-Host "The game will start the app with $pythonw"
    } else {
        Write-Warning "No venv at $(Split-Path $pythonw); the app won't start with the game. Run 'uv sync' and re-run."
    }
}
