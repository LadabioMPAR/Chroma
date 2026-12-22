# Gera dist\Chroma\Chroma.exe (pasta com o executável e as bibliotecas).
# Rode da raiz do repositório, com o ambiente virtual do projeto:
#   .venv\Scripts\python.exe -m pip install -e ".[gui]" pyinstaller
#   powershell -ExecutionPolicy Bypass -File packaging\build_exe.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    & .venv\Scripts\pyinstaller.exe --noconfirm --clean `
        --distpath dist --workpath build\pyinstaller packaging\chroma-app.spec
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller falhou ($LASTEXITCODE)" }
    Write-Host "Pronto: $root\dist\Chroma\Chroma.exe"
} finally {
    Pop-Location
}
