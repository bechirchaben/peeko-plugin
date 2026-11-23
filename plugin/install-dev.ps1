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
Write-Host "Peeko installé dans $target. Redémarre OBS puis ouvre Docks > Peeko."
