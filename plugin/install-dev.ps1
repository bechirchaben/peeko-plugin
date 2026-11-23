# Compile Peeko et l'installe dans OBS (dossier plugins de l'utilisateur).
# Usage : powershell -ExecutionPolicy Bypass -File plugin\install-dev.ps1
# OBS doit être fermé pour remplacer une DLL déjà chargée.

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

if (Get-Process obs64 -ErrorAction SilentlyContinue) {
    Write-Warning "OBS est ouvert : ferme-le si Peeko est déjà chargé, sinon la copie de la DLL échouera."
}

cmake --build --preset windows-x64
if ($LASTEXITCODE -ne 0) { throw "La compilation a échoué." }

cmake --install build_x64 --config RelWithDebInfo --prefix release
if ($LASTEXITCODE -ne 0) { throw "L'installation locale a échoué." }

# Nouvel emplacement OBS (33+, déjà reconnu par 32) : la DLL à la racine du dossier du plugin.
#   plugins\peeko\peeko.dll + plugins\peeko\data\
# L'ancien bin\64bit\ est « Legacy » : https://obsproject.com/go/legacy-plugin-locations
$target = 'C:\ProgramData\obs-studio\plugins\peeko'
if (Test-Path "$target\bin") { Remove-Item -Recurse -Force "$target\bin" }
New-Item -ItemType Directory -Force $target | Out-Null
Copy-Item -Force release\peeko\bin\64bit\* $target
if (Test-Path "$target\data") { Remove-Item -Recurse -Force "$target\data" }
Copy-Item -Recurse -Force release\peeko\data "$target\data"

# Mode développement : le plugin lance le moteur Python du dépôt (engine\.venv) au lieu de peeko-engine.exe.
$engineDir = Resolve-Path (Join-Path $PSScriptRoot '..\engine')
$python = Join-Path $engineDir '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    throw "Moteur non installé : crée engine\.venv puis lance « engine\.venv\Scripts\python.exe -m pip install -e engine[dev] »."
}
$configDir = Join-Path $env:APPDATA 'obs-studio\plugin_config\peeko'
New-Item -ItemType Directory -Force $configDir | Out-Null
$devConfig = @{ engine_command = @("$python", '-m', 'peeko_engine'); engine_cwd = "$engineDir" } | ConvertTo-Json
[System.IO.File]::WriteAllText((Join-Path $configDir 'dev.json'), $devConfig, (New-Object System.Text.UTF8Encoding $false))

Write-Host "Peeko installé dans $target (moteur : $engineDir). Redémarre OBS puis ouvre Docks > Peeko."
