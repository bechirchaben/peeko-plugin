# PyInstaller : construit le moteur de Peeko en dossier autonome (peeko-engine.exe + _internal\).
#   engine\.venv\Scripts\python.exe -m PyInstaller engine\packaging\peeko-engine.spec --noconfirm
# Résultat : engine\dist\peeko-engine\ ; l'installeur le copie dans plugins\peeko\engine\.
# Les modèles d'IA (Whisper, Vosk, Qwen) ne sont pas inclus : ils sont téléchargés au premier usage.

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

ENGINE = Path(SPECPATH).parent  # noqa: F821 - fourni par PyInstaller
PACKAGE = ENGINE / "peeko_engine"

datas = [(str(PACKAGE / "ui"), "peeko_engine/ui")]
for name in ("apps.json", "apps.example.json"):
    if (PACKAGE / "publish" / name).is_file():
        datas.append((str(PACKAGE / "publish" / name), "peeko_engine/publish"))
datas += collect_data_files("faster_whisper")  # modèle VAD silero
datas += collect_data_files("vosk")

binaries = collect_dynamic_libs("vosk") + collect_dynamic_libs("ctranslate2")

a = Analysis(  # noqa: F821
    [str(ENGINE / "packaging" / "engine_main.py")],
    pathex=[str(ENGINE)],
    binaries=binaries,
    datas=datas,
    hiddenimports=["peeko_engine.publish.mock", "tkinter", "tkinter.filedialog"],
    excludes=["pytest", "_pytest", "pip", "IPython", "matplotlib", "pandas", "scipy", "torch"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="peeko-engine",
    console=True,  # canal stdin/stdout avec le plugin ; le plugin le lance sans fenêtre (CREATE_NO_WINDOW)
    icon=str(ENGINE.parent / "installer" / "peeko.ico"),
    version=None,
)
coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    name="peeko-engine",
)
