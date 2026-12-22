# Executável da GUI nova do Chroma. Gere com packaging/build_exe.ps1
# (ou: pyinstaller --noconfirm packaging/chroma-app.spec, da raiz do repositório).
import os

from PyInstaller.utils.hooks import collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
APP = os.path.join(ROOT, "src", "chroma", "app")

a = Analysis(
    [os.path.join(SPECPATH, "chroma_app.py")],
    pathex=[os.path.join(ROOT, "src")],
    datas=[(os.path.join(APP, "check.svg"), "chroma/app")],
    # o netCDF4 carrega estes módulos por dentro, e o PyInstaller não os vê
    hiddenimports=collect_submodules("chroma.app") + ["cftime", "netCDF4.utils"],
    excludes=["tkinter", "IPython", "pytest",
              "PySide6.QtWebEngineCore", "PySide6.QtQml", "PySide6.QtQuick",
              "PySide6.Qt3DCore", "PySide6.QtMultimedia"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="Chroma",
    console=False,          # janela só da GUI; erros aparecem numa caixa de diálogo
)
coll = COLLECT(exe, a.binaries, a.datas, name="Chroma")
