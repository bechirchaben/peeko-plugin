# Construit l'installeur de Peeko : plugin (CMake) + moteur (PyInstaller) + installeur (Inno Setup).
# Usage : powershell -ExecutionPolicy Bypass -File installer\build.ps1
# Prérequis : Visual Studio 2022 (C++), CMake, engine\.venv avec « pip install -e engine[dev] pyinstaller »,
#             Inno Setup 6 (https://jrsoftware.org/isinfo.php, gratuit).
# Résultat : dist\Peeko-Setup-<version>.exe

$ErrorActionPreference = 'Stop'
$root = Resolve-Path (Join-Path $PSScriptRoot '..')
$python = Join-Path $root 'engine\.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw "engine\.venv introuvable : crée l'environnement du moteur d'abord." }

$version = & $python -c "import sys; sys.path.insert(0, r'$root\engine'); import peeko_engine; print(peeko_engine.__version__)"
Write-Host "Peeko $version"

# 1. Plugin OBS (DLL + data)
Push-Location (Join-Path $root 'plugin')
try {
    cmake --build --preset windows-x64
    if ($LASTEXITCODE -ne 0) { throw "La compilation du plugin a échoué." }
    cmake --install build_x64 --config RelWithDebInfo --prefix release
    if ($LASTEXITCODE -ne 0) { throw "L'installation locale du plugin a échoué." }
} finally { Pop-Location }

# 2. Moteur figé (peeko-engine.exe). Avec un Python d'Anaconda, certaines DLL (ffi, ssl…) sont dans
#    Library\bin : on l'ajoute au PATH pour que PyInstaller les trouve.
$base = & $python -c "import sys; print(sys.base_prefix)"
$library = Join-Path $base 'Library\bin'
if (Test-Path $library) { $env:PATH = "$library;$env:PATH" }
Push-Location (Join-Path $root 'engine')
try {
    & $python -m PyInstaller packaging\peeko-engine.spec --noconfirm --distpath dist --workpath build\pyinstaller
    if ($LASTEXITCODE -ne 0) { throw "La construction du moteur a échoué." }
} finally { Pop-Location }

# 3. Vérification du moteur figé, avec un PATH minimal (comme chez un ami sans Python)
$saved = $env:PATH
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
try {
    & (Join-Path $root 'engine\dist\peeko-engine\peeko-engine.exe') --self-test
    if ($LASTEXITCODE -ne 0) { throw "L'auto-test du moteur a échoué." }
} finally { $env:PATH = $saved }

# 4. Installeur
$iscc = @(
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 introuvable : installe-le (winget install JRSoftware.InnoSetup)." }
& $iscc "/DAppVersion=$version" (Join-Path $PSScriptRoot 'peeko.iss')
if ($LASTEXITCODE -ne 0) { throw "La création de l'installeur a échoué." }
Write-Host "Installeur prêt : $(Join-Path $root "dist\Peeko-Setup-$version.exe")"
Write-Host "Pour l'annoncer sur Discord (après avoir rempli CHANGELOG.md) : python community\announce.py"
