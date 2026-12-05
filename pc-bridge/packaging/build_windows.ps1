# Build Android Brake Shaker (ABS) Windows onefile + optional Inno Setup installer.
# Run from anywhere:  powershell -ExecutionPolicy Bypass -File pc-bridge\packaging\build_windows.ps1

$ErrorActionPreference = "Stop"
$Packaging = $PSScriptRoot
$Bridge = Split-Path -Parent $Packaging
$Repo = Split-Path -Parent $Bridge

Set-Location $Bridge

Write-Host "Installing runtime + build dependencies..."
python -m pip install -r requirements.txt
python -m pip install -r packaging\requirements-build.txt

Write-Host "Running PyInstaller (onefile, windowed)..."
python -m PyInstaller --noconfirm --clean packaging\abs_bridge.spec

$Exe = Join-Path $Bridge "dist\AndroidBrakeShaker.exe"
if (-not (Test-Path $Exe)) {
    throw "PyInstaller did not produce $Exe"
}
Write-Host "Built $Exe"

$Iscc = Get-Command ISCC -ErrorAction SilentlyContinue
if (-not $Iscc) {
    $candidates = @(
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "${env:ProgramFiles}\Inno Setup 6\ISCC.exe"
    )
    foreach ($path in $candidates) {
        if (Test-Path $path) {
            $Iscc = Get-Item $path
            break
        }
    }
}

if ($Iscc) {
    $icon = Join-Path $Repo "brand\abs.ico"
    if (-not (Test-Path $icon)) {
        Write-Warning "brand\abs.ico is missing; Inno Setup may fail until the icon placeholder is added."
    }
    Write-Host "Compiling Inno Setup installer with $($Iscc.Source)..."
    & $Iscc.Source (Join-Path $Packaging "installer.iss")
} else {
    Write-Host "ISCC not found; skipping installer. Install Inno Setup 6 to build the Setup.exe."
}

Write-Host "Done."
