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

$target = 'C:\ProgramData\obs-studio\plugins\peeko'
New-Item -ItemType Directory -Force $target | Out-Null
Copy-Item -Recurse -Force release\peeko\* $target
Write-Host "Peeko installé dans $target. Redémarre OBS puis ouvre Docks > Peeko."
